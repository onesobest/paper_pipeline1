import sqlite3
import threading
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional


TERMINAL_STATUSES = {"success", "failed", "broken", "timeout", "skipped"}
STALE_DOWNLOADING_SECONDS = 300
DB_WRITE_RETRIES = 5
DB_WRITE_RETRY_DELAY = 0.25


class PaperStore:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.initialize()

    def initialize(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.execute("PRAGMA journal_mode=DELETE")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    upload_path TEXT NOT NULL,
                    status TEXT NOT NULL,
                    message TEXT,
                    total INTEGER NOT NULL DEFAULT 0,
                    completed INTEGER NOT NULL DEFAULT 0,
                    success INTEGER NOT NULL DEFAULT 0,
                    failed INTEGER NOT NULL DEFAULT 0,
                    broken INTEGER NOT NULL DEFAULT 0,
                    timeout INTEGER NOT NULL DEFAULT 0,
                    skipped INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS paper_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    doi TEXT NOT NULL,
                    status TEXT NOT NULL,
                    previous_status TEXT,
                    pdf_path TEXT,
                    error TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    UNIQUE(job_id, doi),
                    FOREIGN KEY(job_id) REFERENCES jobs(id)
                )
                """
            )
            self._ensure_column(conn, "paper_items", "previous_status", "TEXT")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_items_job ON paper_items(job_id)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS job_phases (
                    job_id TEXT NOT NULL,
                    phase_key TEXT NOT NULL,
                    label TEXT NOT NULL,
                    status TEXT NOT NULL,
                    run_id INTEGER NOT NULL DEFAULT 0,
                    total INTEGER NOT NULL DEFAULT 0,
                    completed INTEGER NOT NULL DEFAULT 0,
                    success INTEGER NOT NULL DEFAULT 0,
                    failed INTEGER NOT NULL DEFAULT 0,
                    broken INTEGER NOT NULL DEFAULT 0,
                    started_at REAL,
                    finished_at REAL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (job_id, phase_key),
                    FOREIGN KEY(job_id) REFERENCES jobs(id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS channel_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL,
                    item_id INTEGER NOT NULL,
                    channel TEXT NOT NULL,
                    run_id INTEGER NOT NULL,
                    attempt_no INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    pdf_path TEXT,
                    error TEXT,
                    started_at REAL NOT NULL,
                    finished_at REAL,
                    updated_at REAL NOT NULL,
                    FOREIGN KEY(job_id) REFERENCES jobs(id),
                    FOREIGN KEY(item_id) REFERENCES paper_items(id)
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_attempts_job_channel ON channel_attempts(job_id, channel, run_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_attempts_item ON channel_attempts(item_id)")

    def create_job(self, job_id: str, filename: str, upload_path: Path, dois: Iterable[str]) -> None:
        now = time.time()
        dois = list(dois)
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO jobs (id, filename, upload_path, status, total, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (job_id, filename, str(upload_path), "queued", len(dois), now, now),
            )
            conn.executemany(
                """
                INSERT OR IGNORE INTO paper_items (job_id, doi, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                [(job_id, doi, "queued", now, now) for doi in dois],
            )
            self._refresh_counts(conn, job_id)
            self._ensure_phase(conn, job_id, "scihub", "渠道 1：Sci-Hub", len(dois), "queued", now)
        self._run_write(operation)

    def list_jobs(self) -> List[Dict]:
        def operation(conn: sqlite3.Connection) -> List[Dict]:
            rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC").fetchall()
            return [dict(row) for row in rows]
        return self._run_read(operation)

    def get_job(self, job_id: str) -> Optional[Dict]:
        def operation(conn: sqlite3.Connection) -> Optional[Dict]:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return dict(row) if row else None
        return self._run_read(operation)

    def get_job_with_items(self, job_id: str) -> Optional[Dict]:
        def operation(conn: sqlite3.Connection) -> Optional[Dict]:
            job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not job:
                return None
            items = conn.execute(
                "SELECT * FROM paper_items WHERE job_id = ? ORDER BY id ASC",
                (job_id,),
            ).fetchall()
            payload = dict(job)
            payload["items"] = [dict(row) for row in items]
            payload["phases"] = self._phases_for_job(conn, job_id)
            payload["attempts"] = self._latest_attempts_for_job(conn, job_id)
            _apply_counts(payload, _counts_from_items(payload["items"]))
            return payload
        return self._run_read(operation)

    def get_item(self, job_id: str, item_id: int) -> Optional[Dict]:
        def operation(conn: sqlite3.Connection) -> Optional[Dict]:
            row = conn.execute(
                "SELECT * FROM paper_items WHERE job_id = ? AND id = ?",
                (job_id, item_id),
            ).fetchone()
            return dict(row) if row else None
        return self._run_read(operation)

    def queued_items(self, job_id: str) -> List[Dict]:
        def operation(conn: sqlite3.Connection) -> List[Dict]:
            rows = conn.execute(
                "SELECT * FROM paper_items WHERE job_id = ? AND status = 'queued' ORDER BY id ASC",
                (job_id,),
            ).fetchall()
            return [dict(row) for row in rows]
        return self._run_read(operation)

    def items_by_status(self, job_id: str, statuses: Iterable[str]) -> List[Dict]:
        statuses = list(statuses)
        if not statuses:
            return []
        placeholders = ",".join("?" for _ in statuses)
        def operation(conn: sqlite3.Connection) -> List[Dict]:
            rows = conn.execute(
                f"""
                SELECT * FROM paper_items
                WHERE job_id = ? AND status IN ({placeholders})
                ORDER BY id ASC
                """,
                [job_id, *statuses],
            ).fetchall()
            return [dict(row) for row in rows]
        return self._run_read(operation)

    def success_items_with_pdfs(self, job_id: str) -> List[Dict]:
        def operation(conn: sqlite3.Connection) -> List[Dict]:
            rows = conn.execute(
                """
                SELECT * FROM paper_items
                WHERE job_id = ? AND status = 'success' AND pdf_path IS NOT NULL
                ORDER BY id ASC
                """,
                (job_id,),
            ).fetchall()
            return [dict(row) for row in rows]
        return self._run_read(operation)

    def start_phase(self, job_id: str, phase_key: str, label: str, total: int) -> int:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> int:
            self._ensure_phase(conn, job_id, phase_key, label, total, "running", now)
            row = conn.execute(
                "SELECT run_id FROM job_phases WHERE job_id = ? AND phase_key = ?",
                (job_id, phase_key),
            ).fetchone()
            run_id = (row["run_id"] if row else 0) + 1
            conn.execute(
                """
                UPDATE job_phases
                SET label = ?, status = 'running', run_id = ?, total = ?, completed = 0,
                    success = 0, failed = 0, broken = 0, started_at = ?, finished_at = NULL, updated_at = ?
                WHERE job_id = ? AND phase_key = ?
                """,
                (label, run_id, total, now, now, job_id, phase_key),
            )
            conn.execute(
                "UPDATE jobs SET status = 'running', message = ?, updated_at = ? WHERE id = ?",
                (label, now, job_id),
            )
            return run_id
        return self._run_write(operation)

    def finish_phase(self, job_id: str, phase_key: str, status: str = "finished") -> None:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> None:
            self._refresh_phase_counts(conn, job_id, phase_key)
            conn.execute(
                """
                UPDATE job_phases
                SET status = ?, finished_at = ?, updated_at = ?
                WHERE job_id = ? AND phase_key = ?
                """,
                (status, now, now, job_id, phase_key),
            )
        self._run_write(operation)

    def record_attempt_start(self, item: Dict, channel: str, run_id: int, mark_item: bool = True) -> int:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> int:
            row = conn.execute(
                """
                SELECT COALESCE(MAX(attempt_no), 0) + 1 AS attempt_no
                FROM channel_attempts
                WHERE item_id = ? AND channel = ?
                """,
                (item["id"], channel),
            ).fetchone()
            attempt_no = row["attempt_no"] if row else 1
            cursor = conn.execute(
                """
                INSERT INTO channel_attempts
                    (job_id, item_id, channel, run_id, attempt_no, status, started_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 'downloading', ?, ?)
                """,
                (item["job_id"], item["id"], channel, run_id, attempt_no, now, now),
            )
            if mark_item:
                conn.execute(
                    """
                    UPDATE paper_items
                    SET status = 'downloading', previous_status = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (item["status"], now, item["id"]),
                )
            return cursor.lastrowid
        return self._run_write(operation)

    def record_attempt_result(
        self,
        attempt_id: int,
        job_id: str,
        phase_key: str,
        item_id: int,
        status: str,
        pdf_path: Optional[Path] = None,
        error: str = "",
        keep_item_status: Optional[str] = None,
    ) -> None:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE channel_attempts
                SET status = ?, pdf_path = COALESCE(?, pdf_path), error = ?, finished_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, str(pdf_path) if pdf_path else None, error, now, now, attempt_id),
            )
            item_status = keep_item_status or status
            conn.execute(
                """
                UPDATE paper_items
                SET status = ?, previous_status = NULL, pdf_path = COALESCE(?, pdf_path), error = ?, updated_at = ?
                WHERE id = ?
                """,
                (item_status, str(pdf_path) if pdf_path else None, error, now, item_id),
            )
            self._refresh_phase_counts(conn, job_id, phase_key)
        self._run_write(operation)

    def refresh_phase_counts(self, job_id: str, phase_key: str) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            self._refresh_phase_counts(conn, job_id, phase_key)
        self._run_write(operation)

    def recover_interrupted_jobs(self) -> List[str]:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> List[str]:
            rows = conn.execute(
                """
                SELECT id, message FROM jobs
                WHERE status IN ('queued', 'running', 'error')
                ORDER BY created_at ASC
                """
            ).fetchall()
            job_ids = [row["id"] for row in rows]
            for row in rows:
                job_id = row["id"]
                if "渠道 2" in (row["message"] or "") or "渠道 3" in (row["message"] or ""):
                    conn.execute(
                        """
                        UPDATE paper_items
                        SET previous_status = 'failed'
                        WHERE job_id = ? AND status = 'downloading' AND previous_status IS NULL
                        """,
                        (job_id,),
                    )
                conn.execute(
                    """
                    UPDATE job_phases
                    SET status = 'interrupted', finished_at = ?, updated_at = ?
                    WHERE job_id = ? AND status = 'running'
                    """,
                    (now, now, job_id),
                )
                self._requeue_downloading(conn, job_id, now, only_stale=False)
                conn.execute(
                    """
                    UPDATE channel_attempts
                    SET status = 'failed', error = '服务中断，阶段尝试未完成', finished_at = ?, updated_at = ?
                    WHERE job_id = ? AND status = 'downloading'
                    """,
                    (now, now, job_id),
                )
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'queued', message = '服务启动后恢复未完成任务', updated_at = ?
                    WHERE id = ?
                    """,
                    (now, job_id),
                )
                self._refresh_counts(conn, job_id)
            return job_ids
        return self._run_write(operation)

    def retry_job(self, job_id: str) -> bool:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> bool:
            job = conn.execute("SELECT id FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not job:
                return False
            conn.execute(
                """
                UPDATE paper_items
                SET status = 'queued', error = '', updated_at = ?
                WHERE job_id = ? AND status != 'success'
                """,
                (now, job_id),
            )
            conn.execute(
                """
                UPDATE jobs
                SET status = 'queued', message = '手动重试未成功论文', updated_at = ?
                WHERE id = ?
                """,
                (now, job_id),
            )
            self._refresh_counts(conn, job_id)
            return True
        return self._run_write(operation)

    def retry_channel(self, job_id: str, channel: str) -> bool:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> bool:
            job = conn.execute("SELECT id FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not job:
                return False
            if channel == "scihub":
                conn.execute(
                    """
                    UPDATE paper_items
                    SET status = 'queued', previous_status = NULL, error = '', updated_at = ?
                    WHERE job_id = ? AND status IN ('failed', 'broken')
                    """,
                    (now, job_id),
                )
                message = "手动重试渠道 1：Sci-Hub"
            elif channel == "openalex":
                message = "手动重试渠道 2：OpenAlex/OA"
            elif channel == "library":
                message = "手动重试渠道 3：图书馆/出版社"
            else:
                return False
            conn.execute(
                "UPDATE jobs SET status = 'queued', message = ?, updated_at = ? WHERE id = ?",
                (message, now, job_id),
            )
            self._refresh_counts(conn, job_id)
            return True
        return self._run_write(operation)

    def resume_job(self, job_id: str) -> bool:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> bool:
            job = conn.execute("SELECT id FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not job:
                return False
            self._requeue_downloading(conn, job_id, now, only_stale=False)
            conn.execute(
                """
                UPDATE jobs
                SET status = 'queued', message = '继续下载排队论文', updated_at = ?
                WHERE id = ?
                """,
                (now, job_id),
            )
            self._refresh_counts(conn, job_id)
            return True
        return self._run_write(operation)

    def requeue_stale_downloading(self, job_id: str, stale_seconds: int = STALE_DOWNLOADING_SECONDS) -> int:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> int:
            changed = self._requeue_downloading(conn, job_id, now, only_stale=True, stale_seconds=stale_seconds)
            if changed:
                self._refresh_counts(conn, job_id)
            return changed
        return self._run_write(operation)

    def set_job_status(self, job_id: str, status: str, message: str = "") -> None:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE jobs SET status = ?, message = ?, updated_at = ? WHERE id = ?",
                (status, message, now, job_id),
            )
        self._run_write(operation)

    def set_item_status(
        self,
        item_id: int,
        status: str,
        pdf_path: Optional[Path] = None,
        error: str = "",
    ) -> None:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE paper_items
                SET status = ?, previous_status = NULL, pdf_path = COALESCE(?, pdf_path), error = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, str(pdf_path) if pdf_path else None, error, now, item_id),
            )
        self._run_write(operation)

    def set_item_downloading(self, item_id: int, previous_status: str) -> None:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE paper_items
                SET status = 'downloading', previous_status = ?, updated_at = ?
                WHERE id = ?
                """,
                (previous_status, now, item_id),
            )
        self._run_write(operation)

    def finish_job_if_complete(self, job_id: str) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            self._refresh_counts(conn, job_id)
            job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not job:
                return
            status = "finished" if job["completed"] >= job["total"] else "running"
            conn.execute(
                "UPDATE jobs SET status = ?, updated_at = ? WHERE id = ?",
                (status, time.time(), job_id),
            )
        self._run_write(operation)

    def refresh_counts(self, job_id: str) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            self._refresh_counts(conn, job_id)
        self._run_write(operation)

    def _ensure_phase(
        self,
        conn: sqlite3.Connection,
        job_id: str,
        phase_key: str,
        label: str,
        total: int,
        status: str,
        now: float,
    ) -> None:
        conn.execute(
            """
            INSERT INTO job_phases
                (job_id, phase_key, label, status, total, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id, phase_key) DO NOTHING
            """,
            (job_id, phase_key, label, status, total, now),
        )

    def _refresh_phase_counts(self, conn: sqlite3.Connection, job_id: str, phase_key: str) -> None:
        phase = conn.execute(
            "SELECT run_id FROM job_phases WHERE job_id = ? AND phase_key = ?",
            (job_id, phase_key),
        ).fetchone()
        if not phase:
            return
        rows = conn.execute(
            """
            SELECT status, COUNT(*) AS count
            FROM channel_attempts
            WHERE job_id = ? AND channel = ? AND run_id = ?
            GROUP BY status
            """,
            (job_id, phase_key, phase["run_id"]),
        ).fetchall()
        counts = {row["status"]: row["count"] for row in rows}
        completed = sum(counts.get(status, 0) for status in TERMINAL_STATUSES)
        conn.execute(
            """
            UPDATE job_phases
            SET completed = ?, success = ?, failed = ?, broken = ?, updated_at = ?
            WHERE job_id = ? AND phase_key = ?
            """,
            (
                completed,
                counts.get("success", 0),
                counts.get("failed", 0),
                counts.get("broken", 0),
                time.time(),
                job_id,
                phase_key,
            ),
        )

    def _phases_for_job(self, conn: sqlite3.Connection, job_id: str) -> List[Dict]:
        rows = conn.execute(
            """
            SELECT * FROM job_phases
            WHERE job_id = ?
            ORDER BY CASE phase_key
                WHEN 'scihub' THEN 1
                WHEN 'validation' THEN 2
                WHEN 'openalex' THEN 3
                WHEN 'library' THEN 4
                ELSE 99
            END, started_at
            """,
            (job_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def _latest_attempts_for_job(self, conn: sqlite3.Connection, job_id: str) -> Dict[str, Dict]:
        rows = conn.execute(
            """
            SELECT ca.*
            FROM channel_attempts ca
            JOIN (
                SELECT item_id, channel, MAX(id) AS id
                FROM channel_attempts
                WHERE job_id = ?
                GROUP BY item_id, channel
            ) latest ON ca.id = latest.id
            ORDER BY ca.item_id ASC, ca.channel ASC
            """,
            (job_id,),
        ).fetchall()
        attempts = {}
        for row in rows:
            payload = dict(row)
            attempts.setdefault(str(payload["item_id"]), {})[payload["channel"]] = payload
        return attempts

    def _refresh_counts(self, conn: sqlite3.Connection, job_id: str) -> None:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS count FROM paper_items WHERE job_id = ? GROUP BY status",
            (job_id,),
        ).fetchall()
        counts = {row["status"]: row["count"] for row in rows}
        completed = sum(counts.get(status, 0) for status in TERMINAL_STATUSES)
        conn.execute(
            """
            UPDATE jobs
            SET completed = ?, success = ?, failed = ?, broken = ?, timeout = ?, skipped = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                completed,
                counts.get("success", 0),
                counts.get("failed", 0),
                counts.get("broken", 0),
                counts.get("timeout", 0),
                counts.get("skipped", 0),
                time.time(),
                job_id,
            ),
        )

    def _requeue_downloading(
        self,
        conn: sqlite3.Connection,
        job_id: str,
        now: float,
        only_stale: bool,
        stale_seconds: int = STALE_DOWNLOADING_SECONDS,
    ) -> int:
        where = "job_id = ? AND status = 'downloading'"
        params = [job_id]
        if only_stale:
            where += " AND updated_at < ?"
            params.append(now - stale_seconds)
        cursor = conn.execute(
            f"""
            UPDATE paper_items
            SET status = COALESCE(previous_status, 'queued'),
                previous_status = NULL,
                error = CASE
                    WHEN previous_status IS NULL OR previous_status = 'queued'
                        THEN '下载线程中断后已重新排队'
                    ELSE error
                END,
                updated_at = ?
            WHERE {where}
            """,
            [now, *params],
        )
        return cursor.rowcount

    def _ensure_column(self, conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
        if column not in {row["name"] for row in rows}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _locked_connection(self):
        return _LockedConnection(self._lock, self._connect)

    def _run_write(self, operation):
        last_error = None
        for attempt in range(DB_WRITE_RETRIES):
            try:
                with self._locked_connection() as conn:
                    return operation(conn)
            except sqlite3.DatabaseError as exc:
                if not _is_retryable_sqlite_error(exc):
                    raise
                last_error = exc
                time.sleep(DB_WRITE_RETRY_DELAY * (attempt + 1))
        raise last_error

    def _run_read(self, operation):
        last_error = None
        for attempt in range(DB_WRITE_RETRIES):
            try:
                with self._locked_connection() as conn:
                    return operation(conn)
            except sqlite3.DatabaseError as exc:
                if not _is_retryable_sqlite_error(exc):
                    raise
                last_error = exc
                time.sleep(DB_WRITE_RETRY_DELAY * (attempt + 1))
        raise last_error


def _is_retryable_sqlite_error(exc: sqlite3.DatabaseError) -> bool:
    message = str(exc).lower()
    return (
        "disk i/o error" in message
        or "database is locked" in message
        or "locking protocol" in message
        or "database disk image is malformed" in message
    )


def _counts_from_items(items: List[Dict]) -> Dict[str, int]:
    counts = {}
    for item in items:
        status = item["status"]
        counts[status] = counts.get(status, 0) + 1
    return counts


def _apply_counts(job: Dict, counts: Dict[str, int]) -> None:
    job["completed"] = sum(counts.get(status, 0) for status in TERMINAL_STATUSES)
    job["success"] = counts.get("success", 0)
    job["failed"] = counts.get("failed", 0)
    job["broken"] = counts.get("broken", 0)
    job["timeout"] = counts.get("timeout", 0)
    job["skipped"] = counts.get("skipped", 0)


class _LockedConnection:
    def __init__(self, lock: threading.RLock, connect):
        self.lock = lock
        self.connect = connect
        self.conn = None

    def __enter__(self) -> sqlite3.Connection:
        self.lock.acquire()
        self.conn = self.connect()
        return self.conn.__enter__()

    def __exit__(self, exc_type, exc, traceback) -> None:
        try:
            if self.conn is not None:
                self.conn.__exit__(exc_type, exc, traceback)
        finally:
            self.lock.release()
