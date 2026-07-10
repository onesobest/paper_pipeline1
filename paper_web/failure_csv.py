import csv
import re
from pathlib import Path
from typing import Dict, Optional


def write_failure_csv(report_data: Dict, output_dir: Path) -> Optional[Path]:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    items = report_data.get("items") or []
    target = failure_csv_path(report_data, output_dir)

    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["doi_link", "doi", "status", "error_category", "error"],
        )
        writer.writeheader()
        for item in items:
            doi = str(item.get("doi") or "").strip()
            writer.writerow(
                {
                    "doi_link": _doi_url(doi),
                    "doi": doi,
                    "status": item.get("status") or "",
                    "error_category": item.get("error_category") or "",
                    "error": _clean_cell(item.get("error") or ""),
                }
            )
    return target


def failure_csv_path(report_data: Dict, output_dir: Path) -> Path:
    filename = str(report_data.get("filename") or "uploaded_dois.csv")
    stem = _safe_filename_stem(Path(filename).stem or "uploaded_dois")
    return Path(output_dir) / f"\u5931\u8d25-{stem}.csv"


def _doi_url(doi: str) -> str:
    doi = doi.strip()
    lower = doi.lower()
    if lower.startswith("http://doi.org/") or lower.startswith("https://doi.org/"):
        return doi
    clean = doi.removeprefix("doi:").removeprefix("DOI:").strip()
    return f"https://doi.org/{clean}" if clean else ""


def _safe_filename_stem(value: str) -> str:
    value = re.sub(r"[<>:\"/\\|?*\x00-\x1f]+", "_", value)
    value = re.sub(r"\s+", "_", value, flags=re.UNICODE)
    return value.strip("._ ")[:180] or "uploaded_dois"


def _clean_cell(value: str) -> str:
    return " ".join(str(value).replace("\r", "\n").split())
