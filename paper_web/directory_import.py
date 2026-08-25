"""Helpers for recursively importing DOI CSV directories."""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from .doi_parser import read_rows_from_upload
from .library_profile import DEFAULT_LANGUAGE, DEFAULT_SOURCE


KNOWLEDGE_BASE_VALUES = {
    "vaccine_vector": "vaccine_vector",
    "疫苗载体": "vaccine_vector",
    "antigen_antibody_detection": "antigen_antibody_detection",
    "抗原抗体检测": "antigen_antibody_detection",
}
LANGUAGE_VALUES = {
    "zh": "zh",
    "cn": "zh",
    "chinese": "zh",
    "中文": "zh",
    "en": "en",
    "english": "en",
    "英文": "en",
}


def user_path(value: object, base_dir: Path) -> Path:
    """Resolve a path pasted into the UI, including paths wrapped in quotes."""
    text = str(value or "").strip().strip('"').strip("'").strip()
    if not text:
        raise ValueError("路径不能为空")
    path = Path(text).expanduser()
    if not path.is_absolute():
        path = Path(base_dir) / path
    return path.resolve()


def discover_csv_files(root: Path) -> list[Path]:
    """Return CSV files below root in a deterministic order."""
    return sorted(
        (path for path in Path(root).rglob("*") if path.is_file() and path.suffix.lower() == ".csv"),
        key=lambda path: str(path).lower(),
    )


def infer_csv_profile(path: Path, scan_root: Path, content: bytes) -> dict:
    """Infer knowledge base/source/language from CSV columns and nested path."""
    rows = read_rows_from_upload(path.name, content)
    relative_text = str(path.relative_to(scan_root)) if path.is_relative_to(scan_root) else str(path)
    searchable = relative_text.lower()

    knowledge_values = _column_values(rows, {"knowledge_base", "知识库", "知识库分类", "分类"})
    knowledge_base = _single_normalized_value(knowledge_values, KNOWLEDGE_BASE_VALUES)
    if not knowledge_base:
        knowledge_base = _knowledge_base_from_text(searchable, relative_text)

    language_values = _column_values(rows, {"language", "语言", "语种"})
    language = _single_normalized_value(language_values, LANGUAGE_VALUES)
    if not language:
        language = _language_from_text(searchable, relative_text)

    source_values = _column_values(rows, {"source", "来源", "数据源", "source_file", "source file"})
    source_text = " ".join(source_values).lower() + " " + searchable
    source = "cnki" if any(token in source_text for token in ("cnki", "知网")) else "wos" if any(
        token in source_text for token in ("wos", "savedrecs", "web of science")
    ) else DEFAULT_SOURCE

    return {
        "knowledge_base": knowledge_base,
        "language": language or DEFAULT_LANGUAGE,
        "source": source,
    }


def _column_values(rows: list[list[str]], aliases: set[str]) -> list[str]:
    for row_index, row in enumerate(rows[:20]):
        normalized = [str(cell).strip().lower() for cell in row]
        column_index = next((index for index, value in enumerate(normalized) if value in aliases), None)
        if column_index is None:
            continue
        values = []
        seen = set()
        for data_row in rows[row_index + 1 :]:
            if column_index >= len(data_row):
                continue
            value = str(data_row[column_index]).strip()
            key = value.lower()
            if value and key not in seen:
                seen.add(key)
                values.append(value)
        return values
    return []


def _single_normalized_value(values: Iterable[str], mapping: dict[str, str]) -> str:
    normalized = {mapping.get(str(value).strip().lower(), "") for value in values}
    normalized.discard("")
    return next(iter(normalized)) if len(normalized) == 1 else ""


def _knowledge_base_from_text(lower: str, original: str) -> str:
    if "antigen_antibody_detection" in lower or "抗原抗体检测" in original:
        return "antigen_antibody_detection"
    if "vaccine_vector" in lower or "疫苗载体" in original:
        return "vaccine_vector"
    return ""


def _language_from_text(lower: str, original: str) -> str:
    if "中文" in original or "chinese" in lower or "_zh" in lower:
        return "zh"
    if "英文" in original or "english" in lower or "_en" in lower:
        return "en"
    return ""
