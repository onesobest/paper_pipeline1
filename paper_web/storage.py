import sqlite3
import threading
import time
import hashlib
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from .library_profile import DEFAULT_KNOWLEDGE_BASE, DEFAULT_LANGUAGE, DEFAULT_SOURCE


TERMINAL_STATUSES = {"success", "failed", "broken", "timeout", "skipped", "quarantined"}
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
        with self._locked_connection() as conn:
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
            self._ensure_column(conn, "jobs", "knowledge_base", "TEXT")
            self._ensure_column(conn, "jobs", "source", "TEXT")
            self._ensure_column(conn, "jobs", "language", "TEXT")
            self._ensure_column(conn, "jobs", "upload_hash", "TEXT")
            self._ensure_column(conn, "jobs", "upload_count", "INTEGER NOT NULL DEFAULT 1")
            self._ensure_column(conn, "jobs", "duplicate_upload", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "jobs", "output_root", "TEXT")
            self._ensure_column(conn, "jobs", "source_csv_path", "TEXT")
            self._ensure_column(conn, "jobs", "pdf_subdir", "TEXT")
            self._ensure_column(conn, "paper_items", "sequence", "INTEGER")
            self._ensure_column(conn, "paper_items", "error_category", "TEXT")
            self._ensure_column(conn, "paper_items", "download_source", "TEXT")
            for column, definition in (
                ("source_record_id", "TEXT"),
                ("source_title", "TEXT"),
                ("source_abstract", "TEXT"),
                ("source_keywords", "TEXT"),
                ("source_authors", "TEXT"),
                ("source_year", "TEXT"),
                ("parse_status", "TEXT"),
                ("parse_reason", "TEXT"),
                ("precheck_status", "TEXT"),
                ("precheck_reason", "TEXT"),
                ("canonical_title", "TEXT"),
                ("canonical_abstract", "TEXT"),
                ("canonical_keywords", "TEXT"),
                ("metadata_status", "TEXT"),
                ("metadata_source", "TEXT"),
                ("rule_version", "TEXT"),
                ("title_similarity", "REAL"),
                ("relevance_score", "REAL"),
                ("identity_status", "TEXT"),
                ("identity_reason", "TEXT"),
                ("pdf_detected_doi", "TEXT"),
                ("pdf_detected_title", "TEXT"),
                ("reviewed_by", "TEXT"),
                ("reviewed_at", "REAL"),
                ("review_note", "TEXT"),
            ):
                self._ensure_column(conn, "paper_items", column, definition)
            conn.execute(
                "UPDATE jobs SET knowledge_base = ? WHERE knowledge_base IS NULL OR knowledge_base = ''",
                (DEFAULT_KNOWLEDGE_BASE,),
            )
            conn.execute(
                "UPDATE jobs SET source = ? WHERE source IS NULL OR source = ''",
                (DEFAULT_SOURCE,),
            )
            conn.execute(
                "UPDATE jobs SET language = ? WHERE language IS NULL OR language = ''",
                (DEFAULT_LANGUAGE,),
            )
            self._ensure_column(conn, "paper_items", "previous_status", "TEXT")
            self._backfill_upload_hashes(conn)
            self._refresh_upload_duplicate_flags(conn)
            self._backfill_item_sequences(conn)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_upload_hash ON jobs(upload_hash)")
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
            self._ensure_column(conn, "channel_attempts", "error_category", "TEXT")
            self._ensure_column(conn, "channel_attempts", "download_source", "TEXT")
            conn.execute(
                """
                UPDATE paper_items
                SET download_source = COALESCE(
                    (
                        SELECT CASE latest.channel
                            WHEN 'scihub' THEN 'Sci-Hub'
                            WHEN 'openalex' THEN 'OpenAlex/OA（历史未细分）'
                            WHEN 'library' THEN '图书馆/出版商'
                            ELSE latest.channel
                        END
                        FROM channel_attempts AS latest
                        WHERE latest.item_id = paper_items.id
                          AND latest.status = 'success'
                          AND latest.channel IN ('scihub', 'openalex', 'library')
                        ORDER BY latest.id DESC
                        LIMIT 1
                    ),
                    CASE
                        WHEN LOWER(TRIM(COALESCE(download_source, ''))) = 'validation'
                            THEN '历史来源未记录'
                        ELSE download_source
                    END
                )
                WHERE status = 'success'
                  AND (
                    download_source IS NULL OR TRIM(download_source) = ''
                    OR LOWER(TRIM(download_source)) = 'validation'
                  )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_attempts_job_channel ON channel_attempts(job_id, channel, run_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_attempts_item ON channel_attempts(item_id)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS metadata_tasks (
                    job_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    total INTEGER NOT NULL DEFAULT 0,
                    completed INTEGER NOT NULL DEFAULT 0,
                    success INTEGER NOT NULL DEFAULT 0,
                    failed INTEGER NOT NULL DEFAULT 0,
                    output_path TEXT,
                    message TEXT,
                    created_at REAL NOT NULL,
                    started_at REAL,
                    finished_at REAL,
                    updated_at REAL NOT NULL,
                    FOREIGN KEY(job_id) REFERENCES jobs(id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS metadata_items (
                    job_id TEXT NOT NULL,
                    item_id INTEGER NOT NULL,
                    doi TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT,
                    error TEXT,
                    pdf_size INTEGER,
                    pdf_mtime_ns INTEGER,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (job_id, item_id),
                    FOREIGN KEY(job_id) REFERENCES jobs(id),
                    FOREIGN KEY(item_id) REFERENCES paper_items(id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS metadata_cache (
                    doi_key TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT,
                    error TEXT,
                    fetched_at REAL NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_metadata_items_job_status ON metadata_items(job_id, status)")
            # Problem-directory exports join metadata by paper item.  Without this
            # index, a large historical metadata table is rescanned for every
            # batch and the UI appears to stall at the matching stage.
            conn.execute("CREATE INDEX IF NOT EXISTS idx_metadata_items_item ON metadata_items(item_id)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    knowledge_base TEXT,
                    total INTEGER NOT NULL DEFAULT 0,
                    completed INTEGER NOT NULL DEFAULT 0,
                    relevant INTEGER NOT NULL DEFAULT 0,
                    irrelevant INTEGER NOT NULL DEFAULT 0,
                    manual_review INTEGER NOT NULL DEFAULT 0,
                    identity_mismatch INTEGER NOT NULL DEFAULT 0,
                    broken INTEGER NOT NULL DEFAULT 0,
                    message TEXT,
                    created_at REAL NOT NULL,
                    started_at REAL,
                    finished_at REAL,
                    updated_at REAL NOT NULL
                )
                """
            )
            self._ensure_column(conn, "audit_jobs", "mode", "TEXT NOT NULL DEFAULT 'full'")
            self._ensure_column(conn, "audit_jobs", "automatic", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "audit_jobs", "strategy", "TEXT NOT NULL DEFAULT 'pdf_full'")
            self._ensure_column(conn, "audit_jobs", "paper_job_id", "TEXT NOT NULL DEFAULT ''")
            self._ensure_column(conn, "audit_jobs", "metadata_fast", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "audit_jobs", "pdf_fallback", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "audit_jobs", "metadata_missing", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "audit_jobs", "fulltext_scanned", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "audit_jobs", "suggested_quarantine", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "audit_jobs", "ocr_required", "INTEGER NOT NULL DEFAULT 0")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    audit_job_id TEXT NOT NULL,
                    paper_item_id INTEGER,
                    knowledge_base TEXT,
                    language TEXT,
                    pdf_path TEXT NOT NULL,
                    expected_doi TEXT,
                    detected_pdf_doi TEXT,
                    canonical_title TEXT,
                    pdf_title TEXT,
                    title_similarity REAL,
                    identity_status TEXT,
                    relevance_status TEXT,
                    relevance_score REAL,
                    audit_status TEXT NOT NULL,
                    reason TEXT,
                    file_sha256 TEXT,
                    review_decision TEXT,
                    review_note TEXT,
                    reviewed_by TEXT,
                    reviewed_at REAL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    UNIQUE(audit_job_id, pdf_path),
                    FOREIGN KEY(audit_job_id) REFERENCES audit_jobs(id)
                )
                """
            )
            self._ensure_column(conn, "audit_items", "file_size", "INTEGER")
            self._ensure_column(conn, "audit_items", "file_mtime_ns", "INTEGER")
            self._ensure_column(conn, "audit_items", "audit_method", "TEXT")
            self._ensure_column(conn, "audit_items", "metadata_source", "TEXT")
            self._ensure_column(conn, "audit_items", "metadata_completeness", "TEXT")
            self._ensure_column(conn, "audit_items", "fulltext_quality", "TEXT")
            self._ensure_column(conn, "audit_items", "fulltext_pages", "INTEGER")
            self._ensure_column(conn, "audit_items", "fulltext_scanned_pages", "INTEGER")
            self._ensure_column(conn, "audit_items", "fulltext_extracted_pages", "INTEGER")
            self._ensure_column(conn, "audit_items", "fulltext_characters", "INTEGER")
            self._ensure_column(conn, "audit_items", "fulltext_coverage", "REAL")
            self._ensure_column(conn, "audit_items", "identity_repair_status", "TEXT")
            self._ensure_column(conn, "audit_items", "identity_repair_reason", "TEXT")
            self._ensure_column(conn, "audit_items", "identity_repair_attempts", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column(conn, "audit_items", "identity_repair_updated_at", "REAL")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_items_job_status ON audit_items(audit_job_id, audit_status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_items_pdf_path ON audit_items(pdf_path, updated_at)")
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_audit_items_paper_latest
                ON audit_items(paper_item_id, updated_at DESC, id DESC)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS review_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    scope TEXT NOT NULL,
                    target_id TEXT NOT NULL,
                    old_status TEXT,
                    new_status TEXT NOT NULL,
                    reviewer TEXT,
                    note TEXT,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS quarantine_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    audit_item_id INTEGER NOT NULL,
                    original_path TEXT NOT NULL,
                    quarantine_path TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    status TEXT NOT NULL,
                    quarantined_by TEXT,
                    quarantined_at REAL,
                    restored_by TEXT,
                    restored_at REAL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    FOREIGN KEY(audit_item_id) REFERENCES audit_items(id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS check_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    audit_item_id INTEGER NOT NULL UNIQUE,
                    original_path TEXT NOT NULL,
                    check_path TEXT NOT NULL,
                    status TEXT NOT NULL,
                    moved_by TEXT,
                    moved_at REAL,
                    restored_by TEXT,
                    restored_at REAL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    FOREIGN KEY(audit_item_id) REFERENCES audit_items(id)
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_quarantine_records_path ON quarantine_records(quarantine_path)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_check_records_path ON check_records(check_path)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_quarantine_records_audit_item ON quarantine_records(audit_item_id, id DESC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_check_records_audit_item ON check_records(audit_item_id)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS problem_metadata_exports (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT 'queued',
                    total INTEGER NOT NULL DEFAULT 0,
                    completed INTEGER NOT NULL DEFAULT 0,
                    matched INTEGER NOT NULL DEFAULT 0,
                    unmatched INTEGER NOT NULL DEFAULT 0,
                    failed INTEGER NOT NULL DEFAULT 0,
                    message TEXT,
                    created_at REAL NOT NULL,
                    started_at REAL,
                    finished_at REAL,
                    updated_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS problem_metadata_export_groups (
                    export_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued',
                    total INTEGER NOT NULL DEFAULT 0,
                    completed INTEGER NOT NULL DEFAULT 0,
                    matched INTEGER NOT NULL DEFAULT 0,
                    unmatched INTEGER NOT NULL DEFAULT 0,
                    failed INTEGER NOT NULL DEFAULT 0,
                    output_path TEXT,
                    output_size INTEGER NOT NULL DEFAULT 0,
                    message TEXT,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (export_id, category),
                    FOREIGN KEY(export_id) REFERENCES problem_metadata_exports(id)
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_problem_metadata_exports_status ON problem_metadata_exports(status, updated_at DESC)")

    def create_job(
        self,
        job_id: str,
        filename: str,
        upload_path: Path,
        papers: Iterable,
        knowledge_base: str = "",
        source: str = "",
        language: str = "",
        upload_hash: str = "",
        output_root: str = "",
        source_csv_path: str = "",
        pdf_subdir: str = "",
    ) -> None:
        now = time.time()
        normalized_papers = []
        for paper in papers:
            if isinstance(paper, str):
                normalized_papers.append({"doi": paper})
            else:
                normalized_papers.append(dict(paper))
        def operation(conn: sqlite3.Connection) -> None:
            upload_count = 1
            duplicate_upload = 0
            if upload_hash:
                row = conn.execute(
                    "SELECT COUNT(*) AS count FROM jobs WHERE upload_hash = ?",
                    (upload_hash,),
                ).fetchone()
                previous_count = row["count"] if row else 0
                upload_count = previous_count + 1
                duplicate_upload = 1 if previous_count else 0
            conn.execute(
                """
                INSERT INTO jobs
                    (id, filename, upload_path, status, total, knowledge_base, source, language,
                     upload_hash, upload_count, duplicate_upload, output_root, source_csv_path, pdf_subdir,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    filename,
                    str(upload_path),
                    "queued",
                    len(normalized_papers),
                    knowledge_base,
                    source,
                    language,
                    upload_hash,
                    upload_count,
                    duplicate_upload,
                    output_root,
                    source_csv_path,
                    pdf_subdir,
                    now,
                    now,
                ),
            )
            if upload_hash:
                self._refresh_upload_duplicate_flags(conn, upload_hash)
            conn.executemany(
                """
                INSERT OR IGNORE INTO paper_items
                    (job_id, doi, status, sequence, source_record_id, source_title, source_abstract,
                     source_keywords, source_authors, source_year, parse_status, parse_reason,
                     precheck_status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        job_id,
                        paper.get("doi", ""),
                        "queued",
                        index,
                        paper.get("source_record_id", ""),
                        paper.get("source_title", ""),
                        paper.get("source_abstract", ""),
                        paper.get("source_keywords", ""),
                        paper.get("source_authors", ""),
                        paper.get("source_year", ""),
                        paper.get("parse_status", ""),
                        paper.get("parse_reason", ""),
                        None,
                        now,
                        now,
                    )
                    for index, paper in enumerate(normalized_papers)
                ],
            )
            self._refresh_counts(conn, job_id)
            self._ensure_phase(conn, job_id, "scihub", "渠道 1：Sci-Hub", len(normalized_papers), "queued", now)
        self._run_write(operation)

    def reuse_existing_pdfs_for_job(self, job_id: str, output_dir: Path) -> int:
        """Reuse successful PDFs already stored in the same CSV folder.

        A repeat upload is still recorded as a separate task, but matching DOI
        rows are immediately marked successful and point to the existing file.
        This prevents a second network download and never overwrites a PDF.
        """
        target = Path(output_dir).resolve()
        now = time.time()

        def in_target_directory(raw_path: str) -> bool:
            try:
                candidate = Path(raw_path).resolve()
                candidate.relative_to(target)
                return candidate.is_file()
            except (OSError, ValueError):
                return False

        def operation(conn: sqlite3.Connection) -> int:
            queued_rows = conn.execute(
                "SELECT id, doi FROM paper_items WHERE job_id = ? AND status = 'queued'",
                (job_id,),
            ).fetchall()
            if not queued_rows:
                return 0
            candidates = conn.execute(
                """
                SELECT doi, pdf_path
                FROM paper_items
                WHERE job_id != ? AND status = 'success'
                  AND pdf_path IS NOT NULL AND TRIM(pdf_path) != ''
                """,
                (job_id,),
            ).fetchall()
            by_doi = {}
            for row in candidates:
                doi = str(row["doi"] or "").strip().lower()
                pdf_path = str(row["pdf_path"] or "")
                if doi and doi not in by_doi and in_target_directory(pdf_path):
                    by_doi[doi] = pdf_path

            reused = 0
            for row in queued_rows:
                pdf_path = by_doi.get(str(row["doi"] or "").strip().lower())
                if not pdf_path:
                    continue
                conn.execute(
                    """
                    UPDATE paper_items
                    SET status = 'success', previous_status = NULL, pdf_path = ?,
                        error = '', error_category = NULL, download_source = 'reused_existing', updated_at = ?
                    WHERE id = ?
                    """,
                    (pdf_path, now, row["id"]),
                )
                reused += 1
            if reused:
                self._refresh_counts(conn, job_id)
            return reused

        return int(self._run_write(operation))

    def disable_precheck_and_release_items(self) -> Dict[str, object]:
        """Release papers held by the retired pre-download review workflow.

        Existing PDF files and completed download attempts are untouched. Only
        DOI records that have no PDF and were blocked solely by precheck are
        returned to the normal download queue.
        """
        now = time.time()

        def operation(conn: sqlite3.Connection) -> Dict[str, object]:
            rows = conn.execute(
                """
                SELECT DISTINCT job_id
                FROM paper_items
                WHERE (pdf_path IS NULL OR TRIM(pdf_path) = '')
                  AND (
                    status IN ('precheck_pending', 'review_required')
                    OR (
                      status = 'skipped'
                      AND precheck_status IN (
                        'rejected', 'metadata_mismatch', 'manual_review',
                        'deferred', 'expert_review'
                      )
                    )
                  )
                ORDER BY job_id
                """
            ).fetchall()
            job_ids = [str(row["job_id"]) for row in rows]
            released = 0
            for job_id in job_ids:
                cursor = conn.execute(
                    """
                    UPDATE paper_items
                    SET status = 'queued', previous_status = NULL,
                        precheck_status = NULL, precheck_reason = '',
                        rule_version = NULL, title_similarity = NULL,
                        relevance_score = NULL, reviewed_by = NULL,
                        reviewed_at = NULL, review_note = NULL, updated_at = ?
                    WHERE job_id = ?
                      AND (pdf_path IS NULL OR TRIM(pdf_path) = '')
                      AND (
                        status IN ('precheck_pending', 'review_required')
                        OR (
                          status = 'skipped'
                          AND precheck_status IN (
                            'rejected', 'metadata_mismatch', 'manual_review',
                            'deferred', 'expert_review'
                          )
                        )
                      )
                    """,
                    (now, job_id),
                )
                released += int(cursor.rowcount or 0)
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'queued',
                        message = '下载前预检已取消，所有有效 DOI 将直接下载',
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (now, job_id),
                )
                self._refresh_counts(conn, job_id)

            conn.execute("DELETE FROM job_phases WHERE phase_key = 'precheck'")
            return {"job_ids": job_ids, "released_items": released}

        return self._run_write(operation)

    def has_active_download_jobs(self) -> bool:
        return self._run_read(
            lambda conn: conn.execute(
                "SELECT 1 FROM jobs WHERE status IN ('queued', 'running', 'paused') LIMIT 1"
            ).fetchone()
            is not None
        )

    def has_unpaused_download_jobs(self) -> bool:
        """True while at least one download task is still queued or running."""
        return self._run_read(
            lambda conn: conn.execute(
                "SELECT 1 FROM jobs WHERE status IN ('queued', 'running') LIMIT 1"
            ).fetchone()
            is not None
        )

    def has_inflight_download_items(self) -> bool:
        """True while a worker is finishing a request issued before pause."""
        return self._run_read(
            lambda conn: conn.execute(
                "SELECT 1 FROM paper_items WHERE status = 'downloading' LIMIT 1"
            ).fetchone()
            is not None
        )

    def precheck_items(self, job_id: str) -> List[Dict]:
        return self._run_read(
            lambda conn: [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM paper_items WHERE job_id = ? AND status = 'precheck_pending' ORDER BY sequence, id",
                    (job_id,),
                ).fetchall()
            ]
        )

    def save_precheck_result(self, item_id: int, result: Dict) -> None:
        decision = str(result.get("status") or "manual_review")
        item_status = "queued" if decision == "accepted" else ("skipped" if decision == "rejected" else "review_required")

        def operation(conn):
            conn.execute(
                """
                UPDATE paper_items
                SET status = ?, precheck_status = ?, precheck_reason = ?, canonical_title = ?,
                    canonical_abstract = ?, canonical_keywords = ?, metadata_status = ?,
                    metadata_source = ?, rule_version = ?, title_similarity = ?, relevance_score = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    item_status,
                    decision,
                    str(result.get("reason") or ""),
                    str(result.get("canonical_title") or ""),
                    str(result.get("canonical_abstract") or ""),
                    str(result.get("canonical_keywords") or ""),
                    str(result.get("metadata_status") or ""),
                    str(result.get("metadata_source") or ""),
                    str(result.get("rule_version") or ""),
                    result.get("title_similarity"),
                    result.get("relevance_score"),
                    time.time(),
                    item_id,
                ),
            )
        self._run_write(operation)

    def finish_precheck_phase(self, job_id: str) -> None:
        now = time.time()
        def operation(conn):
            rows = conn.execute(
                "SELECT precheck_status, COUNT(*) AS count FROM paper_items WHERE job_id = ? GROUP BY precheck_status",
                (job_id,),
            ).fetchall()
            counts = {str(row["precheck_status"] or "pending"): int(row["count"]) for row in rows}
            completed = sum(count for status, count in counts.items() if status != "pending")
            conn.execute(
                """
                UPDATE job_phases SET status = 'finished', completed = ?, success = ?, failed = ?, broken = ?,
                    finished_at = ?, updated_at = ? WHERE job_id = ? AND phase_key = 'precheck'
                """,
                (
                    completed,
                    counts.get("accepted", 0),
                    counts.get("rejected", 0) + counts.get("metadata_mismatch", 0),
                    counts.get("manual_review", 0) + counts.get("deferred", 0) + counts.get("expert_review", 0),
                    now,
                    now,
                    job_id,
                ),
            )
        self._run_write(operation)

    def review_precheck_item(self, item_id: int, decision: str, reviewer: str = "", note: str = "") -> bool:
        allowed = {"accepted", "rejected", "metadata_mismatch", "deferred", "expert_review"}
        if decision not in allowed:
            return False
        item_status = "queued" if decision == "accepted" else ("skipped" if decision in {"rejected", "metadata_mismatch"} else "review_required")

        def operation(conn):
            row = conn.execute("SELECT job_id FROM paper_items WHERE id = ?", (item_id,)).fetchone()
            if not row:
                return False
            conn.execute(
                """
                UPDATE paper_items
                SET status = ?, precheck_status = ?, reviewed_by = ?, reviewed_at = ?, review_note = ?, updated_at = ?
                WHERE id = ?
                """,
                (item_status, decision, reviewer, time.time(), note[:2000], time.time(), item_id),
            )
            self._refresh_counts(conn, row["job_id"])
            return True
        return bool(self._run_write(operation))

    def save_identity_result(self, item_id: int, result: Dict) -> None:
        def operation(conn):
            conn.execute(
                """
                UPDATE paper_items
                SET identity_status = ?, identity_reason = ?, pdf_detected_doi = ?,
                    pdf_detected_title = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    str(result.get("status") or "manual_review"),
                    str(result.get("reason") or ""),
                    "; ".join(result.get("detected_dois") or []),
                    str(result.get("pdf_title") or ""),
                    time.time(),
                    item_id,
                ),
            )
        self._run_write(operation)

    def list_jobs(self) -> List[Dict]:
        def operation(conn: sqlite3.Connection) -> List[Dict]:
            rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC").fetchall()
            return [dict(row) for row in rows]
        return self._run_read(operation)

    def download_activity_summary(self) -> Dict[str, int]:
        """Return global download activity across every job for the UI."""
        def operation(conn: sqlite3.Connection) -> Dict[str, int]:
            item_row = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN status = 'downloading' THEN 1 ELSE 0 END) AS downloading_items,
                    SUM(CASE WHEN status = 'queued' THEN 1 ELSE 0 END) AS queued_items
                FROM paper_items
                """
            ).fetchone()
            job_row = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN status = 'running' THEN 1 ELSE 0 END) AS running_jobs,
                    SUM(CASE WHEN status = 'queued' THEN 1 ELSE 0 END) AS queued_jobs
                FROM jobs
                """
            ).fetchone()
            return {
                "downloading_items": int(item_row["downloading_items"] or 0),
                "queued_items": int(item_row["queued_items"] or 0),
                "running_jobs": int(job_row["running_jobs"] or 0),
                "queued_jobs": int(job_row["queued_jobs"] or 0),
            }
        return self._run_read(operation)

    def job_output_roots(self) -> List[str]:
        return self._run_read(
            lambda conn: [
                str(row["output_root"])
                for row in conn.execute(
                    "SELECT DISTINCT output_root FROM jobs WHERE output_root IS NOT NULL AND output_root != ''"
                ).fetchall()
            ]
        )

    def upload_duplicate_summary(self, upload_hash: str) -> Dict:
        if not upload_hash:
            return {"duplicate_upload": False, "upload_count": 1, "previous_count": 0, "matches": []}

        def operation(conn: sqlite3.Connection) -> Dict:
            rows = conn.execute(
                """
                SELECT id, filename, total, completed, status, knowledge_base, source, language,
                       upload_count, duplicate_upload, created_at
                FROM jobs
                WHERE upload_hash = ?
                ORDER BY created_at DESC, id DESC
                """,
                (upload_hash,),
            ).fetchall()
            matches = [dict(row) for row in rows]
            previous_count = len(matches)
            return {
                "duplicate_upload": previous_count > 0,
                "upload_count": previous_count + 1,
                "previous_count": previous_count,
                "matches": matches[:5],
            }

        return self._run_read(operation)

    def migrate_pdf_layout(self, pdf_root: Path, target_dir_for_job: Callable[[Dict], Path]) -> None:
        pdf_root = Path(pdf_root).resolve()

        def operation(conn: sqlite3.Connection) -> List[Dict]:
            rows = conn.execute("SELECT * FROM jobs ORDER BY created_at ASC").fetchall()
            return [dict(row) for row in rows]

        for job in self._run_read(operation):
            legacy_dir = pdf_root / job["id"]
            target_dir = Path(target_dir_for_job(job)).resolve()
            if legacy_dir == target_dir or not legacy_dir.exists() or not legacy_dir.is_dir():
                continue
            target_dir.mkdir(parents=True, exist_ok=True)
            for source in legacy_dir.iterdir():
                destination = target_dir / source.name
                if destination.exists():
                    continue
                source.rename(destination)
            if not any(legacy_dir.iterdir()):
                legacy_dir.rmdir()
            self._replace_pdf_path_prefix(legacy_dir, target_dir)

    def get_job(self, job_id: str) -> Optional[Dict]:
        def operation(conn: sqlite3.Connection) -> Optional[Dict]:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return dict(row) if row else None
        return self._run_read(operation)

    def _replace_pdf_path_prefix(self, old_dir: Path, new_dir: Path) -> None:
        old_dir_text = str(old_dir)
        new_dir_text = str(new_dir)

        def rewrite(path_text: Optional[str]) -> Optional[str]:
            if not path_text:
                return path_text
            path = Path(path_text)
            try:
                relative = path.resolve().relative_to(old_dir.resolve())
            except ValueError:
                return path_text
            return str(new_dir / relative)

        def operation(conn: sqlite3.Connection) -> None:
            item_rows = conn.execute(
                "SELECT id, pdf_path FROM paper_items WHERE pdf_path IS NOT NULL"
            ).fetchall()
            for row in item_rows:
                new_path = rewrite(row["pdf_path"])
                if new_path != row["pdf_path"]:
                    conn.execute("UPDATE paper_items SET pdf_path = ? WHERE id = ?", (new_path, row["id"]))

            attempt_rows = conn.execute(
                "SELECT id, pdf_path FROM channel_attempts WHERE pdf_path IS NOT NULL"
            ).fetchall()
            for row in attempt_rows:
                new_path = rewrite(row["pdf_path"])
                if new_path != row["pdf_path"]:
                    conn.execute("UPDATE channel_attempts SET pdf_path = ? WHERE id = ?", (new_path, row["id"]))

        self._run_write(operation)

    def _backfill_item_sequences(self, conn: sqlite3.Connection) -> None:
        jobs = conn.execute("SELECT id FROM jobs ORDER BY created_at ASC").fetchall()
        for job in jobs:
            rows = conn.execute(
                """
                SELECT id
                FROM paper_items
                WHERE job_id = ? AND sequence IS NULL
                ORDER BY id ASC
                """,
                (job["id"],),
            ).fetchall()
            for index, row in enumerate(rows):
                conn.execute("UPDATE paper_items SET sequence = ? WHERE id = ?", (index, row["id"]))

    def _backfill_upload_hashes(self, conn: sqlite3.Connection) -> None:
        rows = conn.execute(
            """
            SELECT id, upload_path
            FROM jobs
            WHERE upload_hash IS NULL OR upload_hash = ''
            """
        ).fetchall()
        for row in rows:
            upload_path = Path(row["upload_path"])
            if not upload_path.exists() or not upload_path.is_file():
                continue
            upload_hash = _sha256_file(upload_path)
            conn.execute(
                "UPDATE jobs SET upload_hash = ? WHERE id = ?",
                (upload_hash, row["id"]),
            )

    def _refresh_upload_duplicate_flags(self, conn: sqlite3.Connection, upload_hash: str = "") -> None:
        params = []
        where = "upload_hash IS NOT NULL AND upload_hash != ''"
        if upload_hash:
            where += " AND upload_hash = ?"
            params.append(upload_hash)
        hashes = conn.execute(
            f"SELECT DISTINCT upload_hash FROM jobs WHERE {where}",
            params,
        ).fetchall()
        for row in hashes:
            current_hash = row["upload_hash"]
            jobs = conn.execute(
                """
                SELECT id
                FROM jobs
                WHERE upload_hash = ?
                ORDER BY created_at ASC, id ASC
                """,
                (current_hash,),
            ).fetchall()
            for index, job in enumerate(jobs, start=1):
                conn.execute(
                    """
                    UPDATE jobs
                    SET upload_count = ?, duplicate_upload = ?
                    WHERE id = ?
                    """,
                    (index, 1 if index > 1 else 0, job["id"]),
                )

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
            source_rows = conn.execute(
                """
                SELECT COALESCE(NULLIF(TRIM(download_source), ''), '历史来源未记录') AS source,
                       COUNT(*) AS count
                FROM paper_items
                WHERE job_id = ? AND status = 'success'
                GROUP BY COALESCE(NULLIF(TRIM(download_source), ''), '历史来源未记录')
                ORDER BY count DESC, source ASC
                """,
                (job_id,),
            ).fetchall()
            payload["download_source_counts"] = {
                str(row["source"]): int(row["count"] or 0) for row in source_rows
            }
            _apply_counts(payload, _counts_from_items(payload["items"]))
            return payload
        return self._run_read(operation)

    def failure_report_data(self, job_id: str) -> Optional[Dict]:
        def operation(conn: sqlite3.Connection) -> Optional[Dict]:
            job = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not job:
                return None
            items = conn.execute(
                """
                SELECT *
                FROM paper_items
                WHERE job_id = ? AND status != 'success'
                ORDER BY id ASC
                """,
                (job_id,),
            ).fetchall()
            attempts = conn.execute(
                """
                SELECT ca.*
                FROM channel_attempts ca
                JOIN paper_items pi ON pi.id = ca.item_id
                WHERE ca.job_id = ? AND pi.status != 'success'
                ORDER BY ca.item_id ASC, ca.started_at ASC, ca.id ASC
                """,
                (job_id,),
            ).fetchall()
            phases = self._phases_for_job(conn, job_id)
            payload = dict(job)
            payload["items"] = [dict(row) for row in items]
            payload["attempts"] = [dict(row) for row in attempts]
            payload["phases"] = phases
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

    def prepare_metadata_task(self, job_id: str, total: int, output_path: Path, force: bool = False) -> None:
        now = time.time()

        def operation(conn: sqlite3.Connection) -> None:
            if force:
                conn.execute("DELETE FROM metadata_items WHERE job_id = ?", (job_id,))
            counts = conn.execute(
                """
                SELECT
                    COUNT(*) AS completed,
                    SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END) AS success,
                    SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed
                FROM metadata_items
                WHERE job_id = ?
                """,
                (job_id,),
            ).fetchone()
            completed = 0 if force else int(counts["completed"] or 0)
            success = 0 if force else int(counts["success"] or 0)
            failed = 0 if force else int(counts["failed"] or 0)
            conn.execute(
                """
                INSERT INTO metadata_tasks
                    (job_id, status, total, completed, success, failed, output_path,
                     message, created_at, started_at, finished_at, updated_at)
                VALUES (?, 'running', ?, ?, ?, ?, ?, '', ?, ?, NULL, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status = 'running', total = excluded.total,
                    completed = excluded.completed, success = excluded.success,
                    failed = excluded.failed, output_path = excluded.output_path,
                    message = '', started_at = excluded.started_at,
                    finished_at = NULL, updated_at = excluded.updated_at
                """,
                (
                    job_id,
                    int(total),
                    completed,
                    success,
                    failed,
                    str(output_path),
                    now,
                    now,
                    now,
                ),
            )

        self._run_write(operation)

    def queue_metadata_task(self, job_id: str, output_path: Path) -> None:
        now = time.time()

        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO metadata_tasks
                    (job_id, status, total, completed, success, failed, output_path,
                     message, created_at, updated_at)
                VALUES (?, 'queued', 0, 0, 0, 0, ?, '', ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status = 'queued', output_path = excluded.output_path,
                    message = '', finished_at = NULL, updated_at = excluded.updated_at
                """,
                (job_id, str(output_path), now, now),
            )

        self._run_write(operation)

    def metadata_item(self, job_id: str, item_id: int) -> Optional[Dict]:
        def operation(conn: sqlite3.Connection) -> Optional[Dict]:
            row = conn.execute(
                "SELECT * FROM metadata_items WHERE job_id = ? AND item_id = ?",
                (job_id, item_id),
            ).fetchone()
            return dict(row) if row else None

        return self._run_read(operation)

    def save_metadata_item(
        self,
        job_id: str,
        item_id: int,
        doi: str,
        status: str,
        payload_json: str = "",
        error: str = "",
        pdf_size: int = 0,
        pdf_mtime_ns: int = 0,
    ) -> None:
        now = time.time()

        def operation(conn: sqlite3.Connection) -> None:
            previous = conn.execute(
                "SELECT status FROM metadata_items WHERE job_id = ? AND item_id = ?",
                (job_id, item_id),
            ).fetchone()
            conn.execute(
                """
                INSERT INTO metadata_items
                    (job_id, item_id, doi, status, payload_json, error,
                     pdf_size, pdf_mtime_ns, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id, item_id) DO UPDATE SET
                    doi = excluded.doi, status = excluded.status,
                    payload_json = excluded.payload_json, error = excluded.error,
                    pdf_size = excluded.pdf_size, pdf_mtime_ns = excluded.pdf_mtime_ns,
                    updated_at = excluded.updated_at
                """,
                (job_id, item_id, doi, status, payload_json, error, pdf_size, pdf_mtime_ns, now),
            )
            previous_status = previous["status"] if previous else ""
            completed_delta = 0 if previous else 1
            success_delta = int(status == "success") - int(previous_status == "success")
            failed_delta = int(status == "failed") - int(previous_status == "failed")
            conn.execute(
                """
                UPDATE metadata_tasks
                SET completed = completed + ?, success = success + ?, failed = failed + ?, updated_at = ?
                WHERE job_id = ?
                """,
                (completed_delta, success_delta, failed_delta, now, job_id),
            )

        self._run_write(operation)

    def metadata_rows(self, job_id: str, item_ids: Iterable[int]) -> List[Dict]:
        item_id_set = {int(item_id) for item_id in item_ids}
        if not item_id_set:
            return []

        def operation(conn: sqlite3.Connection) -> List[Dict]:
            rows = conn.execute(
                """
                SELECT m.*, p.sequence
                FROM metadata_items AS m
                JOIN paper_items AS p ON p.id = m.item_id
                WHERE m.job_id = ? AND m.status = 'success'
                ORDER BY COALESCE(p.sequence, p.id), p.id
                """,
                (job_id,),
            ).fetchall()
            return [dict(row) for row in rows if row["item_id"] in item_id_set]

        return self._run_read(operation)

    def final_metadata_item_ids(self, job_id: str) -> set[int]:
        """Return papers whose latest audit decision permits final-library export.

        The PDF existence check remains in MetadataWriter because SQLite should not
        be responsible for inspecting the filesystem. A paper is eligible only
        when its latest audit is automatically passed or manually kept, and that
        audit did not identify a mismatched or broken PDF.
        """
        def operation(conn: sqlite3.Connection) -> set[int]:
            rows = conn.execute(
                """
                SELECT p.id
                FROM paper_items AS p
                JOIN audit_items AS a ON a.id = (
                    SELECT latest.id
                    FROM audit_items AS latest
                    WHERE latest.paper_item_id = p.id
                    ORDER BY latest.updated_at DESC, latest.id DESC
                    LIMIT 1
                )
                WHERE p.job_id = ?
                  AND p.status = 'success'
                  AND p.pdf_path IS NOT NULL
                  AND p.pdf_path != ''
                  AND a.audit_status IN ('passed', 'confirmed_relevant')
                  AND COALESCE(a.identity_status, '') NOT IN ('mismatch', 'broken')
                  AND NOT EXISTS (
                      SELECT 1
                      FROM quarantine_records AS q
                      WHERE q.audit_item_id = a.id AND q.status = 'quarantined'
                  )
                """,
                (job_id,),
            ).fetchall()
            return {int(row["id"]) for row in rows}

        return self._run_read(operation)

    def latest_audit_update_for_job(self, job_id: str) -> float:
        """Return the newest audit/review timestamp affecting one download job."""
        def operation(conn: sqlite3.Connection) -> float:
            row = conn.execute(
                """
                SELECT MAX(a.updated_at) AS updated_at
                FROM audit_items AS a
                JOIN paper_items AS p ON p.id = a.paper_item_id
                WHERE p.job_id = ?
                """,
                (job_id,),
            ).fetchone()
            return float(row["updated_at"] or 0) if row else 0.0

        return self._run_read(operation)

    def finish_metadata_task(self, job_id: str, output_path: Path, message: str = "") -> None:
        now = time.time()

        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE metadata_tasks
                SET status = 'finished', output_path = ?, message = ?, finished_at = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (str(output_path), message, now, now, job_id),
            )

        self._run_write(operation)

    def fail_metadata_task(self, job_id: str, message: str) -> None:
        now = time.time()

        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                UPDATE metadata_tasks
                SET status = 'error', message = ?, finished_at = ?, updated_at = ?
                WHERE job_id = ?
                """,
                (message[:1000], now, now, job_id),
            )

        self._run_write(operation)

    def metadata_task(self, job_id: str) -> Optional[Dict]:
        def operation(conn: sqlite3.Connection) -> Optional[Dict]:
            row = conn.execute("SELECT * FROM metadata_tasks WHERE job_id = ?", (job_id,)).fetchone()
            return dict(row) if row else None

        return self._run_read(operation)

    def list_metadata_overview(self) -> List[Dict]:
        """Return every uploaded DOI file together with its metadata task progress."""
        def operation(conn: sqlite3.Connection) -> List[Dict]:
            rows = conn.execute(
                """
                SELECT
                    j.id, j.filename, j.status AS job_status, j.total AS doi_total,
                    j.success AS success_pdf_count, j.knowledge_base, j.source,
                    j.language, j.created_at, j.updated_at,
                    COALESCE(m.status, 'pending') AS metadata_status,
                    COALESCE(m.total, 0) AS metadata_total,
                    COALESCE(m.completed, 0) AS metadata_completed,
                    COALESCE(m.success, 0) AS metadata_success,
                    COALESCE(m.failed, 0) AS metadata_failed,
                    COALESCE(m.output_path, '') AS metadata_output_path,
                    COALESCE(m.message, '') AS metadata_message,
                    m.started_at AS metadata_started_at,
                    m.finished_at AS metadata_finished_at,
                    m.updated_at AS metadata_updated_at
                FROM jobs AS j
                LEFT JOIN metadata_tasks AS m ON m.job_id = j.id
                ORDER BY j.created_at DESC, j.id DESC
                """
            ).fetchall()
            return [dict(row) for row in rows]

        return self._run_read(operation)

    def library_success_counts(self) -> Dict[str, int]:
        """Count successful PDF records by knowledge base for the live UI totals."""
        def operation(conn: sqlite3.Connection) -> Dict[str, int]:
            rows = conn.execute(
                """
                SELECT j.knowledge_base, COUNT(*) AS success_pdf_count
                FROM paper_items AS p
                JOIN jobs AS j ON j.id = p.job_id
                WHERE p.status = 'success' AND p.pdf_path IS NOT NULL AND p.pdf_path != ''
                GROUP BY j.knowledge_base
                """
            ).fetchall()
            return {str(row["knowledge_base"]): int(row["success_pdf_count"] or 0) for row in rows}

        return self._run_read(operation)

    def recoverable_metadata_jobs(self) -> List[str]:
        def operation(conn: sqlite3.Connection) -> List[str]:
            rows = conn.execute(
                """
                SELECT job_id FROM metadata_tasks
                WHERE status IN ('queued', 'running', 'interrupted')
                ORDER BY updated_at ASC
                """
            ).fetchall()
            return [row["job_id"] for row in rows]

        return self._run_read(operation)

    def interrupt_running_metadata_tasks(self) -> None:
        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE metadata_tasks SET status = 'interrupted', updated_at = ? WHERE status = 'running'",
                (time.time(),),
            )

        self._run_write(operation)

    def metadata_cache_get(self, doi: str) -> Optional[Dict]:
        doi_key = (doi or "").strip().lower()
        if not doi_key:
            return None

        def operation(conn: sqlite3.Connection) -> Optional[Dict]:
            row = conn.execute("SELECT * FROM metadata_cache WHERE doi_key = ?", (doi_key,)).fetchone()
            return dict(row) if row else None

        return self._run_read(operation)

    def metadata_cache_set(
        self,
        doi: str,
        source: str,
        status: str,
        payload_json: str = "",
        error: str = "",
    ) -> None:
        doi_key = (doi or "").strip().lower()
        if not doi_key:
            return

        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO metadata_cache (doi_key, source, status, payload_json, error, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(doi_key) DO UPDATE SET
                    source = excluded.source, status = excluded.status,
                    payload_json = excluded.payload_json, error = excluded.error,
                    fetched_at = excluded.fetched_at
                """,
                (doi_key, source, status, payload_json, error[:1000], time.time()),
            )

        self._run_write(operation)

    # Problem-directory metadata exports deliberately use their own task
    # tables.  They read the audit/database evidence but never alter PDF or
    # audit records, so the long-running export cannot interfere with a
    # download or quality-audit task.
    def create_problem_metadata_export(self, export_id: str, categories: Iterable[str]) -> None:
        now = time.time()
        categories = list(dict.fromkeys(str(category) for category in categories))

        def operation(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO problem_metadata_exports
                    (id, status, stage, created_at, updated_at)
                VALUES (?, 'queued', 'queued', ?, ?)
                """,
                (export_id, now, now),
            )
            conn.executemany(
                """
                INSERT INTO problem_metadata_export_groups
                    (export_id, category, status, updated_at)
                VALUES (?, ?, 'queued', ?)
                """,
                [(export_id, category, now) for category in categories],
            )

        self._run_write(operation)

    def active_problem_metadata_export(self) -> Optional[Dict]:
        return self._run_read(
            lambda conn: (
                dict(row)
                if (row := conn.execute(
                    """
                    SELECT * FROM problem_metadata_exports
                    WHERE status IN ('queued', 'running')
                    ORDER BY created_at DESC LIMIT 1
                    """
                ).fetchone())
                else None
            )
        )

    def _problem_metadata_export_payload(self, conn: sqlite3.Connection, export_id: str) -> Optional[Dict]:
        row = conn.execute("SELECT * FROM problem_metadata_exports WHERE id = ?", (export_id,)).fetchone()
        if not row:
            return None
        payload = dict(row)
        groups = conn.execute(
            """
            SELECT * FROM problem_metadata_export_groups
            WHERE export_id = ?
            ORDER BY CASE category
                WHEN 'check' THEN 1 WHEN 'quarantine' THEN 2 WHEN 'identity_mismatch' THEN 3 ELSE 99 END
            """,
            (export_id,),
        ).fetchall()
        payload["groups"] = [dict(group) for group in groups]
        return payload

    def get_problem_metadata_export(self, export_id: str) -> Optional[Dict]:
        return self._run_read(lambda conn: self._problem_metadata_export_payload(conn, export_id))

    def latest_problem_metadata_export(self) -> Optional[Dict]:
        def operation(conn: sqlite3.Connection) -> Optional[Dict]:
            row = conn.execute(
                "SELECT id FROM problem_metadata_exports ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            return self._problem_metadata_export_payload(conn, row["id"]) if row else None

        return self._run_read(operation)

    def update_problem_metadata_export(self, export_id: str, **values) -> None:
        allowed = {
            "status", "stage", "total", "completed", "matched", "unmatched", "failed",
            "message", "started_at", "finished_at",
        }
        updates = [(key, value) for key, value in values.items() if key in allowed]
        if not updates:
            return
        assignments = ", ".join(f"{key} = ?" for key, _ in updates)
        params = [value for _, value in updates] + [time.time(), export_id]
        self._run_write(
            lambda conn: conn.execute(
                f"UPDATE problem_metadata_exports SET {assignments}, updated_at = ? WHERE id = ?", params
            )
        )

    def update_problem_metadata_export_group(self, export_id: str, category: str, **values) -> None:
        allowed = {
            "status", "total", "completed", "matched", "unmatched", "failed",
            "output_path", "output_size", "message",
        }
        updates = [(key, value) for key, value in values.items() if key in allowed]
        if not updates:
            return
        assignments = ", ".join(f"{key} = ?" for key, _ in updates)
        params = [value for _, value in updates] + [time.time(), export_id, category]
        self._run_write(
            lambda conn: conn.execute(
                f"""
                UPDATE problem_metadata_export_groups
                SET {assignments}, updated_at = ?
                WHERE export_id = ? AND category = ?
                """,
                params,
            )
        )

    def recover_problem_metadata_exports(self) -> List[str]:
        """Return unfinished exports after safely moving active work back to the queue."""
        now = time.time()

        def operation(conn: sqlite3.Connection) -> List[str]:
            conn.execute(
                """
                UPDATE problem_metadata_exports
                SET status = 'queued', stage = 'queued',
                    message = '服务重启后等待恢复', updated_at = ?
                WHERE status = 'running'
                """,
                (now,),
            )
            rows = conn.execute(
                """
                SELECT id FROM problem_metadata_exports
                WHERE status = 'queued' ORDER BY created_at ASC
                """
            ).fetchall()
            return [str(row["id"]) for row in rows]

        return self._run_write(operation)

    def problem_metadata_source_index(self, paths: Iterable[Path | str]) -> Dict[str, Dict]:
        """Return evidence only for PDFs that are currently in the three issue folders.

        A full historical audit database can be several GB.  Querying every
        audit row before showing any UI progress made exports appear stuck.
        This method uses the current PDF paths in small, indexed batches.
        """
        path_values = list(dict.fromkeys(str(Path(path).resolve()) for path in paths))
        if not path_values:
            return {}

        def operation(conn: sqlite3.Connection) -> Dict[str, Dict]:
            index: Dict[str, Dict] = {}
            records: Dict[int, Dict] = {}

            def register(row: sqlite3.Row | Dict) -> Dict:
                incoming = dict(row)
                audit_id = int(incoming["id"])
                record = records.setdefault(audit_id, incoming)
                if record is not incoming:
                    for key, value in incoming.items():
                        if value is not None and (not record.get(key)):
                            record[key] = value
                return record

            def add_paths(record: Dict) -> None:
                for raw_path in (
                    record.get("pdf_path"), record.get("quarantine_path"),
                    record.get("check_path"), record.get("quarantine_original_path"),
                    record.get("check_original_path"),
                ):
                    if raw_path:
                        index.setdefault(str(Path(str(raw_path)).resolve()).lower(), record)

            for offset in range(0, len(path_values), 800):
                chunk = path_values[offset:offset + 800]
                placeholders = ", ".join("?" for _ in chunk)
                lookups = (
                    "SELECT a.* FROM audit_items AS a "
                    f"WHERE a.pdf_path IN ({placeholders}) ORDER BY a.updated_at DESC, a.id DESC",
                    "SELECT a.*, c.original_path AS check_original_path, c.check_path AS check_path "
                    "FROM check_records AS c JOIN audit_items AS a ON a.id = c.audit_item_id "
                    f"WHERE c.check_path IN ({placeholders}) ORDER BY a.updated_at DESC, a.id DESC",
                    "SELECT a.*, q.original_path AS quarantine_original_path, q.quarantine_path, "
                    "q.reason AS quarantine_reason FROM quarantine_records AS q "
                    "JOIN audit_items AS a ON a.id = q.audit_item_id "
                    f"WHERE q.quarantine_path IN ({placeholders}) ORDER BY a.updated_at DESC, a.id DESC",
                )
                for sql in lookups:
                    for row in conn.execute(sql, chunk).fetchall():
                        add_paths(register(row))

            audit_ids = list(records)
            for offset in range(0, len(audit_ids), 800):
                chunk = audit_ids[offset:offset + 800]
                placeholders = ", ".join("?" for _ in chunk)
                for row in conn.execute(
                    "SELECT audit_item_id, original_path, quarantine_path, reason "
                    "FROM quarantine_records WHERE audit_item_id IN (" + placeholders + ") "
                    "ORDER BY id DESC",
                    chunk,
                ).fetchall():
                    record = records[int(row["audit_item_id"])]
                    if not record.get("quarantine_path"):
                        record["quarantine_path"] = row["quarantine_path"]
                        record["quarantine_original_path"] = row["original_path"]
                        record["quarantine_reason"] = row["reason"]
                for row in conn.execute(
                    "SELECT audit_item_id, original_path, check_path FROM check_records "
                    "WHERE audit_item_id IN (" + placeholders + ") ORDER BY id DESC",
                    chunk,
                ).fetchall():
                    record = records[int(row["audit_item_id"])]
                    if not record.get("check_path"):
                        record["check_path"] = row["check_path"]
                        record["check_original_path"] = row["original_path"]

            paper_ids = list({int(record["paper_item_id"]) for record in records.values() if record.get("paper_item_id")})
            papers: Dict[int, Dict] = {}
            payloads: Dict[int, str] = {}
            for offset in range(0, len(paper_ids), 800):
                chunk = paper_ids[offset:offset + 800]
                placeholders = ", ".join("?" for _ in chunk)
                papers.update({int(row["id"]): dict(row) for row in conn.execute(
                    "SELECT * FROM paper_items WHERE id IN (" + placeholders + ")", chunk
                ).fetchall()})
                for row in conn.execute(
                    "SELECT item_id, payload_json FROM metadata_items WHERE item_id IN (" + placeholders + ") "
                    "ORDER BY updated_at DESC",
                    chunk,
                ).fetchall():
                    payloads.setdefault(int(row["item_id"]), row["payload_json"])
            for record in records.values():
                paper = papers.get(int(record["paper_item_id"])) if record.get("paper_item_id") else None
                if paper:
                    record.update({
                        "paper_doi": paper.get("doi"), "source_title": paper.get("source_title"),
                        "source_abstract": paper.get("source_abstract"), "source_keywords": paper.get("source_keywords"),
                        "source_authors": paper.get("source_authors"), "source_year": paper.get("source_year"),
                        "download_source": paper.get("download_source"), "paper_job_id": paper.get("job_id"),
                        "metadata_payload": payloads.get(int(record["paper_item_id"])),
                    })
                add_paths(record)
            return index

        return self._run_read(operation)

    def start_phase(self, job_id: str, phase_key: str, label: str, total: int) -> int:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> int:
            # A new download round makes every older validation result stale.
            # Keep its run_id for history, but never present it as the validation
            # result of PDFs that are still being downloaded.
            if phase_key != "validation":
                conn.execute(
                    """
                    UPDATE job_phases
                    SET label = 'PDF 统一校验（等待全部下载来源完成）', status = 'queued',
                        total = 0, completed = 0, success = 0, failed = 0, broken = 0,
                        started_at = NULL, finished_at = NULL, updated_at = ?
                    WHERE job_id = ? AND phase_key = 'validation'
                    """,
                    (now, job_id),
                )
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
        download_source: str = "",
    ) -> None:
        now = time.time()
        def operation(conn: sqlite3.Connection) -> None:
            error_category = classify_error_category(status, error)
            conn.execute(
                """
                UPDATE channel_attempts
                SET status = ?, pdf_path = COALESCE(?, pdf_path), error = ?, error_category = ?,
                    download_source = COALESCE(NULLIF(?, ''), download_source),
                    finished_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    status, str(pdf_path) if pdf_path else None, error, error_category,
                    download_source, now, now, attempt_id,
                ),
            )
            item_status = keep_item_status or status
            item_category = classify_error_category(item_status, error)
            conn.execute(
                """
                UPDATE paper_items
                SET status = ?, previous_status = NULL, pdf_path = COALESCE(?, pdf_path),
                    error = ?, error_category = ?,
                    download_source = COALESCE(NULLIF(?, ''), download_source), updated_at = ?
                WHERE id = ?
                """,
                (
                    item_status, str(pdf_path) if pdf_path else None, error, item_category,
                    download_source, now, item_id,
                ),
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
                SET status = 'queued', error = '', error_category = '', updated_at = ?
                WHERE job_id = ? AND status IN ('failed', 'broken', 'timeout')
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
                    SET status = 'queued', previous_status = NULL, error = '', error_category = '', updated_at = ?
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
            error_category = classify_error_category(status, error)
            conn.execute(
                """
                UPDATE paper_items
                SET status = ?, previous_status = NULL, pdf_path = COALESCE(?, pdf_path),
                    error = ?, error_category = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, str(pdf_path) if pdf_path else None, error, error_category, now, item_id),
            )
        self._run_write(operation)

    def list_precheck_items(self, status: str = "", limit: int = 500) -> List[Dict]:
        def operation(conn):
            where, params = "", []
            if status:
                where = "WHERE p.precheck_status = ?"
                params.append(status)
            params.append(max(1, min(int(limit), 2000)))
            rows = conn.execute(
                f"""
                SELECT p.*, j.knowledge_base, j.language, j.source, j.filename
                FROM paper_items AS p JOIN jobs AS j ON j.id = p.job_id
                {where}
                ORDER BY p.updated_at DESC LIMIT ?
                """,
                params,
            ).fetchall()
            return [dict(row) for row in rows]
        return self._run_read(operation)

    def validation_broken_pdf_paths(self) -> List[str]:
        """Return distinct PDF paths previously marked broken by validation."""
        return self._run_read(
            lambda conn: [
                str(row["pdf_path"])
                for row in conn.execute(
                    """
                    SELECT DISTINCT COALESCE(a.pdf_path, p.pdf_path) AS pdf_path
                    FROM channel_attempts AS a
                    JOIN paper_items AS p ON p.id = a.item_id
                    WHERE a.channel = 'validation' AND a.status = 'broken'
                      AND COALESCE(a.pdf_path, p.pdf_path) IS NOT NULL
                      AND TRIM(COALESCE(a.pdf_path, p.pdf_path)) != ''
                    """
                ).fetchall()
            ]
        )

    def precheck_summary(self) -> Dict:
        def operation(conn):
            rows = conn.execute(
                """
                SELECT p.precheck_status AS status, COUNT(*) AS count
                FROM paper_items AS p
                WHERE p.precheck_status IS NOT NULL
                GROUP BY p.precheck_status
                """
            ).fetchall()
            counts = {str(row["status"]): int(row["count"]) for row in rows}
            by_knowledge_base = {}
            kb_rows = conn.execute(
                """
                SELECT j.knowledge_base, p.precheck_status AS status, COUNT(*) AS count
                FROM paper_items AS p JOIN jobs AS j ON j.id = p.job_id
                WHERE p.precheck_status IS NOT NULL
                GROUP BY j.knowledge_base, p.precheck_status
                """
            ).fetchall()
            for row in kb_rows:
                by_knowledge_base.setdefault(str(row["knowledge_base"] or "unknown"), {})[str(row["status"])] = int(row["count"])
            unique_row = conn.execute(
                """
                SELECT COUNT(DISTINCT LOWER(TRIM(p.doi))) AS count
                FROM paper_items AS p
                WHERE p.precheck_status IS NOT NULL AND TRIM(p.doi) != ''
                """
            ).fetchone()
            total = sum(counts.values())
            unique_dois = int(unique_row["count"] or 0) if unique_row else 0
            return {
                "total": total,
                "unique_dois": unique_dois,
                "duplicate_records": max(0, total - unique_dois),
                "processed": max(0, total - counts.get("pending", 0)),
                "counts": counts,
                "download": counts.get("accepted", 0),
                "excluded": counts.get("rejected", 0) + counts.get("metadata_mismatch", 0),
                "manual_review": counts.get("manual_review", 0) + counts.get("deferred", 0) + counts.get("expert_review", 0),
                "pending": counts.get("pending", 0),
                "by_knowledge_base": by_knowledge_base,
            }
        return self._run_read(operation)

    def precheck_report_rows(self) -> List[Dict]:
        def operation(conn):
            rows = conn.execute(
                """
                SELECT p.id, p.job_id, j.filename, j.knowledge_base, j.source, j.language,
                       p.doi, p.source_record_id, p.source_title, p.canonical_title,
                       p.source_abstract, p.canonical_abstract, p.source_keywords,
                       p.canonical_keywords, p.source_authors, p.source_year,
                       p.metadata_status, p.metadata_source, p.rule_version,
                       p.title_similarity, p.relevance_score, p.precheck_status,
                       p.precheck_reason, p.reviewed_by, p.reviewed_at, p.review_note
                FROM paper_items AS p JOIN jobs AS j ON j.id = p.job_id
                WHERE p.precheck_status IS NOT NULL
                ORDER BY p.updated_at DESC, p.id DESC
                """
            ).fetchall()
            output = []
            for raw in rows:
                row = dict(raw)
                decision = str(row.get("precheck_status") or "pending")
                row["download_action"] = (
                    "download" if decision == "accepted"
                    else "exclude" if decision in {"rejected", "metadata_mismatch"}
                    else "manual_review"
                )
                output.append(row)
            return output
        return self._run_read(operation)

    def get_item_by_id(self, item_id: int) -> Optional[Dict]:
        return self._run_read(
            lambda conn: (
                dict(row)
                if (row := conn.execute("SELECT * FROM paper_items WHERE id = ?", (item_id,)).fetchone())
                else None
            )
        )

    def pdf_inventory(self) -> Dict[str, Dict]:
        def operation(conn):
            rows = conn.execute(
                """
                SELECT p.*, j.knowledge_base, j.language, j.source
                FROM paper_items AS p JOIN jobs AS j ON j.id = p.job_id
                WHERE p.pdf_path IS NOT NULL AND p.pdf_path != ''
                ORDER BY p.updated_at DESC
                """
            ).fetchall()
            return {str(Path(row["pdf_path"]).resolve()).lower(): dict(row) for row in rows}
        return self._run_read(operation)

    def create_audit_job(
        self,
        audit_id: str,
        knowledge_base: str = "",
        mode: str = "full",
        automatic: bool = False,
        strategy: str = "metadata_first",
        paper_job_id: str = "",
    ) -> None:
        now = time.time()
        def operation(conn):
            conn.execute(
                """
                INSERT INTO audit_jobs
                    (id, status, knowledge_base, mode, automatic, strategy, paper_job_id, created_at, updated_at)
                VALUES (?, 'queued', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    knowledge_base,
                    mode,
                    1 if automatic else 0,
                    strategy,
                    paper_job_id,
                    now,
                    now,
                ),
            )
        self._run_write(operation)

    def update_audit_job(self, audit_id: str, **values) -> None:
        allowed = {
            "status", "total", "completed", "relevant", "irrelevant", "manual_review",
            "identity_mismatch", "broken", "metadata_fast", "pdf_fallback", "metadata_missing",
            "fulltext_scanned", "suggested_quarantine", "ocr_required",
            "message", "started_at", "finished_at",
        }
        updates = [(key, value) for key, value in values.items() if key in allowed]
        if not updates:
            return
        assignments = ", ".join(f"{key} = ?" for key, _ in updates)
        params = [value for _, value in updates] + [time.time(), audit_id]
        def operation(conn):
            conn.execute(
                f"UPDATE audit_jobs SET {assignments}, updated_at = ? WHERE id = ?",
                params,
            )
        self._run_write(operation)

    def list_audit_jobs(self) -> List[Dict]:
        return self._run_read(
            lambda conn: [dict(row) for row in conn.execute("SELECT * FROM audit_jobs ORDER BY created_at DESC").fetchall()]
        )

    def list_recoverable_audit_jobs(self) -> List[Dict]:
        return self._run_read(
            lambda conn: [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM audit_jobs WHERE status IN ('queued', 'running') ORDER BY created_at"
                ).fetchall()
            ]
        )

    def has_active_audit_job(self) -> bool:
        return self._run_read(
            lambda conn: conn.execute(
                "SELECT 1 FROM audit_jobs WHERE status IN ('queued', 'running') LIMIT 1"
            ).fetchone()
            is not None
        )

    def latest_audit_file_signatures(self, exclude_audit_id: str = "") -> Dict[str, tuple[int, int]]:
        def operation(conn):
            sql = """
                SELECT pdf_path, file_size, file_mtime_ns
                FROM audit_items
                WHERE file_size IS NOT NULL AND file_mtime_ns IS NOT NULL
            """
            params = []
            if exclude_audit_id:
                sql += " AND audit_job_id != ?"
                params.append(exclude_audit_id)
            sql += " ORDER BY updated_at DESC, id DESC"
            signatures: Dict[str, tuple[int, int]] = {}
            for row in conn.execute(sql, params).fetchall():
                key = str(row["pdf_path"]).lower()
                signatures.setdefault(key, (int(row["file_size"]), int(row["file_mtime_ns"])))
            return signatures
        return self._run_read(operation)

    def get_audit_job(self, audit_id: str) -> Optional[Dict]:
        return self._run_read(
            lambda conn: (
                dict(row)
                if (row := conn.execute("SELECT * FROM audit_jobs WHERE id = ?", (audit_id,)).fetchone())
                else None
            )
        )

    def save_audit_item(self, audit_id: str, payload: Dict) -> None:
        now = time.time()
        def operation(conn):
            conn.execute(
                """
                INSERT INTO audit_items
                    (audit_job_id, paper_item_id, knowledge_base, language, pdf_path, expected_doi,
                     detected_pdf_doi, canonical_title, pdf_title, title_similarity, identity_status,
                     relevance_status, relevance_score, audit_status, reason, file_sha256,
                     file_size, file_mtime_ns, audit_method, metadata_source,
                     metadata_completeness, fulltext_quality, fulltext_pages, fulltext_scanned_pages,
                     fulltext_extracted_pages, fulltext_characters, fulltext_coverage,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(audit_job_id, pdf_path) DO UPDATE SET
                    paper_item_id = excluded.paper_item_id,
                    detected_pdf_doi = excluded.detected_pdf_doi,
                    canonical_title = excluded.canonical_title,
                    pdf_title = excluded.pdf_title,
                    title_similarity = excluded.title_similarity,
                    identity_status = excluded.identity_status,
                    relevance_status = excluded.relevance_status,
                    relevance_score = excluded.relevance_score,
                    audit_status = excluded.audit_status,
                    reason = excluded.reason,
                    file_sha256 = excluded.file_sha256,
                    file_size = excluded.file_size,
                    file_mtime_ns = excluded.file_mtime_ns,
                    audit_method = excluded.audit_method,
                    metadata_source = excluded.metadata_source,
                    metadata_completeness = excluded.metadata_completeness,
                    fulltext_quality = excluded.fulltext_quality,
                    fulltext_pages = excluded.fulltext_pages,
                    fulltext_scanned_pages = excluded.fulltext_scanned_pages,
                    fulltext_extracted_pages = excluded.fulltext_extracted_pages,
                    fulltext_characters = excluded.fulltext_characters,
                    fulltext_coverage = excluded.fulltext_coverage,
                    updated_at = excluded.updated_at
                """,
                (
                    audit_id,
                    payload.get("paper_item_id"),
                    payload.get("knowledge_base", ""),
                    payload.get("language", ""),
                    payload.get("pdf_path", ""),
                    payload.get("expected_doi", ""),
                    payload.get("detected_pdf_doi", ""),
                    payload.get("canonical_title", ""),
                    payload.get("pdf_title", ""),
                    payload.get("title_similarity"),
                    payload.get("identity_status", ""),
                    payload.get("relevance_status", ""),
                    payload.get("relevance_score"),
                    payload.get("audit_status", "manual_review"),
                    payload.get("reason", ""),
                    payload.get("file_sha256", ""),
                    payload.get("file_size"),
                    payload.get("file_mtime_ns"),
                    payload.get("audit_method", "pdf_full"),
                    payload.get("metadata_source", ""),
                    payload.get("metadata_completeness", ""),
                    payload.get("fulltext_quality", ""),
                    payload.get("fulltext_pages"),
                    payload.get("fulltext_scanned_pages"),
                    payload.get("fulltext_extracted_pages"),
                    payload.get("fulltext_characters"),
                    payload.get("fulltext_coverage"),
                    now,
                    now,
                ),
            )
        self._run_write(operation)

    def list_audit_items(
        self,
        audit_id: str,
        status: str = "",
        limit: int = 500,
        offset: int = 0,
        knowledge_base: str = "",
    ) -> List[Dict]:
        def operation(conn):
            sql = "SELECT * FROM audit_items WHERE audit_job_id = ?"
            params = [audit_id]
            if status == "identity_mismatch":
                # Identity issues remain visible after their PDF was moved to
                # the dedicated directory, where audit_status becomes
                # ``quarantined`` but identity_status stays ``mismatch``.
                sql += " AND identity_status = 'mismatch'"
            elif status:
                sql += " AND audit_status = ?"
                params.append(status)
            if knowledge_base:
                sql += " AND knowledge_base = ?"
                params.append(knowledge_base)
            sql += " ORDER BY id DESC LIMIT ? OFFSET ?"
            params.extend([max(1, min(int(limit), 100000)), max(0, int(offset))])
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        return self._run_read(operation)

    def identity_repair_candidates(self, audit_id: str, knowledge_base: str = "") -> List[Dict]:
        """Return only high-confidence mismatches approved by re-verification."""
        def operation(conn):
            sql = """
                SELECT a.*, p.job_id AS paper_job_id, p.pdf_path AS paper_pdf_path,
                       q.original_path, q.quarantine_path, q.status AS quarantine_status
                FROM audit_items AS a
                LEFT JOIN paper_items AS p ON p.id = a.paper_item_id
                LEFT JOIN quarantine_records AS q ON q.id = (
                    SELECT q2.id FROM quarantine_records AS q2
                    WHERE q2.audit_item_id = a.id AND q2.status = 'quarantined'
                    ORDER BY q2.id DESC LIMIT 1
                )
                WHERE a.audit_job_id = ? AND a.identity_status = 'mismatch'
                  AND COALESCE(a.identity_repair_status, '') IN ('confirmed', 'failed')
            """
            params = [audit_id]
            if knowledge_base:
                sql += " AND a.knowledge_base = ?"
                params.append(knowledge_base)
            sql += " ORDER BY a.id ASC"
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        return self._run_read(operation)

    def identity_reverify_candidates(self, audit_id: str, knowledge_base: str = "") -> List[Dict]:
        """Return exactly the existing mismatch set; never rescan the library."""
        def operation(conn):
            sql = """
                SELECT a.*, p.job_id AS paper_job_id, p.pdf_path AS paper_pdf_path,
                       q.id AS quarantine_record_id, q.original_path, q.quarantine_path,
                       q.status AS quarantine_status
                FROM audit_items AS a
                LEFT JOIN paper_items AS p ON p.id = a.paper_item_id
                LEFT JOIN quarantine_records AS q ON q.id = (
                    SELECT q2.id FROM quarantine_records AS q2
                    WHERE q2.audit_item_id = a.id AND q2.status = 'quarantined'
                    ORDER BY q2.id DESC LIMIT 1
                )
                WHERE a.audit_job_id = ? AND a.identity_status = 'mismatch'
                  AND COALESCE(a.identity_repair_status, '') != 'reverify_running'
            """
            params = [audit_id]
            if knowledge_base:
                sql += " AND a.knowledge_base = ?"
                params.append(knowledge_base)
            sql += " ORDER BY a.id ASC"
            return [dict(row) for row in conn.execute(sql, params).fetchall()]
        return self._run_read(operation)

    def mark_identity_reverify_running(self, item_id: int) -> None:
        self.set_identity_repair_state(item_id, "reverify_running", "Rechecking identity using saved paper_metadata")

    def complete_identity_reverification(
        self,
        item_id: int,
        pdf_path: Path,
        identity: Dict,
        audit_status: str,
        reason: str,
    ) -> str:
        """Persist a conservative re-verification result and keep the expected DOI unchanged."""
        now = time.time()
        detected = "; ".join(identity.get("detected_dois") or [])
        identity_status = str(identity.get("status") or "unverified")
        repair_state = "confirmed" if identity_status == "mismatch" else "reverified"
        def operation(conn):
            row = conn.execute("SELECT paper_item_id FROM audit_items WHERE id = ?", (item_id,)).fetchone()
            if not row:
                raise ValueError("audit item not found")
            conn.execute(
                """
                UPDATE audit_items
                SET pdf_path = ?, detected_pdf_doi = ?, pdf_title = ?, title_similarity = ?,
                    identity_status = ?, audit_status = ?, reason = ?,
                    identity_repair_status = ?, identity_repair_reason = ?,
                    identity_repair_updated_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    str(pdf_path), detected, str(identity.get("pdf_title") or ""),
                    identity.get("title_similarity"), identity_status, audit_status, reason[:4000],
                    repair_state, reason[:4000], now, now, item_id,
                ),
            )
            if row["paper_item_id"]:
                conn.execute(
                    """
                    UPDATE paper_items
                    SET status = 'success', previous_status = NULL, pdf_path = ?,
                        identity_status = ?, identity_reason = ?, pdf_detected_doi = ?,
                        pdf_detected_title = ?, title_similarity = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        str(pdf_path), identity_status, reason[:4000], detected,
                        str(identity.get("pdf_title") or ""), identity.get("title_similarity"), now,
                        row["paper_item_id"],
                    ),
                )
                job = conn.execute("SELECT job_id FROM paper_items WHERE id = ?", (row["paper_item_id"],)).fetchone()
                self._refresh_counts(conn, str(job["job_id"]))
                return str(job["job_id"])
            return ""
        return str(self._run_write(operation) or "")

    def set_identity_repair_state(self, item_id: int, status: str, reason: str = "") -> None:
        now = time.time()
        def operation(conn):
            increment = 1 if status == "running" else 0
            conn.execute(
                """
                UPDATE audit_items
                SET identity_repair_status = ?, identity_repair_reason = ?,
                    identity_repair_attempts = COALESCE(identity_repair_attempts, 0) + ?,
                    identity_repair_updated_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (status, reason[:4000], increment, now, now, item_id),
            )
        self._run_write(operation)

    def complete_identity_repair(self, item_id: int, pdf_path: Path, identity: Dict, reason: str = "") -> str:
        """Link a verified replacement PDF back to its original DOI record."""
        now = time.time()
        detected = "; ".join(identity.get("detected_dois") or [])
        def operation(conn):
            item = conn.execute("SELECT paper_item_id FROM audit_items WHERE id = ?", (item_id,)).fetchone()
            if not item:
                raise ValueError("audit item not found")
            conn.execute(
                """
                UPDATE audit_items
                SET pdf_path = ?, detected_pdf_doi = ?, pdf_title = ?, title_similarity = ?,
                    identity_status = 'passed', audit_status = 'identity_repaired',
                    identity_repair_status = 'repaired', identity_repair_reason = ?,
                    identity_repair_updated_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    str(pdf_path), detected, str(identity.get("pdf_title") or ""),
                    identity.get("title_similarity"), reason[:4000], now, now, item_id,
                ),
            )
            if item["paper_item_id"]:
                conn.execute(
                    """
                    UPDATE paper_items
                    SET status = 'success', previous_status = NULL, pdf_path = ?,
                        identity_status = 'passed', identity_reason = ?,
                        pdf_detected_doi = ?, pdf_detected_title = ?, title_similarity = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        str(pdf_path), reason[:4000], detected, str(identity.get("pdf_title") or ""),
                        identity.get("title_similarity"), now, item["paper_item_id"],
                    ),
                )
                row = conn.execute("SELECT job_id FROM paper_items WHERE id = ?", (item["paper_item_id"],)).fetchone()
                self._refresh_counts(conn, str(row["job_id"]))
                return str(row["job_id"])
            return ""
        return str(self._run_write(operation) or "")

    def audit_item_summary(self, audit_id: str, knowledge_base: str = "") -> Dict[str, int]:
        def operation(conn):
            sql = "SELECT identity_status, relevance_status, audit_status, audit_method, metadata_completeness, fulltext_quality FROM audit_items WHERE audit_job_id = ?"
            params = [audit_id]
            if knowledge_base:
                sql += " AND knowledge_base = ?"
                params.append(knowledge_base)
            rows = [dict(row) for row in conn.execute(sql, params).fetchall()]
            return {
                "total": len(rows),
                "completed": len(rows),
                "relevant": sum(row["relevance_status"] == "accepted" for row in rows),
                "irrelevant": sum(row["relevance_status"] == "rejected" for row in rows),
                "manual_review": sum(row["audit_status"] in {"manual_review", "deferred", "expert_review"} for row in rows),
                "identity_unverified": sum(row["audit_status"] == "identity_unverified" for row in rows),
                "suggested_quarantine": sum(row["audit_status"] == "suggested_quarantine" for row in rows),
                "ocr_required": sum(row["audit_status"] == "ocr_required" for row in rows),
                "identity_mismatch": sum(row["identity_status"] == "mismatch" for row in rows),
                "broken": sum(row["identity_status"] == "broken" for row in rows),
                "metadata_fast": sum(row["audit_method"] == "metadata_excel" for row in rows),
                "pdf_fallback": sum(row["audit_method"] in {"pdf_fallback", "pdf_full", "pdf_fulltext"} for row in rows),
                "fulltext_scanned": sum(row["audit_method"] == "pdf_fulltext" for row in rows),
                "metadata_missing": sum(row["metadata_completeness"] in {"", "missing"} for row in rows),
            }
        return self._run_read(operation)

    def delete_audit_job(self, audit_id: str) -> Dict:
        def operation(conn):
            job = conn.execute("SELECT * FROM audit_jobs WHERE id = ?", (audit_id,)).fetchone()
            if not job:
                raise ValueError("审核任务不存在")
            if job["status"] in {"queued", "running", "paused"}:
                raise ValueError("运行中、排队中或已暂停的审核任务不能删除")
            quarantine_count = conn.execute(
                """
                SELECT COUNT(*) AS count
                FROM quarantine_records AS q
                JOIN audit_items AS a ON a.id = q.audit_item_id
                WHERE a.audit_job_id = ?
                """,
                (audit_id,),
            ).fetchone()["count"]
            if quarantine_count:
                raise ValueError("该审核任务存在隔离/恢复记录，为保证文件可恢复，不能删除")
            check_count = conn.execute(
                """
                SELECT COUNT(*) AS count
                FROM check_records AS c
                JOIN audit_items AS a ON a.id = c.audit_item_id
                WHERE a.audit_job_id = ?
                """,
                (audit_id,),
            ).fetchone()["count"]
            if check_count:
                raise ValueError("该审核任务存在人工复核区移动记录，为保证文件可追溯，不能删除")
            paper_job_ids = [
                str(row["job_id"])
                for row in conn.execute(
                    """
                    SELECT DISTINCT p.job_id
                    FROM audit_items AS a
                    JOIN paper_items AS p ON p.id = a.paper_item_id
                    WHERE a.audit_job_id = ?
                    ORDER BY p.job_id
                    """,
                    (audit_id,),
                ).fetchall()
            ]
            item_rows = conn.execute("SELECT id FROM audit_items WHERE audit_job_id = ?", (audit_id,)).fetchall()
            item_ids = [str(row["id"]) for row in item_rows]
            if item_ids:
                placeholders = ",".join("?" for _ in item_ids)
                conn.execute(
                    f"DELETE FROM review_events WHERE scope = 'audit' AND target_id IN ({placeholders})",
                    item_ids,
                )
            conn.execute("DELETE FROM audit_items WHERE audit_job_id = ?", (audit_id,))
            conn.execute("DELETE FROM audit_jobs WHERE id = ?", (audit_id,))
            return {
                "audit_id": audit_id,
                "knowledge_base": str(job["knowledge_base"] or ""),
                "deleted_items": len(item_ids),
                "pdf_deleted": 0,
                "paper_job_ids": paper_job_ids,
            }
        return self._run_write(operation)

    def get_audit_item(self, item_id: int) -> Optional[Dict]:
        return self._run_read(
            lambda conn: (
                dict(row)
                if (row := conn.execute("SELECT * FROM audit_items WHERE id = ?", (item_id,)).fetchone())
                else None
            )
        )

    def audit_item_paths(self, audit_id: str) -> set[str]:
        return self._run_read(
            lambda conn: {
                str(row["pdf_path"]).lower()
                for row in conn.execute("SELECT pdf_path FROM audit_items WHERE audit_job_id = ?", (audit_id,)).fetchall()
            }
        )

    def audit_counts(self, audit_id: str) -> Dict[str, int]:
        def operation(conn):
            rows = [dict(row) for row in conn.execute(
                "SELECT identity_status, relevance_status, audit_status, audit_method, metadata_completeness, fulltext_quality FROM audit_items WHERE audit_job_id = ?",
                (audit_id,),
            ).fetchall()]
            return {
                "completed": len(rows),
                "relevant": sum(row["relevance_status"] == "accepted" for row in rows),
                "irrelevant": sum(row["relevance_status"] == "rejected" for row in rows),
                "manual_review": sum(row["audit_status"] == "manual_review" for row in rows),
                "identity_unverified": sum(row["audit_status"] == "identity_unverified" for row in rows),
                "suggested_quarantine": sum(row["audit_status"] == "suggested_quarantine" for row in rows),
                "ocr_required": sum(row["audit_status"] == "ocr_required" for row in rows),
                "identity_mismatch": sum(row["identity_status"] == "mismatch" for row in rows),
                "broken": sum(row["identity_status"] == "broken" for row in rows),
                "metadata_fast": sum(row["audit_method"] == "metadata_excel" for row in rows),
                "pdf_fallback": sum(row["audit_method"] in {"pdf_fallback", "pdf_full", "pdf_fulltext"} for row in rows),
                "fulltext_scanned": sum(row["audit_method"] == "pdf_fulltext" for row in rows),
                "metadata_missing": sum(row["metadata_completeness"] in {"", "missing"} for row in rows),
            }
        return self._run_read(operation)

    def paper_job_id_for_audit_item(self, audit_item_id: int) -> str:
        def operation(conn):
            row = conn.execute(
                """
                SELECT p.job_id
                FROM audit_items AS a
                JOIN paper_items AS p ON p.id = a.paper_item_id
                WHERE a.id = ?
                """,
                (audit_item_id,),
            ).fetchone()
            return str(row["job_id"]) if row else ""
        return self._run_read(operation)

    def paper_job_ids_for_audit(self, audit_id: str) -> List[str]:
        """Return download jobs whose final workbooks may be changed by an audit."""
        def operation(conn):
            rows = conn.execute(
                """
                SELECT DISTINCT p.job_id
                FROM audit_items AS a
                JOIN paper_items AS p ON p.id = a.paper_item_id
                WHERE a.audit_job_id = ?
                ORDER BY p.job_id
                """,
                (audit_id,),
            ).fetchall()
            return [str(row["job_id"]) for row in rows]

        return self._run_read(operation)

    def paper_job_id_for_quarantine_record(self, record_id: int) -> str:
        def operation(conn):
            row = conn.execute(
                """
                SELECT p.job_id
                FROM quarantine_records AS q
                JOIN audit_items AS a ON a.id = q.audit_item_id
                JOIN paper_items AS p ON p.id = a.paper_item_id
                WHERE q.id = ?
                """,
                (record_id,),
            ).fetchone()
            return str(row["job_id"]) if row else ""
        return self._run_read(operation)

    def latest_quarantine_record_for_audit_item(self, audit_item_id: int) -> Optional[Dict]:
        """Find the live evidence location for an audit item moved by older versions."""
        return self._run_read(
            lambda conn: (
                dict(row)
                if (row := conn.execute(
                    """
                    SELECT * FROM quarantine_records
                    WHERE audit_item_id = ? AND status = 'quarantined'
                    ORDER BY id DESC LIMIT 1
                    """,
                    (audit_item_id,),
                ).fetchone())
                else None
            )
        )

    def review_audit_item(self, item_id: int, decision: str, reviewer: str = "", note: str = "") -> bool:
        status_map = {
            "relevant": "confirmed_relevant",
            "irrelevant": "confirmed_irrelevant",
            "identity_mismatch": "confirmed_mismatch",
            "broken": "confirmed_broken",
            "deferred": "deferred",
            "expert_review": "expert_review",
        }
        new_status = status_map.get(decision)
        if not new_status:
            return False

        def operation(conn):
            row = conn.execute("SELECT audit_status FROM audit_items WHERE id = ?", (item_id,)).fetchone()
            if not row:
                return False
            now = time.time()
            conn.execute(
                """
                UPDATE audit_items SET audit_status = ?, review_decision = ?, review_note = ?,
                    reviewed_by = ?, reviewed_at = ?, updated_at = ? WHERE id = ?
                """,
                (new_status, decision, note[:2000], reviewer, now, now, item_id),
            )
            conn.execute(
                "INSERT INTO review_events (scope, target_id, old_status, new_status, reviewer, note, created_at) VALUES ('audit', ?, ?, ?, ?, ?, ?)",
                (str(item_id), row["audit_status"], new_status, reviewer, note[:2000], now),
            )
            return True
        return bool(self._run_write(operation))

    def create_quarantine_record(self, audit_item_id: int, original: Path, quarantine: Path, reason: str, reviewer: str) -> int:
        now = time.time()
        def operation(conn):
            cursor = conn.execute(
                """
                INSERT INTO quarantine_records
                    (audit_item_id, original_path, quarantine_path, reason, status, quarantined_by,
                     quarantined_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'quarantined', ?, ?, ?, ?)
                """,
                (audit_item_id, str(original), str(quarantine), reason, reviewer, now, now, now),
            )
            conn.execute(
                "UPDATE audit_items SET audit_status = 'quarantined', pdf_path = ?, updated_at = ? WHERE id = ?",
                (str(quarantine), now, audit_item_id),
            )
            audit_item = conn.execute("SELECT paper_item_id FROM audit_items WHERE id = ?", (audit_item_id,)).fetchone()
            if audit_item and audit_item["paper_item_id"]:
                conn.execute(
                    "UPDATE paper_items SET previous_status = status, status = 'quarantined', pdf_path = ?, updated_at = ? WHERE id = ?",
                    (str(quarantine), now, audit_item["paper_item_id"]),
                )
            return int(cursor.lastrowid)
        return self._run_write(operation)

    def create_check_record(self, audit_item_id: int, original: Path, check_path: Path, reviewer: str) -> int:
        """Record a manual-review move while keeping the downloaded item complete."""
        now = time.time()

        def operation(conn):
            cursor = conn.execute(
                """
                INSERT INTO check_records
                    (audit_item_id, original_path, check_path, status, moved_by,
                     moved_at, created_at, updated_at)
                VALUES (?, ?, ?, 'checking', ?, ?, ?, ?)
                """,
                (audit_item_id, str(original), str(check_path), reviewer, now, now, now),
            )
            audit_item = conn.execute(
                "SELECT paper_item_id, audit_status FROM audit_items WHERE id = ?",
                (audit_item_id,),
            ).fetchone()
            if not audit_item:
                raise ValueError("审核记录不存在")
            conn.execute(
                """
                UPDATE audit_items
                SET audit_status = 'checking', pdf_path = ?, reviewed_by = ?, reviewed_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (str(check_path), reviewer, now, now, audit_item_id),
            )
            if audit_item["paper_item_id"]:
                conn.execute(
                    "UPDATE paper_items SET pdf_path = ?, updated_at = ? WHERE id = ?",
                    (str(check_path), now, audit_item["paper_item_id"]),
                )
            conn.execute(
                """
                INSERT INTO review_events
                    (scope, target_id, old_status, new_status, reviewer, note, created_at)
                VALUES ('audit', ?, ?, 'checking', ?, '批量移入人工复核区', ?)
                """,
                (str(audit_item_id), audit_item["audit_status"], reviewer, now),
            )
            return int(cursor.lastrowid)

        return self._run_write(operation)

    def issue_restore_chain(self, current_path: Path) -> Dict:
        """Resolve an active check/quarantine path back to its formal origin."""
        def operation(conn):
            path = str(Path(current_path).resolve())
            records = []
            seen = set()
            for _ in range(12):
                path_key = path.lower()
                if path_key in seen:
                    break
                seen.add(path_key)
                quarantine = conn.execute(
                    """
                    SELECT id, original_path FROM quarantine_records
                    WHERE status = 'quarantined' AND LOWER(quarantine_path) = ?
                    ORDER BY updated_at DESC, id DESC LIMIT 1
                    """,
                    (path_key,),
                ).fetchone()
                if quarantine:
                    records.append(("quarantine", int(quarantine["id"])))
                    path = str(quarantine["original_path"])
                    continue
                check = conn.execute(
                    """
                    SELECT id, original_path FROM check_records
                    WHERE status = 'checking' AND LOWER(check_path) = ?
                    ORDER BY updated_at DESC, id DESC LIMIT 1
                    """,
                    (path_key,),
                ).fetchone()
                if check:
                    records.append(("check", int(check["id"])))
                    path = str(check["original_path"])
                    continue
                break
            return {"original_path": path, "records": records}
        return self._run_read(operation)

    def finish_reaudit_restore(self, audit_item_id: int, records, restored_path: Path, reviewer: str) -> None:
        """Record a safe automatic return from a historical issue folder."""
        now = time.time()

        def operation(conn):
            for record_type, record_id in records:
                if record_type == "quarantine":
                    conn.execute(
                        """
                        UPDATE quarantine_records
                        SET status = 'restored', restored_by = ?, restored_at = ?, updated_at = ?
                        WHERE id = ? AND status = 'quarantined'
                        """,
                        (reviewer, now, now, record_id),
                    )
                elif record_type == "check":
                    conn.execute(
                        "UPDATE check_records SET status = 'restored', updated_at = ? WHERE id = ? AND status = 'checking'",
                        (now, record_id),
                    )
            audit_item = conn.execute("SELECT paper_item_id FROM audit_items WHERE id = ?", (audit_item_id,)).fetchone()
            conn.execute(
                "UPDATE audit_items SET pdf_path = ?, reviewed_by = ?, reviewed_at = ?, updated_at = ? WHERE id = ?",
                (str(restored_path), reviewer, now, now, audit_item_id),
            )
            if audit_item and audit_item["paper_item_id"]:
                conn.execute(
                    """
                    UPDATE paper_items
                    SET status = 'success', previous_status = NULL, pdf_path = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (str(restored_path), now, audit_item["paper_item_id"]),
                )
            conn.execute(
                """
                INSERT INTO review_events (scope, target_id, old_status, new_status, reviewer, note, created_at)
                VALUES ('audit', ?, 'issue_folder', 'passed', ?, '全库重新审核通过，自动恢复至原下载目录', ?)
                """,
                (str(audit_item_id), reviewer, now),
            )

        self._run_write(operation)

    def list_check_records(self) -> List[Dict]:
        return self._run_read(
            lambda conn: [
                dict(row)
                for row in conn.execute("SELECT * FROM check_records ORDER BY created_at DESC").fetchall()
            ]
        )

    def get_check_record(self, record_id: int) -> Optional[Dict]:
        return self._run_read(
            lambda conn: (
                dict(row)
                if (row := conn.execute("SELECT * FROM check_records WHERE id = ?", (record_id,)).fetchone())
                else None
            )
        )

    def paper_job_id_for_check_record(self, record_id: int) -> str:
        def operation(conn):
            row = conn.execute(
                """
                SELECT p.job_id
                FROM check_records AS c
                JOIN audit_items AS a ON a.id = c.audit_item_id
                JOIN paper_items AS p ON p.id = a.paper_item_id
                WHERE c.id = ?
                """,
                (record_id,),
            ).fetchone()
            return str(row["job_id"]) if row else ""

        return self._run_read(operation)

    def list_quarantine_records(self) -> List[Dict]:
        return self._run_read(
            lambda conn: [dict(row) for row in conn.execute("SELECT * FROM quarantine_records ORDER BY created_at DESC").fetchall()]
        )

    def get_quarantine_record(self, record_id: int) -> Optional[Dict]:
        return self._run_read(
            lambda conn: (
                dict(row)
                if (row := conn.execute("SELECT * FROM quarantine_records WHERE id = ?", (record_id,)).fetchone())
                else None
            )
        )

    def mark_quarantine_restored(self, record_id: int, reviewer: str) -> None:
        now = time.time()
        def operation(conn):
            row = conn.execute("SELECT audit_item_id, original_path FROM quarantine_records WHERE id = ?", (record_id,)).fetchone()
            conn.execute(
                "UPDATE quarantine_records SET status = 'restored', restored_by = ?, restored_at = ?, updated_at = ? WHERE id = ?",
                (reviewer, now, now, record_id),
            )
            if row:
                conn.execute(
                    "UPDATE audit_items SET audit_status = 'restored', pdf_path = ?, updated_at = ? WHERE id = ?",
                    (row["original_path"], now, row["audit_item_id"]),
                )
                audit_item = conn.execute("SELECT paper_item_id FROM audit_items WHERE id = ?", (row["audit_item_id"],)).fetchone()
                if audit_item and audit_item["paper_item_id"]:
                    conn.execute(
                        "UPDATE paper_items SET status = COALESCE(NULLIF(previous_status, ''), 'success'), previous_status = NULL, pdf_path = ?, updated_at = ? WHERE id = ?",
                        (row["original_path"], now, audit_item["paper_item_id"]),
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
            review_count = conn.execute(
                "SELECT COUNT(*) AS count FROM paper_items WHERE job_id = ? AND status = 'review_required'",
                (job_id,),
            ).fetchone()["count"]
            status = "finished" if job["completed"] >= job["total"] else ("review_required" if review_count else "running")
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
                WHEN 'precheck' THEN 1
                WHEN 'scihub' THEN 2
                WHEN 'validation' THEN 3
                WHEN 'openalex' THEN 4
                WHEN 'library' THEN 5
                ELSE 99
            END, started_at
            """,
            (job_id,),
        ).fetchall()
        job_row = conn.execute("SELECT total FROM jobs WHERE id = ?", (job_id,)).fetchone()
        job_total = int(job_row["total"] or 0) if job_row else 0
        phases = [dict(row) for row in rows]
        for phase in phases:
            phase["job_total"] = job_total
            latest_rows = conn.execute(
                """
                SELECT ca.status
                FROM channel_attempts AS ca
                JOIN (
                    SELECT item_id, MAX(id) AS latest_id
                    FROM channel_attempts
                    WHERE job_id = ? AND channel = ?
                    GROUP BY item_id
                ) AS latest ON latest.latest_id = ca.id
                """,
                (job_id, phase["phase_key"]),
            ).fetchall()
            cumulative_counts = {}
            for attempt in latest_rows:
                status = str(attempt["status"] or "")
                cumulative_counts[status] = cumulative_counts.get(status, 0) + 1
            phase["cumulative_attempted"] = len(latest_rows)
            phase["cumulative_completed"] = sum(
                cumulative_counts.get(status, 0) for status in TERMINAL_STATUSES
            )
            phase["cumulative_success"] = cumulative_counts.get("success", 0)
            phase["cumulative_failed"] = cumulative_counts.get("failed", 0)
            phase["cumulative_broken"] = cumulative_counts.get("broken", 0)
        return phases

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


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def classify_error_category(status: str, error: str = "") -> str:
    if status == "success":
        return ""
    text = (error or "").lower()
    if "429" in text or "too many requests" in text or "rate limit" in text:
        return "rate_limit_429"
    if any(marker in text for marker in ("captcha", "recaptcha", "verify you are human", "access denied", "cloudflare", "访问控制", "人机验证")):
        return "access_control_403_captcha"
    if "403" in text or "401" in text or "forbidden" in text or "unauthorized" in text:
        return "access_control_403_captcha"
    if "404" in text or "not found" in text or "没有找到 doi" in text:
        return "not_found_404"
    if any(
        marker in text
        for marker in (
            "no pdf",
            "did not find pdf",
            "pdf link not found",
            "未找到 pdf",
            "没有可用 pdf",
            "没有提供 pdf",
            "没有返回 pdf",
            "未返回 pdf",
        )
    ):
        return "no_pdf_link"
    if any(marker in text for marker in ("不是 pdf", "not a pdf", "text/html", "返回 html", "文件头不是")):
        return "not_pdf_html"
    if status == "timeout" or any(marker in text for marker in ("timeout", "timed out", "超时")):
        return "timeout"
    if any(
        marker in text
        for marker in (
            "connection reset",
            "connection aborted",
            "connectionerror",
            "ssl",
            "tls",
            "dns",
            "name resolution",
            "temporary failure",
            "proxyerror",
            "网络",
        )
    ):
        return "network_dns_tls_proxy"
    if status == "broken" or any(marker in text for marker in ("pdf 无法", "pdf 只有", "pdf 文件过小", "损坏", "broken")):
        return "pdf_validation_broken"
    return "unknown"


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
                try:
                    self.conn.__exit__(exc_type, exc, traceback)
                finally:
                    self.conn.close()
        finally:
            self.lock.release()
