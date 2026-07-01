import argparse
import csv
import sqlite3
import time
from collections import Counter, defaultdict
from pathlib import Path

from paper_web.downloader import download_one_library


DEFAULT_JOB_ID = "0067b9a9176e"
DEFAULT_DB = Path("data/paper_pipeline.sqlite3")
DEFAULT_OUTPUT_DIR = Path("data/library_trial")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a non-mutating trial of channel 3 library downloads.")
    parser.add_argument("--job-id", default=DEFAULT_JOB_ID)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--limit", type=int, default=60)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--csv", type=Path, default=Path("data/library_trial_results.csv"))
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    args.csv.parent.mkdir(parents=True, exist_ok=True)

    items = load_failed_items(args.db, args.job_id)
    sample = stratified_sample(items, args.limit)
    print(f"library trial: sampled {len(sample)} from {len(items)} failed/broken items", flush=True)

    rows = []
    started = time.time()
    for index, item in enumerate(sample, 1):
        item_started = time.time()
        result = download_one_library(item["doi"], args.output_dir, None)
        elapsed = time.time() - item_started
        row = {
            "index": index,
            "item_id": item["id"],
            "doi": item["doi"],
            "prefix": doi_prefix(item["doi"]),
            "previous_status": item["status"],
            "library_status": result.status,
            "pdf_path": str(result.pdf_path or ""),
            "error": result.error,
            "elapsed_seconds": f"{elapsed:.2f}",
        }
        rows.append(row)
        print(
            f"{index}/{len(sample)} {item['doi']} {result.status} {elapsed:.1f}s "
            f"{(result.error or '')[:180].replace(chr(10), ' | ')}",
            flush=True,
        )
        write_rows(args.csv, rows)

    print_summary(rows, time.time() - started)
    return 0


def load_failed_items(db_path: Path, job_id: str) -> list[dict]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT id, doi, status, error
            FROM paper_items
            WHERE job_id = ? AND status IN ('failed', 'broken')
            ORDER BY id ASC
            """,
            (job_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def stratified_sample(items: list[dict], limit: int) -> list[dict]:
    groups = defaultdict(list)
    for item in items:
        groups[doi_prefix(item["doi"])].append(item)

    ordered_prefixes = [prefix for prefix, _ in Counter(doi_prefix(item["doi"]) for item in items).most_common()]
    selected = []
    round_index = 0
    while len(selected) < limit:
        added = False
        for prefix in ordered_prefixes:
            group = groups[prefix]
            if round_index < len(group):
                selected.append(group[round_index])
                added = True
                if len(selected) >= limit:
                    break
        if not added:
            break
        round_index += 1
    return selected


def doi_prefix(doi: str) -> str:
    return doi.split("/", 1)[0].lower()


def write_rows(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def print_summary(rows: list[dict], elapsed: float) -> None:
    by_status = Counter(row["library_status"] for row in rows)
    by_prefix_status = defaultdict(Counter)
    for row in rows:
        by_prefix_status[row["prefix"]][row["library_status"]] += 1

    print("\nsummary", flush=True)
    print(f"elapsed_seconds {elapsed:.1f}", flush=True)
    for status, count in by_status.most_common():
        rate = (count / len(rows) * 100) if rows else 0
        print(f"{status} {count} {rate:.1f}%", flush=True)

    print("\nprefix summary", flush=True)
    for prefix, counts in sorted(by_prefix_status.items(), key=lambda item: -sum(item[1].values())):
        total = sum(counts.values())
        parts = ", ".join(f"{status}:{count}" for status, count in counts.most_common())
        print(f"{prefix} total:{total}, {parts}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
