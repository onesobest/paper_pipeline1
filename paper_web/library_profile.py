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


def ensure_pdf_library_dirs(pdf_root: Path) -> None:
    for knowledge_base_dir in KNOWLEDGE_BASE_DIRS.values():
        for language_dir in LANGUAGE_DIRS.values():
            (Path(pdf_root) / knowledge_base_dir / language_dir).mkdir(parents=True, exist_ok=True)
