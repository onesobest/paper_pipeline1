from pathlib import Path


DEFAULT_KNOWLEDGE_BASE = "vaccine_vector"
DEFAULT_SOURCE = "unknown"
DEFAULT_LANGUAGE = "en"

KNOWLEDGE_BASE_DIRS = {
    "vaccine_vector": "vaccine_vector",
    "antigen_antibody_detection": "antigen_antibody_detection",
}
SOURCE_DIRS = {
    "cnki": "CNKI",
    "wos": "WOS",
    "unknown": "unknown_source",
}
LANGUAGE_DIRS = {
    "zh": "Chinese",
    "en": "English",
}


def categorized_pdf_dir(pdf_root: Path, knowledge_base: str, language: str, job_id: str) -> Path:
    knowledge_base_dir = KNOWLEDGE_BASE_DIRS.get(knowledge_base, KNOWLEDGE_BASE_DIRS[DEFAULT_KNOWLEDGE_BASE])
    language_dir = LANGUAGE_DIRS.get(language, LANGUAGE_DIRS[DEFAULT_LANGUAGE])
    return Path(pdf_root) / knowledge_base_dir / language_dir / job_id


def pdf_subdir_for_job(job: dict) -> str:
    """Return the user-visible CSV folder while preserving legacy job folders.

    New jobs persist ``pdf_subdir`` as the CSV filename without its extension.
    Older jobs do not have this value, so their historical job-id folder remains
    addressable and is never silently renamed.
    """
    return str(job.get("pdf_subdir") or job.get("id") or "uploaded_dois")


def categorized_metadata_dir(metadata_root: Path, knowledge_base: str, language: str) -> Path:
    knowledge_base_dir = KNOWLEDGE_BASE_DIRS.get(knowledge_base, KNOWLEDGE_BASE_DIRS[DEFAULT_KNOWLEDGE_BASE])
    language_dir = LANGUAGE_DIRS.get(language, LANGUAGE_DIRS[DEFAULT_LANGUAGE])
    return Path(metadata_root) / knowledge_base_dir / language_dir


def ensure_pdf_library_dirs(pdf_root: Path) -> None:
    for knowledge_base_dir in KNOWLEDGE_BASE_DIRS.values():
        for language_dir in LANGUAGE_DIRS.values():
            (Path(pdf_root) / knowledge_base_dir / language_dir).mkdir(parents=True, exist_ok=True)


def ensure_metadata_library_dirs(metadata_root: Path) -> None:
    for knowledge_base_dir in KNOWLEDGE_BASE_DIRS.values():
        for language_dir in LANGUAGE_DIRS.values():
            (Path(metadata_root) / knowledge_base_dir / language_dir).mkdir(parents=True, exist_ok=True)
