import sqlite3
from pathlib import Path

from .downloader import validate_pdf
from .storage import PaperStore


def validate_existing_successes(store: PaperStore) -> dict:
    checked = 0
    broken = 0
    missing = 0
    with store._locked_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, job_id, pdf_path
            FROM paper_items
            WHERE status = 'success' AND pdf_path IS NOT NULL
            """
        ).fetchall()
        for row in rows:
            checked += 1
            pdf_path = Path(row["pdf_path"])
            if not pdf_path.exists():
                missing += 1
                _mark_broken(conn, row["id"], "PDF 文件不存在")
            else:
                valid, error = validate_pdf(pdf_path)
                if not valid:
                    broken += 1
                    _mark_broken(conn, row["id"], error)
            conn.execute(
                "UPDATE jobs SET updated_at = strftime('%s','now') WHERE id = ?",
                (row["job_id"],),
            )
        for job_id in {row["job_id"] for row in rows}:
            store._refresh_counts(conn, job_id)
    return {"checked": checked, "broken": broken, "missing": missing}


def _mark_broken(conn: sqlite3.Connection, item_id: int, error: str) -> None:
    conn.execute(
        """
        UPDATE paper_items
        SET status = 'broken', error = ?, updated_at = strftime('%s','now')
        WHERE id = ?
        """,
        (error, item_id),
    )

