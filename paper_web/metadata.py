"""Resumable metadata extraction and XLSX export for successfully downloaded PDFs."""

from __future__ import annotations

import html
import json
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from .doi_parser import normalize_doi, read_rows_from_upload
from .library_profile import categorized_metadata_dir, categorized_pdf_dir, pdf_subdir_for_job

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover - production requirements install pypdf
    PdfReader = None


METADATA_TIMEOUT = int(os.environ.get("PAPER_PIPELINE_METADATA_TIMEOUT", "20"))
METADATA_RETRIES = int(os.environ.get("PAPER_PIPELINE_METADATA_RETRIES", "3"))
METADATA_CACHE_DAYS = int(os.environ.get("PAPER_PIPELINE_METADATA_CACHE_DAYS", "365"))
PDF_TEXT_PAGES = int(os.environ.get("PAPER_PIPELINE_METADATA_PDF_PAGES", "3"))
PDF_TEXT_LIMIT = int(os.environ.get("PAPER_PIPELINE_METADATA_TEXT_LIMIT", "60000"))
METADATA_PROGRESS_EVERY = int(os.environ.get("PAPER_PIPELINE_METADATA_PROGRESS_EVERY", "50"))
METADATA_WORKERS = int(os.environ.get("PAPER_PIPELINE_METADATA_WORKERS", "4"))
METADATA_BATCH_SIZE = int(os.environ.get("PAPER_PIPELINE_METADATA_BATCH_SIZE", "500"))
CONTACT_EMAIL = os.environ.get("PAPER_PIPELINE_CONTACT_EMAIL", "paper-pipeline@example.local")
AUTO_METADATA = os.environ.get("PAPER_PIPELINE_AUTO_METADATA", "1").lower() not in {"0", "false", "no", "off"}
BACKFILL_METADATA_ON_START = os.environ.get("PAPER_PIPELINE_BACKFILL_METADATA_ON_START", "1").lower() not in {
    "0",
    "false",
    "no",
    "off",
}

COLUMNS = [
    "论文标题",
    "作者",
    "年份",
    "期刊/会议",
    "DOI",
    "文献来源",
    "下载链接",
    "摘要/简短综述",
    "关键词",
    "APA 引用",
    "GB/T 7714 引用",
]

SOURCE_FIELD_ALIASES = {
    "title": ("论文标题", "标题", "篇名", "题名", "title", "title_or_reference"),
    "authors": ("作者", "authors", "author", "creator"),
    "year": ("年份", "年", "year", "publication_year", "published_year"),
    "container": ("期刊/会议", "期刊", "会议", "journal", "journal_or_source", "source", "publication"),
    "abstract": ("摘要", "abstract", "summary", "摘要/简短综述"),
    "keywords": ("关键词", "keywords", "keyword", "key_words"),
    "url": (
        "下载链接",
        "download_url",
        "pdf_url",
        "landing_final_url",
        "landing_url",
        "doi_url",
        "url",
    ),
    "volume": ("卷", "volume"),
    "issue": ("期", "issue"),
    "pages": ("页码", "pages", "page"),
    "publisher": ("出版商", "publisher"),
}

AUDIT_WORKBOOK_COLUMNS = {
    "title": ("论文标题", "标题", "篇名", "题名", "title"),
    "doi": ("doi",),
    "abstract": ("摘要/简短综述", "摘要", "abstract", "summary"),
    "keywords": ("关键词", "keywords", "keyword", "key_words"),
}


def load_metadata_audit_index(metadata_root: Path) -> tuple[Dict[tuple[str, str], Dict], Dict[str, int]]:
    """Load the generated metadata workbooks into a DOI keyed, read-only audit index."""
    metadata_root = Path(metadata_root)
    index: Dict[tuple[str, str], Dict] = {}
    stats = {
        "workbooks": 0,
        "rows": 0,
        "with_title": 0,
        "with_abstract": 0,
        "with_keywords": 0,
        "invalid_workbooks": 0,
    }
    if not metadata_root.is_dir():
        return index, stats

    for workbook in metadata_root.rglob("*.xlsx"):
        try:
            rows = read_rows_from_upload(workbook.name, workbook.read_bytes())
            header_index, columns = _audit_workbook_header(rows)
            if header_index is None or columns.get("doi") is None:
                stats["invalid_workbooks"] += 1
                continue
        except Exception:
            stats["invalid_workbooks"] += 1
            continue

        stats["workbooks"] += 1
        try:
            relative_parts = workbook.relative_to(metadata_root).parts
        except ValueError:
            relative_parts = ()
        knowledge_base = relative_parts[0] if relative_parts else ""
        if knowledge_base not in {"vaccine_vector", "antigen_antibody_detection"}:
            knowledge_base = ""

        for row in rows[header_index + 1 :]:
            doi = normalize_doi(_audit_cell(row, columns.get("doi")))
            if not doi:
                continue
            record = {
                "doi": doi,
                "title": _audit_cell(row, columns.get("title")),
                "abstract": _audit_cell(row, columns.get("abstract")),
                "keywords": _audit_cell(row, columns.get("keywords")),
                "source_workbook": str(workbook.resolve()),
            }
            record["completeness"] = metadata_audit_completeness(record)
            stats["rows"] += 1
            stats["with_title"] += bool(record["title"])
            stats["with_abstract"] += bool(record["abstract"])
            stats["with_keywords"] += bool(record["keywords"])
            key = (knowledge_base, doi.lower())
            previous = index.get(key)
            if not previous or _metadata_evidence_score(record) > _metadata_evidence_score(previous):
                index[key] = record
    return index, stats


def metadata_audit_completeness(record: Dict) -> str:
    present = sum(bool(str(record.get(field) or "").strip()) for field in ("title", "abstract", "keywords"))
    if present == 3:
        return "complete"
    if present == 2:
        return "partial"
    if str(record.get("title") or "").strip():
        return "title_only"
    return "missing_title"


def _metadata_evidence_score(record: Dict) -> int:
    return sum(bool(str(record.get(field) or "").strip()) for field in ("title", "abstract", "keywords"))


def _audit_workbook_header(rows: List[List[str]]) -> tuple[Optional[int], Dict[str, Optional[int]]]:
    for row_index, row in enumerate(rows[:20]):
        normalized = [str(value or "").strip().lower() for value in row]
        columns: Dict[str, Optional[int]] = {}
        for field, aliases in AUDIT_WORKBOOK_COLUMNS.items():
            columns[field] = next(
                (normalized.index(alias.lower()) for alias in aliases if alias.lower() in normalized),
                None,
            )
        if columns.get("doi") is not None:
            return row_index, columns
    return None, {}


def _audit_cell(row: List[str], index: Optional[int]) -> str:
    return str(row[index] or "").strip() if index is not None and index < len(row) else ""


class MetadataWriter:
    """Persist audit metadata while exporting only approved final-library rows."""

    def __init__(
        self,
        store,
        metadata_root: Path,
        pdf_root: Optional[Path] = None,
        audit_metadata_root: Optional[Path] = None,
    ):
        self.store = store
        self.metadata_root = Path(metadata_root)
        self.audit_metadata_root = (
            Path(audit_metadata_root)
            if audit_metadata_root
            else self.metadata_root.parent / "audit_metadata"
        )
        self.pdf_root = Path(pdf_root) if pdf_root else None
        self._queue: queue.Queue[Tuple[str, bool]] = queue.Queue()
        self._queued: set[str] = set()
        self._rerun: set[str] = set()
        self._rerun_force: set[str] = set()
        self._lock = threading.Lock()
        self._worker: Optional[threading.Thread] = None

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker and self._worker.is_alive():
                return
            self._worker = threading.Thread(target=self._run_loop, name="paper-metadata-worker", daemon=True)
            self._worker.start()

    def enqueue(self, job_id: str, force: bool = False) -> bool:
        with self._lock:
            if job_id in self._queued:
                self._rerun.add(job_id)
                if force:
                    self._rerun_force.add(job_id)
                return True
            self._queued.add(job_id)
        job = self.store.get_job(job_id)
        if not job:
            with self._lock:
                self._queued.discard(job_id)
            return False
        self.store.queue_metadata_task(job_id, _output_path(self.metadata_root, job))
        self._ensure_worker()
        self._queue.put((job_id, force))
        return True

    def recover(self) -> None:
        self.store.interrupt_running_metadata_tasks()
        for job_id in self.store.recoverable_metadata_jobs():
            self.enqueue(job_id)

    def enqueue_historical_backfill(self) -> int:
        """Queue every completed CSV whose workbook is missing or older than its PDFs."""
        queued = 0
        for job in reversed(self.store.list_jobs()):
            if int(job.get("success") or 0) <= 0 or job.get("status") not in {"finished", "error"}:
                continue
            if self.needs_generation(job) and self.enqueue(job["id"]):
                queued += 1
        print(f"历史论文元数据自动补录：已排队 {queued} 个 DOI CSV 任务", flush=True)
        return queued

    def needs_generation(self, job: Dict) -> bool:
        """Detect stale audit metadata or a stale final-library workbook."""
        output_path = _output_path(self.metadata_root, job)
        audit_output_path = _audit_output_path(self.audit_metadata_root, job)
        task = self.store.metadata_task(job["id"])
        output_exists = output_path.is_file()
        output_mtime_ns = output_path.stat().st_mtime_ns if output_exists else 0
        audit_output_exists = audit_output_path.is_file()
        audit_output_mtime_ns = audit_output_path.stat().st_mtime_ns if audit_output_exists else 0
        actual_count = 0
        newest_pdf_mtime_ns = 0
        for item in self.store.success_items_with_pdfs(job["id"]):
            pdf_path = self._resolve_pdf_path(job, item)
            if not pdf_path.is_file():
                continue
            actual_count += 1
            newest_pdf_mtime_ns = max(newest_pdf_mtime_ns, pdf_path.stat().st_mtime_ns)
        if actual_count == 0:
            return output_exists or audit_output_exists
        if not audit_output_exists or newest_pdf_mtime_ns > audit_output_mtime_ns:
            return True
        if not task or task.get("status") != "finished":
            return True
        if actual_count != int(task.get("success") or 0):
            return True
        if self.store.latest_audit_update_for_job(job["id"]) > float(task.get("updated_at") or 0):
            return True
        eligible_ids = self.store.final_metadata_item_ids(job["id"])
        if eligible_ids and not output_exists:
            return True
        if not eligible_ids and output_exists:
            return True
        return bool(output_exists and newest_pdf_mtime_ns > output_mtime_ns)

    def generate(self, job_id: str, force: bool = False) -> Dict:
        """Generate one CSV-corresponding workbook synchronously."""
        job = self.store.get_job(job_id)
        if not job:
            raise ValueError(f"任务不存在：{job_id}")

        output_path = _output_path(self.metadata_root, job)
        audit_output_path = _audit_output_path(self.audit_metadata_root, job)
        source_records = _source_records(job)
        valid_items = []
        previous_items = {}
        invalid_count = 0
        for item in self.store.success_items_with_pdfs(job_id):
            pdf_path = self._resolve_pdf_path(job, item)
            previous = self.store.metadata_item(job_id, item["id"])
            previous_items[item["id"]] = previous
            stat = pdf_path.stat() if pdf_path.is_file() else None
            unchanged_success = bool(
                previous
                and previous.get("status") == "success"
                and stat
                and int(previous.get("pdf_size") or 0) == stat.st_size
                and int(previous.get("pdf_mtime_ns") or 0) == stat.st_mtime_ns
            )
            valid, _ = (True, "") if unchanged_success else _valid_pdf(pdf_path)
            if not valid:
                invalid_count += 1
                continue
            stat = stat or pdf_path.stat()
            valid_items.append((item, pdf_path, stat.st_size, stat.st_mtime_ns))

        self.store.prepare_metadata_task(job_id, len(valid_items), output_path, force=force)
        try:
            pending = []
            completed_count = 0
            for item, pdf_path, pdf_size, pdf_mtime_ns in valid_items:
                previous = previous_items.get(item["id"])
                if (
                    not force
                    and previous
                    and previous.get("status") == "success"
                    and int(previous.get("pdf_size") or 0) == pdf_size
                    and int(previous.get("pdf_mtime_ns") or 0) == pdf_mtime_ns
                    and previous.get("payload_json")
                ):
                    completed_count += 1
                    continue
                pending.append((item, pdf_path, pdf_size, pdf_mtime_ns))

            worker_count = max(1, min(METADATA_WORKERS, len(pending) or 1))
            batch_size = max(worker_count, METADATA_BATCH_SIZE)
            with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="metadata-paper") as executor:
                for batch_start in range(0, len(pending), batch_size):
                    batch = pending[batch_start : batch_start + batch_size]
                    futures = {
                        executor.submit(_build_item_row, item, job, source_records, pdf_path, self.store):
                        (item, pdf_size, pdf_mtime_ns)
                        for item, pdf_path, pdf_size, pdf_mtime_ns in batch
                    }
                    for future in as_completed(futures):
                        item, pdf_size, pdf_mtime_ns = futures[future]
                        try:
                            row = future.result()
                            self.store.save_metadata_item(
                                job_id,
                                item["id"],
                                item.get("doi") or "",
                                "success",
                                json.dumps(row, ensure_ascii=False),
                                pdf_size=pdf_size,
                                pdf_mtime_ns=pdf_mtime_ns,
                            )
                        except Exception as exc:
                            self.store.save_metadata_item(
                                job_id,
                                item["id"],
                                item.get("doi") or "",
                                "failed",
                                error=str(exc)[:1000],
                                pdf_size=pdf_size,
                                pdf_mtime_ns=pdf_mtime_ns,
                            )
                        completed_count += 1
                        if METADATA_PROGRESS_EVERY > 0 and (
                            completed_count % METADATA_PROGRESS_EVERY == 0 or completed_count == len(valid_items)
                        ):
                            print(f"论文元数据进度 {job_id}: {completed_count}/{len(valid_items)}", flush=True)

            stored_rows = self.store.metadata_rows(job_id, [item["id"] for item, *_ in valid_items])
            stored_payloads = []
            for record in stored_rows:
                try:
                    row = json.loads(record.get("payload_json") or "[]")
                except json.JSONDecodeError:
                    continue
                if isinstance(row, list) and len(row) == len(COLUMNS):
                    stored_payloads.append((int(record["item_id"]), row))

            audit_rows = [row for _, row in stored_payloads]
            eligible_ids = self.store.final_metadata_item_ids(job_id)
            final_rows = [row for item_id, row in stored_payloads if item_id in eligible_ids]

            if audit_rows:
                _write_xlsx(audit_output_path, audit_rows)
            else:
                audit_output_path.unlink(missing_ok=True)
            if final_rows:
                _write_xlsx(output_path, final_rows)
            else:
                output_path.unlink(missing_ok=True)
            message = (
                f"审核临时元数据 {len(audit_rows)} 篇；最终确认收录 {len(final_rows)} 篇；"
                f"暂不进入最终 Excel {max(0, len(audit_rows) - len(final_rows))} 篇"
            )
            if invalid_count:
                message += f"；跳过 {invalid_count} 个缺失或损坏文件"
            self.store.finish_metadata_task(job_id, output_path, message)
            return {
                "job_id": job_id,
                "status": "finished",
                "rows": len(final_rows),
                "audit_rows": len(audit_rows),
                "invalid": invalid_count,
                "output_path": str(output_path) if final_rows else "",
                "audit_output_path": str(audit_output_path) if audit_rows else "",
            }
        except Exception as exc:
            self.store.fail_metadata_task(job_id, str(exc))
            raise

    def _resolve_pdf_path(self, job: Dict, item: Dict) -> Path:
        recorded = Path(item.get("pdf_path") or "")
        if recorded.is_file():
            return recorded
        if self.pdf_root is None:
            return recorded
        directory = categorized_pdf_dir(
            Path(job.get("output_root") or self.pdf_root),
            job.get("knowledge_base") or "",
            job.get("language") or "",
            pdf_subdir_for_job(job),
        )
        safe_doi = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in str(item.get("doi") or ""))
        sequence = int(item.get("sequence") or 0)
        return directory / f"{safe_doi[:120]}_{sequence}.pdf"

    def _run_loop(self) -> None:
        while True:
            job_id, force = self._queue.get()
            try:
                self.generate(job_id, force=force)
            except Exception as exc:
                print(f"论文元数据生成失败 {job_id}: {exc}", flush=True)
            finally:
                with self._lock:
                    rerun = job_id in self._rerun
                    rerun_force = job_id in self._rerun_force
                    if rerun:
                        self._rerun.discard(job_id)
                        self._rerun_force.discard(job_id)
                        self._queue.put((job_id, rerun_force))
                    else:
                        self._queued.discard(job_id)
                self._queue.task_done()


def _output_path(metadata_root: Path, job: Dict) -> Path:
    output_dir = categorized_metadata_dir(
        metadata_root,
        job.get("knowledge_base") or "",
        job.get("language") or "",
    )
    source_name = Path(job.get("filename") or job["id"]).stem
    return output_dir / f"paper_metadata_{source_name}.xlsx"


def _audit_output_path(audit_metadata_root: Path, job: Dict) -> Path:
    output_dir = categorized_metadata_dir(
        audit_metadata_root,
        job.get("knowledge_base") or "",
        job.get("language") or "",
    )
    source_name = Path(job.get("filename") or job["id"]).stem
    return output_dir / f"audit_metadata_{source_name}.xlsx"


def metadata_output_path(metadata_root: Path, job: Dict) -> Path:
    """Return the canonical workbook path used by both the worker and web API."""
    return _output_path(metadata_root, job)


def audit_metadata_output_path(audit_metadata_root: Path, job: Dict) -> Path:
    """Return the workbook containing every valid downloaded PDF for auditing."""
    return _audit_output_path(audit_metadata_root, job)


def _source_records(job: Dict) -> Dict[str, Dict]:
    upload_path = Path(job.get("upload_path") or "")
    if not upload_path.is_file():
        return {}
    try:
        rows = read_rows_from_upload(job.get("filename") or upload_path.name, upload_path.read_bytes())
    except Exception:
        return {}
    header_index = _header_row_index(rows)
    if header_index is None:
        return {}
    headers = [_normalize_header(value) for value in rows[header_index]]
    records: Dict[str, Dict] = {}
    for row in rows[header_index + 1 :]:
        raw = {headers[index]: str(value or "").strip() for index, value in enumerate(row) if index < len(headers)}
        doi = normalize_doi(raw.get("doi", ""))
        if not doi:
            continue
        records.setdefault(doi.lower(), _normalize_source_row(raw))
    return records


def _header_row_index(rows: List[List[str]]) -> Optional[int]:
    for index, row in enumerate(rows[:20]):
        if "doi" in {_normalize_header(value) for value in row}:
            return index
    return None


def _normalize_header(value: object) -> str:
    return re.sub(r"[\s\-/]+", "_", str(value or "").strip().lower())


def _normalize_source_row(raw: Dict[str, str]) -> Dict:
    def value_for(field: str) -> str:
        for alias in SOURCE_FIELD_ALIASES[field]:
            value = raw.get(_normalize_header(alias), "").strip()
            if value:
                return value
        return ""

    return {
        "title": value_for("title"),
        "authors": value_for("authors"),
        "year": _year(value_for("year")),
        "container": value_for("container"),
        "abstract": _clean_text(value_for("abstract")),
        "keywords": value_for("keywords"),
        "url": value_for("url"),
        "volume": value_for("volume"),
        "issue": value_for("issue"),
        "pages": value_for("pages"),
        "publisher": value_for("publisher"),
    }


def _metadata_row(item: Dict, job: Dict, source_record: Dict, pdf_path: Path, store) -> List[str]:
    doi = normalize_doi(item.get("doi") or "")
    online_record = _online_record(store, doi)
    pdf_record = _pdf_record(pdf_path)

    title = _choose(source_record, online_record, pdf_record, field="title")
    authors = _choose(source_record, online_record, pdf_record, field="authors")
    year = _year(_choose(source_record, online_record, pdf_record, field="year"))
    container = _choose(source_record, online_record, pdf_record, field="container")
    abstract = _choose(source_record, online_record, pdf_record, field="abstract")
    keywords = _choose(source_record, online_record, pdf_record, field="keywords")
    volume = _choose(source_record, online_record, pdf_record, field="volume")
    issue = _choose(source_record, online_record, pdf_record, field="issue")
    pages = _choose(source_record, online_record, pdf_record, field="pages")
    publication_type = _choose(source_record, online_record, pdf_record, field="type")
    download_link = _choose(source_record, online_record, field="url") or (f"https://doi.org/{doi}" if doi else "")

    authors = _clean_authors(authors)
    keywords = _clean_keywords(keywords)
    abstract = _limit_cell(_clean_text(abstract), 12000)
    source = {"cnki": "CNKI", "wos": "WOS"}.get(str(job.get("source") or "").lower(), str(job.get("source") or "").upper())
    return [
        _clean_text(title),
        authors,
        year,
        _clean_text(container),
        doi,
        source,
        download_link,
        abstract,
        keywords,
        _apa_citation(authors, year, title, container, volume, issue, pages, doi),
        _gbt7714_citation(authors, year, title, container, volume, issue, pages, doi, publication_type),
    ]


def _build_item_row(item: Dict, job: Dict, source_records: Dict[str, Dict], pdf_path: Path, store) -> List[str]:
    doi_key = normalize_doi(item.get("doi") or "").lower()
    return _metadata_row(item, job, source_records.get(doi_key, {}), pdf_path, store)


def _choose(*records: Dict, field: str) -> str:
    for record in records:
        value = (record or {}).get(field)
        if isinstance(value, list):
            value = "; ".join(str(part) for part in value if part)
        value = str(value or "").strip()
        if value:
            return value
    return ""


def _online_record(store, doi: str) -> Dict:
    if not doi:
        return {}
    cached = store.metadata_cache_get(doi)
    if cached and _cache_is_fresh(cached):
        try:
            return json.loads(cached.get("payload_json") or "{}") if cached.get("status") == "success" else {}
        except json.JSONDecodeError:
            pass
    errors = []
    try:
        crossref = _crossref_record(doi)
        if crossref:
            payload = _normalize_crossref(crossref)
            store.metadata_cache_set(doi, "Crossref", "success", json.dumps(payload, ensure_ascii=False))
            return payload
    except Exception as exc:
        errors.append(f"Crossref: {exc}")
    try:
        openalex = _openalex_record(doi)
        if openalex:
            payload = _normalize_openalex(openalex)
            store.metadata_cache_set(doi, "OpenAlex", "success", json.dumps(payload, ensure_ascii=False))
            return payload
    except Exception as exc:
        errors.append(f"OpenAlex: {exc}")
    if errors:
        store.metadata_cache_set(doi, "Crossref/OpenAlex", "error", error="；".join(errors))
    else:
        store.metadata_cache_set(doi, "Crossref/OpenAlex", "not_found")
    return {}


def _cache_is_fresh(cached: Dict) -> bool:
    status = cached.get("status")
    max_days = METADATA_CACHE_DAYS if status in {"success", "not_found"} else 1
    return float(cached.get("fetched_at") or 0) >= time.time() - max_days * 86400


def _crossref_record(doi: str) -> Dict:
    url = f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='')}"
    response = _request_json(url, not_found_ok=True)
    return (response or {}).get("message") or {}


def _openalex_record(doi: str) -> Dict:
    identifier = urllib.parse.quote(f"https://doi.org/{doi}", safe="")
    return _request_json(f"https://api.openalex.org/works/{identifier}", not_found_ok=True) or {}


def _request_json(url: str, not_found_ok: bool = False) -> Dict:
    headers = {"User-Agent": f"PaperPipeline/metadata (mailto:{CONTACT_EMAIL})"}
    last_error: Optional[Exception] = None
    for attempt in range(max(1, METADATA_RETRIES)):
        try:
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=METADATA_TIMEOUT) as response:
                payload = json.loads(response.read().decode("utf-8"))
            return payload if isinstance(payload, dict) else {}
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and not_found_ok:
                return {}
            last_error = exc
            if exc.code == 429 or exc.code >= 500:
                if attempt + 1 < max(1, METADATA_RETRIES):
                    retry_after = exc.headers.get("Retry-After", "")
                    delay = min(float(retry_after), 30.0) if retry_after.isdigit() else min(2 ** attempt, 8)
                    time.sleep(delay)
                    continue
            break
        except (urllib.error.URLError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt + 1 < max(1, METADATA_RETRIES):
                time.sleep(min(2 ** attempt, 8))
    if last_error:
        raise last_error
    return {}


def _normalize_crossref(record: Dict) -> Dict:
    authors = []
    for author in record.get("author") or []:
        name = " ".join(part for part in (author.get("family"), author.get("given")) if part)
        if name:
            authors.append(name)
    date = record.get("issued") or record.get("published-print") or record.get("published-online") or {}
    date_parts = date.get("date-parts") or [[]]
    year = str(date_parts[0][0]) if date_parts and date_parts[0] else ""
    return {
        "title": _first(record.get("title")),
        "authors": "; ".join(authors),
        "year": year,
        "container": _first(record.get("container-title")),
        "abstract": _clean_text(record.get("abstract") or ""),
        "keywords": "; ".join(record.get("subject") or []),
        "url": str(record.get("URL") or ""),
        "volume": str(record.get("volume") or ""),
        "issue": str(record.get("issue") or ""),
        "pages": str(record.get("page") or ""),
        "publisher": str(record.get("publisher") or ""),
        "type": str(record.get("type") or ""),
    }


def _normalize_openalex(record: Dict) -> Dict:
    authors = []
    for authorship in record.get("authorships") or []:
        name = ((authorship or {}).get("author") or {}).get("display_name")
        if name:
            authors.append(name)
    location = record.get("primary_location") or {}
    source = location.get("source") or {}
    keywords = [entry.get("display_name") for entry in (record.get("keywords") or []) if entry.get("display_name")]
    return {
        "title": str(record.get("display_name") or record.get("title") or ""),
        "authors": "; ".join(authors),
        "year": str(record.get("publication_year") or ""),
        "container": str(source.get("display_name") or ""),
        "abstract": _openalex_abstract(record.get("abstract_inverted_index") or {}),
        "keywords": "; ".join(keywords),
        "url": str(location.get("landing_page_url") or record.get("doi") or ""),
        "volume": str(record.get("biblio", {}).get("volume") or ""),
        "issue": str(record.get("biblio", {}).get("issue") or ""),
        "pages": _openalex_pages(record.get("biblio") or {}),
        "publisher": "",
        "type": str(record.get("type") or ""),
    }


def _openalex_abstract(index: Dict) -> str:
    positions = []
    for word, indexes in index.items():
        for position in indexes or []:
            positions.append((int(position), word))
    return " ".join(word for _, word in sorted(positions))


def _openalex_pages(biblio: Dict) -> str:
    first = str(biblio.get("first_page") or "")
    last = str(biblio.get("last_page") or "")
    return f"{first}-{last}" if first and last and first != last else first or last


def _valid_pdf(path: Path) -> Tuple[bool, str]:
    try:
        if not path.is_file():
            return False, "PDF文件不存在"
        if path.stat().st_size < 1024:
            return False, "PDF文件过小"
        with path.open("rb") as handle:
            if handle.read(5) != b"%PDF-":
                return False, "文件头不是PDF"
        if PdfReader is not None:
            reader = PdfReader(str(path), strict=False)
            if len(reader.pages) <= 0:
                return False, "PDF没有页面"
        return True, ""
    except Exception as exc:
        return False, f"PDF无法打开：{exc}"


def _pdf_record(path: Path) -> Dict:
    if PdfReader is None:
        return {}
    try:
        reader = PdfReader(str(path), strict=False)
        metadata = reader.metadata or {}
        text_parts = []
        for page in reader.pages[: max(1, PDF_TEXT_PAGES)]:
            text_parts.append(page.extract_text() or "")
            if sum(len(part) for part in text_parts) >= PDF_TEXT_LIMIT:
                break
        text = "\n".join(text_parts)[:PDF_TEXT_LIMIT]
        abstract = _extract_abstract(text)
        keywords = _extract_keywords(text)
        title = _meaningful_pdf_value(metadata.get("/Title"))
        authors = _meaningful_pdf_value(metadata.get("/Author"))
        subject = _meaningful_pdf_value(metadata.get("/Subject"))
        if not abstract and subject:
            abstract = subject
        return {
            "title": title or _title_from_first_page(text),
            "authors": authors,
            "year": _year(metadata.get("/CreationDate") or text[:3000]),
            "container": "",
            "abstract": abstract,
            "keywords": keywords or _meaningful_pdf_value(metadata.get("/Keywords")),
            "url": "",
            "volume": "",
            "issue": "",
            "pages": "",
            "publisher": "",
            "type": "",
            # Internal audit helpers. Metadata exports ignore private keys.
            "_pdf_text": text,
            "_pdf_page_texts": text_parts,
        }
    except Exception:
        return {}


def _extract_abstract(text: str) -> str:
    patterns = (
        r"(?:^|\n)\s*摘要\s*[:：]?\s*(.{80,6000}?)(?=\n\s*(?:关键词|关键字|中图分类号|1[.、\s]|引言))",
        r"(?:^|\n)\s*abstract\s*[:—-]?\s*(.{80,6000}?)(?=\n\s*(?:key\s*words?|keywords?|introduction|1[.\s]))",
    )
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.DOTALL)
        if match:
            return _limit_cell(_clean_text(match.group(1)), 12000)
    return ""


def _extract_keywords(text: str) -> str:
    match = re.search(
        r"(?:关键词|关键字|key\s*words?|keywords?)\s*[:：]?\s*([^\n]{2,500})",
        text,
        flags=re.IGNORECASE,
    )
    return _clean_keywords(match.group(1)) if match else ""


def _title_from_first_page(text: str) -> str:
    lines = [_clean_text(line) for line in text.splitlines()[:40]]
    candidates = []
    for line in lines:
        if not 8 <= len(line) <= 300:
            continue
        lower = line.lower()
        if any(marker in lower for marker in ("doi:", "http", "abstract", "摘要", "copyright", "www.")):
            continue
        if re.fullmatch(r"[\d\W_]+", line):
            continue
        candidates.append(line)
    return max(candidates, key=len, default="")


def _meaningful_pdf_value(value: object) -> str:
    text = _clean_text(value or "")
    if text.lower() in {"untitled", "unknown", "none", "microsoft word"}:
        return ""
    return text


def _first(value: object) -> str:
    if isinstance(value, list):
        return str(value[0]) if value else ""
    return str(value or "")


def _year(value: object) -> str:
    match = re.search(r"(?:19|20)\d{2}", str(value or ""))
    return match.group(0) if match else ""


def _clean_text(value: object) -> str:
    text = re.sub(r"<[^>]+>", " ", str(value or ""))
    text = html.unescape(text).replace("\x00", " ")
    return re.sub(r"\s+", " ", text).strip()


def _clean_authors(value: object) -> str:
    text = _clean_text(value)
    parts = [part.strip() for part in re.split(r"\s*;\s*|\s+and\s+|\s*[，、]\s*", text) if part.strip()]
    return "; ".join(dict.fromkeys(parts))


def _clean_keywords(value: object) -> str:
    text = _clean_text(value)
    parts = [part.strip(" .") for part in re.split(r"\s*[;,；，、]\s*", text) if part.strip(" .")]
    return "; ".join(dict.fromkeys(parts))


def _volume_issue(volume: str, issue: str) -> str:
    if volume and issue:
        return f"{volume}({issue})"
    return volume or (f"({issue})" if issue else "")


def _apa_citation(
    authors: str,
    year: str,
    title: str,
    container: str,
    volume: str,
    issue: str,
    pages: str,
    doi: str,
) -> str:
    if not any((authors, title, container, doi)):
        return ""
    citation = " ".join(part for part in (authors, f"({year})." if year else "", f"{_clean_text(title)}.") if part).strip()
    publication = ", ".join(part for part in (_clean_text(container), _volume_issue(volume, issue), pages) if part)
    if publication:
        citation = f"{citation} {publication}.".strip()
    if doi:
        citation = f"{citation} https://doi.org/{doi}".strip()
    return citation


def _gbt7714_citation(
    authors: str,
    year: str,
    title: str,
    container: str,
    volume: str,
    issue: str,
    pages: str,
    doi: str,
    publication_type: str = "",
) -> str:
    if not any((authors, title, container, doi)):
        return ""
    marker = "C" if "proceedings" in publication_type.lower() or "conference" in publication_type.lower() else "J"
    citation = ". ".join(part for part in (authors, f"{_clean_text(title)}[{marker}]", _clean_text(container)) if part)
    publication = ", ".join(part for part in (year, _volume_issue(volume, issue)) if part)
    if pages:
        publication = f"{publication}: {pages}" if publication else pages
    if publication:
        citation = f"{citation}, {publication}" if citation else publication
    if doi:
        citation = f"{citation}. DOI:{doi}" if citation else f"DOI:{doi}"
    return citation.rstrip(". ") + "."


def _limit_cell(value: object, limit: int = 32767) -> str:
    text = str(value or "")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _xml(value: object) -> str:
    text = _limit_cell(value)
    text = re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]", "", text)
    return html.escape(text, quote=False)


def _write_xlsx(path: Path, rows: Iterable[List[str]]) -> None:
    """Atomically write the fixed 11-column workbook without loading another Excel dependency."""
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = list(rows)
    all_rows = [COLUMNS, *rows]
    sheet_rows = []
    for row_index, row in enumerate(all_rows, start=1):
        cells = []
        normalized_row = list(row[: len(COLUMNS)]) + [""] * max(0, len(COLUMNS) - len(row))
        for column_index, value in enumerate(normalized_row, start=1):
            reference = f"{_column_name(column_index)}{row_index}"
            style = "1" if row_index == 1 else "2"
            cells.append(
                f'<c r="{reference}" t="inlineStr" s="{style}"><is><t xml:space="preserve">{_xml(value)}</t></is></c>'
            )
        height = ' ht="30" customHeight="1"' if row_index == 1 else ' ht="72" customHeight="1"'
        sheet_rows.append(f'<row r="{row_index}"{height}>{"".join(cells)}</row>')

    widths = "".join(
        f'<col min="{index}" max="{index}" width="{width}" customWidth="1"/>'
        for index, width in enumerate([42, 28, 10, 28, 30, 14, 36, 70, 28, 60, 60], 1)
    )
    last_row = max(1, len(all_rows))
    worksheet = f'''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<dimension ref="A1:K{last_row}"/><sheetViews><sheetView showGridLines="0" workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>
<sheetFormatPr defaultRowHeight="18"/><cols>{widths}</cols><sheetData>{''.join(sheet_rows)}</sheetData><autoFilter ref="A1:K{last_row}"/>
</worksheet>'''
    styles = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="2"><font><sz val="11"/><name val="Microsoft YaHei"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Microsoft YaHei"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF1F4E78"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>
<cellXfs count="3"><xf xfId="0"/><xf fontId="1" fillId="2" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf><xf xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf></cellXfs>
</styleSheet>'''
    files = {
        "[Content_Types].xml": '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>''',
        "_rels/.rels": '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>''',
        "xl/workbook.xml": '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="论文元数据" sheetId="1" r:id="rId1"/></sheets></workbook>''',
        "xl/_rels/workbook.xml.rels": '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>''',
        "xl/styles.xml": styles,
        "xl/worksheets/sheet1.xml": worksheet,
    }
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.unlink(missing_ok=True)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            for name, content in files.items():
                archive.writestr(name, content.encode("utf-8"))
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _column_name(index: int) -> str:
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(65 + remainder) + name
    return name
