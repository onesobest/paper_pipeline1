"""Resumable, read-only historical library audit plus reviewed quarantine actions."""

from __future__ import annotations

import hashlib
import gzip
import json
import logging
import os
import re
import shutil
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Callable, Dict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed

from .downloader import validate_pdf
from .doi_parser import normalize_doi
from .metadata import _online_record, _pdf_record, load_metadata_audit_index
from .remote_ocr import RemotePaddleOCRClient
from .text_safety import sanitize_unicode
from .quality import (
    classify_fulltext_relevance,
    classify_relevance,
    confirmed_keep_terms,
    extract_pdf_fulltext,
    pdf_parser_available,
    validate_ocr_identity,
    validate_pdf_identity,
)


AUDIT_WORKERS = max(1, int(os.environ.get("PAPER_PIPELINE_AUDIT_WORKERS", "8")))
AUDIT_BATCH_SIZE = max(10, int(os.environ.get("PAPER_PIPELINE_AUDIT_BATCH_SIZE", "500")))
AUDIT_PROGRESS_EVERY = max(1, int(os.environ.get("PAPER_PIPELINE_AUDIT_PROGRESS_EVERY", "50")))
PDF_PARSE_WORKERS = max(1, int(os.environ.get("PAPER_PDF_PARSE_WORKERS", "8")))
FULLTEXT_CACHE_ENABLED = os.environ.get("PAPER_FULLTEXT_CACHE_ENABLED", "1").strip().lower() not in {
    "0", "false", "no", "off",
}
FULLTEXT_CACHE_VERSION = "pypdf-fulltext-v2"
_PDF_PROCESS_POOL: ProcessPoolExecutor | None = None
_PDF_PROCESS_POOL_LOCK = threading.Lock()


def _pdf_process_pool() -> ProcessPoolExecutor:
    global _PDF_PROCESS_POOL
    with _PDF_PROCESS_POOL_LOCK:
        if _PDF_PROCESS_POOL is None:
            _PDF_PROCESS_POOL = ProcessPoolExecutor(max_workers=PDF_PARSE_WORKERS)
        return _PDF_PROCESS_POOL


def _extract_pdf_fulltext_worker(path: str, prefix_pages: list[str]) -> Dict:
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    return extract_pdf_fulltext(Path(path), prefix_pages=prefix_pages)


def _fulltext_cache_path(cache_dir: Path, path: Path) -> Path:
    stat = path.stat()
    signature = f"{path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}|{FULLTEXT_CACHE_VERSION}"
    key = hashlib.sha256(signature.encode("utf-8", errors="surrogatepass")).hexdigest()
    return Path(cache_dir) / f"{key}.json.gz"


def _read_fulltext_cache(cache_path: Path) -> Dict | None:
    try:
        with gzip.open(cache_path, "rt", encoding="utf-8") as handle:
            payload = json.load(handle)
        if payload.get("cache_version") == FULLTEXT_CACHE_VERSION and payload.get("text"):
            return sanitize_unicode(payload)
    except (OSError, ValueError, TypeError):
        pass
    return None


def _write_fulltext_cache(cache_path: Path, payload: Dict) -> None:
    temporary = cache_path.with_suffix(f".{threading.get_ident()}.tmp")
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_payload = sanitize_unicode(
            {**payload, "cache_version": FULLTEXT_CACHE_VERSION, "cached": False}
        )
        with gzip.open(temporary, "wt", encoding="utf-8", compresslevel=5) as handle:
            json.dump(cache_payload, handle, ensure_ascii=False)
        os.replace(temporary, cache_path)
    except (OSError, UnicodeError, ValueError, TypeError):
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


class LibraryAuditRunner:
    def __init__(
        self,
        store,
        pdf_root: Path,
        quarantine_root: Path,
        metadata_root: Path | None = None,
        on_metadata_changed: Callable[[str], bool] | None = None,
    ):
        self.store = store
        self.pdf_root = Path(pdf_root)
        self.pdf_roots = {self.pdf_root.resolve()}
        # Problem directories are tracked separately so an issue-only audit can
        # never include the formal data/pdfs library by accident.
        self.issue_pdf_roots: set[Path] = set()
        self.quarantine_root = Path(quarantine_root)
        self.metadata_root = Path(metadata_root) if metadata_root else None
        self.on_metadata_changed = on_metadata_changed
        self.ocr_client = RemotePaddleOCRClient(self.pdf_root.parent / "ocr_cache")
        self.fulltext_cache_dir = self.pdf_root.parent / "fulltext_cache"
        self._threads: Dict[str, threading.Thread] = {}
        self._pending_audits = deque()
        self._pause: set[str] = set()
        self._lock = threading.RLock()
        self._audit_finished_callback: Callable[[str], None] | None = None

    def register_pdf_root(self, pdf_root: Path) -> None:
        with self._lock:
            self.pdf_roots.add(Path(pdf_root).resolve())

    def register_issue_pdf_root(self, pdf_root: Path) -> None:
        """Register one review/isolation directory for issue-only re-audits."""
        with self._lock:
            self.issue_pdf_roots.add(Path(pdf_root).resolve())

    def set_audit_finished_callback(self, callback: Callable[[str], None] | None) -> None:
        self._audit_finished_callback = callback

    def _extract_fulltext(self, path: Path, prefix_pages: list[str] | None = None) -> Dict:
        cache_path = _fulltext_cache_path(self.fulltext_cache_dir, path)
        if FULLTEXT_CACHE_ENABLED:
            cached = _read_fulltext_cache(cache_path)
            if cached is not None:
                return {**cached, "cached": True}
        try:
            result = _pdf_process_pool().submit(
                _extract_pdf_fulltext_worker,
                str(path),
                list(prefix_pages or []),
            ).result()
        except Exception:
            result = extract_pdf_fulltext(path, prefix_pages=prefix_pages)
        result["cached"] = False
        if FULLTEXT_CACHE_ENABLED and result.get("text"):
            _write_fulltext_cache(cache_path, result)
        return result

    def _pdf_paths(self, issue_only: bool = False) -> list[Path]:
        with self._lock:
            roots = list(self.issue_pdf_roots if issue_only else self.pdf_roots)
        paths = {}
        for root in roots:
            for path in root.rglob("*.pdf"):
                paths[str(path.resolve()).lower()] = path
        return list(paths.values())

    def _infer_profile(self, path: Path) -> tuple[str, str]:
        with self._lock:
            roots = list(self.pdf_roots)
        for root in roots:
            knowledge_base, language = infer_profile(path, root)
            if knowledge_base != "unknown":
                return knowledge_base, language
        return "unknown", "unknown"

    def contains_pdf_path(self, path: Path) -> bool:
        candidate = Path(path).resolve()
        with self._lock:
            roots = list(self.pdf_roots)
        return any(candidate == root or root in candidate.parents for root in roots)

    def create(
        self,
        knowledge_base: str = "",
        mode: str = "full",
        automatic: bool = False,
        strategy: str = "metadata_first",
        paper_job_id: str = "",
    ) -> str:
        require_pdf_parser()
        prefix = "auto_audit" if automatic else "audit"
        audit_id = f"{prefix}_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        self.store.create_audit_job(
            audit_id,
            knowledge_base,
            mode=mode,
            automatic=automatic,
            strategy=strategy,
            paper_job_id=paper_job_id,
        )
        self.enqueue(audit_id)
        return audit_id

    def start_for_download_job(self, paper_job_id: str) -> str:
        """Create one incremental audit scoped to a completed CSV download batch."""
        paper_job = self.store.get_job(paper_job_id) or {}
        if not paper_job or int(paper_job.get("success") or 0) <= 0:
            return ""
        return self.create(
            knowledge_base=str(paper_job.get("knowledge_base") or ""),
            mode="batch",
            automatic=True,
            strategy="metadata_first",
            paper_job_id=str(paper_job_id),
        )

    def delete_and_reaudit(self, audit_id: str) -> Dict:
        """Delete a finished audit record and immediately start its read-only replacement."""
        with self._lock:
            require_pdf_parser()
            if self.store.has_active_audit_job():
                raise RuntimeError("已有审核任务正在运行，请等待完成后再重新审核")
            result = self.store.delete_audit_job(audit_id)
            self._refresh_final_metadata(result.get("paper_job_ids") or [])
            previous_mode = str(result.get("mode") or "full")
            result["reaudit_id"] = self.create(
                knowledge_base=str(result.get("knowledge_base") or ""),
                mode=previous_mode if previous_mode in {"full", "issue_only"} else "full",
                automatic=True,
                strategy="metadata_first",
            )
            result["reaudit_status"] = "queued"
            return result

    def delete(self, audit_id: str) -> Dict:
        """Delete only the selected finished audit record; never create a replacement."""
        with self._lock:
            result = self.store.delete_audit_job(audit_id)
            self._refresh_final_metadata(result.get("paper_job_ids") or [])
            return result

    def _refresh_final_metadata(self, job_ids) -> None:
        if not self.on_metadata_changed:
            return
        for job_id in {str(value) for value in job_ids if value}:
            try:
                self.on_metadata_changed(job_id)
            except Exception as exc:
                print(f"Failed to queue final metadata refresh for {job_id}: {exc}", flush=True)

    def recover_interrupted(self) -> list[str]:
        recovered = []
        for job in self.store.list_recoverable_audit_jobs():
            audit_id = str(job["id"])
            self.store.update_audit_job(
                audit_id,
                status="queued",
                message="后端重启，正在从已保存的进度继续审核",
            )
            self.enqueue(audit_id)
            recovered.append(audit_id)
        return recovered

    def _start_incremental_audit_if_needed(self) -> str:
        with self._lock:
            if (
                self.store.has_unpaused_download_jobs()
                or self.store.has_inflight_download_items()
                or self.store.has_active_audit_job()
                or not self._has_incremental_work()
            ):
                return ""
            return self.create(mode="incremental", automatic=True, strategy="metadata_first")

    def start_incremental_if_idle(self) -> str:
        """Start the post-download incremental audit when the download queue is empty."""
        return self._start_incremental_audit_if_needed()

    def _has_incremental_work(self) -> bool:
        previous = self.store.latest_audit_file_signatures()
        for path in self._pdf_paths():
            signature = current_signature(path)
            if signature is not None and previous.get(str(path.resolve()).lower()) != signature:
                return True
        return False

    def enqueue(self, audit_id: str) -> None:
        with self._lock:
            thread = self._threads.get(audit_id)
            if thread and thread.is_alive():
                self._pause.discard(audit_id)
                return
            if audit_id in self._pending_audits:
                return
            self._pause.discard(audit_id)
            if any(active.is_alive() for active in self._threads.values()):
                self._pending_audits.append(audit_id)
                self.store.update_audit_job(
                    audit_id,
                    status="queued",
                    message="等待上一批论文质量审核完成",
                )
                return
            self._start_audit_thread(audit_id)

    def _start_audit_thread(self, audit_id: str) -> None:
        with self._lock:
            thread = threading.Thread(target=self._run, args=(audit_id,), daemon=True, name=f"library-{audit_id}")
            self._threads[audit_id] = thread
            thread.start()

    def _start_next_pending(self) -> None:
        with self._lock:
            while self._pending_audits:
                next_audit_id = self._pending_audits.popleft()
                job = self.store.get_audit_job(next_audit_id) or {}
                if job.get("status") != "queued":
                    continue
                self._pause.discard(next_audit_id)
                self._start_audit_thread(next_audit_id)
                break

    def pause(self, audit_id: str) -> bool:
        if not self.store.get_audit_job(audit_id):
            return False
        with self._lock:
            self._pause.add(audit_id)
        self.store.update_audit_job(audit_id, status="paused", message="已由用户暂停")
        return True

    def _run(self, audit_id: str) -> None:
        if not pdf_parser_available():
            self.store.update_audit_job(
                audit_id,
                status="error",
                finished_at=time.time(),
                message=pdf_parser_error(),
            )
            with self._lock:
                self._threads.pop(audit_id, None)
            return
        job = self.store.get_audit_job(audit_id) or {}
        selected_kb = str(job.get("knowledge_base") or "")
        selected_paper_job_id = str(job.get("paper_job_id") or "")
        mode = str(job.get("mode") or "full")
        strategy = str(job.get("strategy") or "pdf_full")
        if selected_paper_job_id:
            self._wait_for_batch_metadata(selected_paper_job_id)
        metadata_index = {}
        metadata_stats = {}
        if strategy == "metadata_first" and self.metadata_root:
            metadata_index, metadata_stats = load_metadata_audit_index(self.metadata_root)
        inventory = self.store.pdf_inventory()
        issue_only = mode == "issue_only"
        paths = [
            path
            for path in self._pdf_paths(issue_only=issue_only)
            if (
                (
                    not selected_paper_job_id
                    or str((inventory.get(str(path.resolve()).lower()) or {}).get("job_id") or "")
                    == selected_paper_job_id
                )
                and (
                    not selected_kb
                    or str(
                        (inventory.get(str(path.resolve()).lower()) or {}).get("knowledge_base")
                        or self._infer_profile(path)[0]
                    )
                    == selected_kb
                )
            )
        ]
        completed_paths = self.store.audit_item_paths(audit_id)
        if mode in {"incremental", "batch"}:
            previous = self.store.latest_audit_file_signatures(exclude_audit_id=audit_id)
            paths = [
                path
                for path in paths
                if current_signature(path) != previous.get(str(path.resolve()).lower())
            ]
        counts = self.store.audit_counts(audit_id)
        scan_scope = "问题目录（不含 data/pdfs 正式库）" if issue_only else "论文库"
        scan_message = f"{scan_scope}元数据优先扫描中：先读本批次 Excel，疑难项再读取 PDF；完成后三类问题论文自动分流，不永久删除PDF"
        if strategy != "metadata_first":
            scan_message = f"{scan_scope} PDF 完整扫描中；完成后三类问题论文自动分流，不永久删除PDF"
        self.store.update_audit_job(
            audit_id,
            status="running",
            total=len(paths),
            started_at=time.time(),
            message=scan_message,
        )

        audit_finished = False
        try:
            remaining = [path for path in paths if str(path.resolve()).lower() not in completed_paths]
            for start in range(0, len(remaining), AUDIT_BATCH_SIZE):
                with self._lock:
                    if audit_id in self._pause:
                        return
                batch = remaining[start : start + AUDIT_BATCH_SIZE]
                with ThreadPoolExecutor(max_workers=AUDIT_WORKERS, thread_name_prefix="library-audit") as executor:
                    futures = [
                        executor.submit(
                            self._audit_one,
                            path,
                            inventory.get(str(path.resolve()).lower()),
                            strategy,
                            metadata_index,
                        )
                        for path in batch
                    ]
                    for future in as_completed(futures):
                        # Malformed PDF font maps may emit lone UTF-16
                        # surrogates.  Keep one bad character from aborting the
                        # whole audit or leaking into SQLite/API responses.
                        payload = sanitize_unicode(future.result())
                        self.store.save_audit_item(audit_id, payload)
                        counts["completed"] += 1
                        if payload["identity_status"] == "mismatch":
                            counts["identity_mismatch"] += 1
                        if payload["relevance_status"] == "accepted":
                            counts["relevant"] += 1
                        elif payload["relevance_status"] == "rejected":
                            counts["irrelevant"] += 1
                        if payload["audit_status"] == "manual_review":
                            counts["manual_review"] += 1
                        elif payload["audit_status"] == "suggested_quarantine":
                            counts["suggested_quarantine"] += 1
                        elif payload["audit_status"] == "ocr_required":
                            counts["ocr_required"] += 1
                        if payload["identity_status"] == "broken":
                            counts["broken"] += 1
                        if payload.get("audit_method") == "metadata_excel":
                            counts["metadata_fast"] += 1
                        elif payload.get("audit_method") in {"pdf_fallback", "pdf_full", "pdf_fulltext", "pdf_ocr"}:
                            counts["pdf_fallback"] += 1
                        if payload.get("audit_method") in {"pdf_fulltext", "pdf_ocr"}:
                            counts["fulltext_scanned"] += 1
                        if payload.get("metadata_completeness") == "missing":
                            counts["metadata_missing"] += 1
                        if counts["completed"] % AUDIT_PROGRESS_EVERY == 0:
                            self.store.update_audit_job(audit_id, **counts)
                self.store.update_audit_job(audit_id, **counts)
            completion_message = f"{scan_scope} PDF 完整扫描完成；正在按审核结果自动分流，只移动、不永久删除 PDF"
            if strategy == "metadata_first":
                completion_message = (
                    f"元数据优先扫描完成：Excel 快速判定 {counts['metadata_fast']}，"
                    f"PDF 补充核验 {counts['pdf_fallback']}（全文扫描 {counts['fulltext_scanned']}），"
                    f"建议隔离 {counts['suggested_quarantine']}，需要OCR {counts['ocr_required']}，"
                    f"缺少 Excel 元数据 {counts['metadata_missing']}；"
                    f"已读取 {metadata_stats.get('workbooks', 0)} 个元数据工作簿；正在按状态自动分流，只移动、不永久删除PDF"
                )
            self.store.update_audit_job(
                audit_id,
                status="finished",
                finished_at=time.time(),
                message=completion_message,
                **counts,
            )
            audit_finished = True
        except Exception as exc:
            self.store.update_audit_job(audit_id, status="error", message=str(exc), **counts)
        finally:
            if audit_finished and self._audit_finished_callback:
                try:
                    self._audit_finished_callback(audit_id)
                except Exception as exc:
                    current = self.store.get_audit_job(audit_id) or {}
                    message = str(current.get("message") or "")
                    self.store.update_audit_job(
                        audit_id,
                        message=f"{message}；自动分流失败：{sanitize_unicode(str(exc))}",
                    )
            self._refresh_final_metadata(self.store.paper_job_ids_for_audit(audit_id))
            with self._lock:
                self._threads.pop(audit_id, None)
            self._start_next_pending()

    def _wait_for_batch_metadata(self, paper_job_id: str, timeout_seconds: float = 900.0) -> None:
        """Let the batch metadata workbook finish before applying metadata-first rules."""
        deadline = time.time() + max(0.0, timeout_seconds)
        while time.time() < deadline:
            task = self.store.metadata_task(paper_job_id)
            if not task or task.get("status") in {"finished", "error", "interrupted"}:
                return
            time.sleep(0.2)

    def _audit_one(
        self,
        path: Path,
        item: Dict | None,
        strategy: str = "pdf_full",
        metadata_index: Dict | None = None,
    ) -> Dict:
        knowledge_base = str((item or {}).get("knowledge_base") or "")
        language = str((item or {}).get("language") or "")
        inferred_knowledge_base, inferred_language = self._infer_profile(path)
        knowledge_base = knowledge_base or inferred_knowledge_base
        language = language or inferred_language
        expected_doi = str((item or {}).get("doi") or doi_from_pdf_filename(path) or "")
        metadata_record = None
        if strategy == "metadata_first" and expected_doi:
            metadata_index = metadata_index or {}
            metadata_record = metadata_index.get((knowledge_base, expected_doi.lower()))
            metadata_record = metadata_record or metadata_index.get(("", expected_doi.lower()))
        if metadata_record and str(metadata_record.get("title") or "").strip():
            relevance = classify_relevance(
                knowledge_base,
                str(metadata_record.get("title") or ""),
                str(metadata_record.get("abstract") or ""),
                str(metadata_record.get("keywords") or ""),
            )
            if relevance["status"] in {"accepted", "rejected"}:
                status = "passed" if relevance["status"] == "accepted" else "suggested_quarantine"
                reason = (
                    "Excel 元数据快速审核，未读取 PDF 正文进行身份核验；"
                    + relevance["reason"]
                )
                if not item:
                    reason = "PDF 文件没有匹配到数据库记录；已从文件名恢复预期 DOI；" + reason
                return {
                    "paper_item_id": (item or {}).get("id"),
                    "knowledge_base": knowledge_base,
                    "language": language,
                    "pdf_path": str(path.resolve()),
                    "expected_doi": expected_doi,
                    "detected_pdf_doi": "",
                    "canonical_title": str(metadata_record.get("title") or ""),
                    "pdf_title": "",
                    "title_similarity": None,
                    "identity_status": "not_checked",
                    "relevance_status": relevance["status"],
                    "relevance_score": relevance["score"],
                    "audit_status": status,
                    "reason": reason,
                    "file_sha256": "",
                    "audit_method": "metadata_excel",
                    "metadata_source": str(metadata_record.get("source_workbook") or ""),
                    "metadata_completeness": str(metadata_record.get("completeness") or "partial"),
                    **file_signature_payload(path),
                }

        return self._audit_one_pdf(path, item, knowledge_base, language, expected_doi, metadata_record, strategy)

    def _audit_one_pdf(
        self,
        path: Path,
        item: Dict | None,
        knowledge_base: str,
        language: str,
        expected_doi: str,
        metadata_record: Dict | None,
        strategy: str,
    ) -> Dict:
        audit_method = "pdf_fallback" if strategy == "metadata_first" else "pdf_full"
        metadata_completeness = (
            str((metadata_record or {}).get("completeness") or "missing")
            if strategy == "metadata_first"
            else ""
        )
        valid, structural_error = validate_pdf(path)
        if not valid:
            return audit_payload(
                path,
                item,
                knowledge_base,
                language,
                expected_doi,
                "broken",
                "manual_review",
                "manual_review",
                0.0,
                structural_error,
                audit_method=audit_method,
                metadata_source=str((metadata_record or {}).get("source_workbook") or ""),
                metadata_completeness=metadata_completeness,
            )

        # Historical Excel metadata is already local and sufficient for audit identity/relevance.
        # Avoid a Crossref/OpenAlex network round trip for every downloaded PDF.
        has_local_metadata = bool(str((metadata_record or {}).get("title") or "").strip())
        online = _online_record(self.store, expected_doi) if expected_doi and not has_local_metadata else {}
        canonical_title = str(online.get("title") or (metadata_record or {}).get("title") or "")
        pdf_record = _pdf_record(path)
        foreign_titles: Dict[str, str] = {}

        def foreign_title_lookup(doi: str) -> str:
            key = str(doi or "").lower()
            if key not in foreign_titles:
                try:
                    foreign_titles[key] = str((_online_record(self.store, doi) or {}).get("title") or "")
                except Exception:
                    foreign_titles[key] = ""
            return foreign_titles[key]

        identity = validate_pdf_identity(
            path,
            expected_doi,
            canonical_title,
            pdf_text=str(pdf_record.get("_pdf_text") or ""),
            pdf_record=pdf_record,
            foreign_title_lookup=foreign_title_lookup,
        )
        title = canonical_title or str(pdf_record.get("title") or "")
        abstract = str(online.get("abstract") or (metadata_record or {}).get("abstract") or pdf_record.get("abstract") or "")
        keywords = str(online.get("keywords") or (metadata_record or {}).get("keywords") or pdf_record.get("keywords") or "")
        relevance = classify_relevance(
            knowledge_base,
            title,
            abstract,
            keywords,
        )
        fulltext_result = {}
        if relevance["status"] == "manual_review":
            fulltext = self._extract_fulltext(path, pdf_record.get("_pdf_page_texts") or [])
            if fulltext.get("quality") == "ocr_required":
                ocr_fulltext = self.ocr_client.extract_pdf(path)
                if ocr_fulltext.get("quality") != "ocr_required":
                    fulltext = ocr_fulltext
                    identity = validate_ocr_identity(
                        identity,
                        expected_doi,
                        canonical_title,
                        str(ocr_fulltext.get("identity_text") or ""),
                    )
                    audit_method = "pdf_ocr"
            fulltext_result = classify_fulltext_relevance(knowledge_base, fulltext, title, abstract, keywords)
            relevance = fulltext_result
            if audit_method != "pdf_ocr":
                audit_method = "pdf_fulltext"

        # The client-confirmed identity-insufficient rows are word-specific.
        # Read the same available evidence used for identity/relevance so a
        # marked 保留 word can enter the formal library without a second manual
        # review.  A proved mismatch still takes priority below.
        identity_keep_terms = confirmed_keep_terms(
            knowledge_base,
            " ".join((title, abstract, keywords, str(pdf_record.get("_pdf_text") or ""))),
            "identity_unverified",
        )
        client_direct_keep = list(relevance.get("confirmed_keep_terms") or []) or identity_keep_terms

        if identity["status"] == "mismatch":
            audit_status = "identity_mismatch"
        elif identity["status"] == "unverified" and client_direct_keep:
            retained = ", ".join(client_direct_keep[:6])
            relevance = {
                **relevance,
                "status": "accepted",
                "score": max(float(relevance.get("score") or 0.0), 0.7),
                "reason": (
                    f"甲方确认词语保留，身份依据不足仍直接通过并保留在正式论文库：{retained}；"
                    f"原判定：{relevance['reason']}"
                ),
                "confirmed_keep_to_library": True,
                "confirmed_keep_terms": client_direct_keep,
            }
            audit_status = "passed"
        elif identity["status"] == "unverified":
            # Weak title extraction, reference DOI hits and missing DOI text
            # are not safe reasons to move a downloaded PDF unless a precise
            # 4.0 client-confirmed keep word matched above.
            audit_status = "identity_unverified"
        elif fulltext_result.get("fulltext_quality") == "ocr_required":
            audit_status = "ocr_required"
        elif identity["status"] == "passed" and relevance["status"] == "accepted":
            audit_status = "passed"
        elif relevance["status"] == "rejected" and identity["status"] in {"passed", "not_checked"}:
            audit_status = "suggested_quarantine"
        elif (
            identity["status"] == "manual_review"
            and relevance["status"] == "manual_review"
            and fulltext_result.get("fulltext_quality") == "complete"
            and float(relevance.get("score") or 0.0) <= 0.1
        ):
            audit_status = "suggested_quarantine"
            relevance = {
                **relevance,
                "reason": f"相关性弱且身份依据不足，按甲方确认规则建议隔离：{relevance['reason']}",
            }
        else:
            audit_status = "manual_review"
        reasons = [identity["reason"], relevance["reason"]]
        if not item:
            if expected_doi:
                reasons.insert(0, "PDF文件没有匹配到数据库记录；已从文件名恢复预期 DOI")
            else:
                reasons.insert(0, "PDF文件没有匹配到数据库记录")
        if strategy == "metadata_first":
            reasons.insert(0, "Excel 元数据不足或规则无法定论，已读取 PDF 补充核验")
        return {
            "paper_item_id": (item or {}).get("id"),
            "knowledge_base": knowledge_base,
            "language": language,
            "pdf_path": str(path.resolve()),
            "expected_doi": expected_doi,
            "detected_pdf_doi": "; ".join(identity.get("detected_dois") or []),
            "canonical_title": canonical_title,
            "pdf_title": identity.get("pdf_title") or "",
            "title_similarity": identity.get("title_similarity"),
            "identity_status": identity["status"],
            "relevance_status": relevance["status"],
            "relevance_score": relevance["score"],
            "audit_status": audit_status,
            "reason": "；".join(reason for reason in reasons if reason),
            "file_sha256": sha256_file(path),
            "audit_method": audit_method,
            "metadata_source": str((metadata_record or {}).get("source_workbook") or ""),
            "metadata_completeness": metadata_completeness,
            "fulltext_quality": fulltext_result.get("fulltext_quality", ""),
            "fulltext_pages": fulltext_result.get("fulltext_pages"),
            "fulltext_scanned_pages": fulltext_result.get("fulltext_scanned_pages"),
            "fulltext_extracted_pages": fulltext_result.get("fulltext_extracted_pages"),
            "fulltext_characters": fulltext_result.get("fulltext_characters"),
            "fulltext_coverage": fulltext_result.get("fulltext_coverage"),
            **file_signature_payload(path),
        }

    def ocr_status(self, force: bool = False) -> Dict:
        return self.ocr_client.status(force=force)


class QuarantineManager:
    ALLOWED_STATUSES = {"confirmed_irrelevant", "confirmed_mismatch", "confirmed_broken"}

    def __init__(
        self,
        store,
        pdf_root: Path,
        quarantine_root: Path,
        identity_mismatch_root: Path | None = None,
    ):
        self.store = store
        self.pdf_root = Path(pdf_root).resolve()
        self.pdf_roots = {self.pdf_root}
        self.quarantine_root = Path(quarantine_root).resolve()
        self.identity_mismatch_root = Path(
            identity_mismatch_root or (self.quarantine_root.parent / "Identity mismatch")
        ).resolve()

    def register_pdf_root(self, pdf_root: Path) -> None:
        self.pdf_roots.add(Path(pdf_root).resolve())

    def _require_pdf_child(self, path: Path) -> None:
        for root in self.pdf_roots:
            try:
                require_child(path, root)
                return
            except ValueError:
                continue
        raise ValueError("PDF 路径不在已登记的下载目录中")

    def contains_registered_pdf_path(self, path: Path) -> bool:
        candidate = Path(path).resolve()
        return any(candidate == root or root in candidate.parents for root in self.pdf_roots)

    def quarantine(
        self,
        audit_item_id: int,
        reviewer: str = "",
        allow_suggested: bool = False,
        allow_identity: bool = False,
    ) -> Dict:
        item = self.store.get_audit_item(audit_item_id)
        if not item:
            raise ValueError("审计记录不存在")
        allowed_statuses = (
            self.ALLOWED_STATUSES
            | ({"suggested_quarantine"} if allow_suggested else set())
            | ({"identity_mismatch"} if allow_identity else set())
        )
        if item.get("audit_status") not in allowed_statuses:
            raise ValueError("只有人工确认的问题论文才能隔离")
        source = Path(item["pdf_path"]).resolve()
        self._require_pdf_child(source)
        if not source.is_file():
            raise ValueError("原 PDF 不存在")
        reason_dir = {
            "confirmed_irrelevant": "irrelevant",
            "confirmed_mismatch": "identity_mismatch",
            "confirmed_broken": "broken_pdf",
            "suggested_quarantine": "suggested_quarantine",
            "identity_mismatch": "identity_mismatch",
        }[item["audit_status"]]
        destination_root = (
            self.identity_mismatch_root
            if item["audit_status"] == "identity_mismatch"
            else self.quarantine_root
        )
        target_dir = (
            destination_root
            / reason_dir
            / (item.get("knowledge_base") or "unknown")
            / (item.get("language") or "unknown")
            / item["audit_job_id"]
        )
        target_dir.mkdir(parents=True, exist_ok=True)
        target = unique_target(target_dir / source.name)
        paper_job_id = self.store.paper_job_id_for_audit_item(audit_item_id)
        shutil.move(str(source), str(target))
        try:
            record_id = self.store.create_quarantine_record(audit_item_id, source, target, reason_dir, reviewer)
        except Exception:
            shutil.move(str(target), str(source))
            raise
        return {
            "record_id": record_id,
            "original_path": str(source),
            "quarantine_path": str(target),
            "status": "quarantined",
            "destination": (
                "identity_mismatch"
                if destination_root == self.identity_mismatch_root
                else "quarantine"
            ),
            "paper_job_id": paper_job_id,
        }

    def restore(self, record_id: int, reviewer: str = "") -> Dict:
        record = self.store.get_quarantine_record(record_id)
        if not record or record.get("status") != "quarantined":
            raise ValueError("隔离记录不存在或已经恢复")
        source = Path(record["quarantine_path"]).resolve()
        target = Path(record["original_path"]).resolve()
        if not self.contains_stored_path(source):
            raise ValueError("隔离文件路径不在登记的隔离目录中")
        self._require_pdf_child(target)
        if not source.is_file():
            raise ValueError("隔离文件不存在")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise ValueError("原位置已经存在同名文件，停止恢复")
        paper_job_id = self.store.paper_job_id_for_quarantine_record(record_id)
        shutil.move(str(source), str(target))
        try:
            self.store.mark_quarantine_restored(record_id, reviewer)
        except Exception:
            shutil.move(str(target), str(source))
            raise
        return {
            "record_id": record_id,
            "restored_path": str(target),
            "status": "restored",
            "paper_job_id": paper_job_id,
        }

    def restore_after_reaudit(self, audit_item_id: int, reviewer: str = "") -> Dict:
        """Return an issue-folder PDF to its original library path after it passes re-audit."""
        item = self.store.get_audit_item(audit_item_id)
        if not item or item.get("audit_status") != "passed":
            raise ValueError("只有重新审核通过的论文才能自动恢复")
        source = Path(item["pdf_path"]).resolve()
        if not self.contains_registered_pdf_path(source):
            raise ValueError("PDF 不在已登记的复核或隔离目录中")
        chain = self.store.issue_restore_chain(source)
        target = Path(chain["original_path"]).resolve()
        if not chain["records"]:
            raise ValueError("未找到可恢复的历史分流记录")
        self._require_pdf_child(target)
        if not source.is_file():
            raise ValueError("待恢复 PDF 不存在")
        if target.exists():
            raise ValueError("原下载目录已存在同名文件，停止自动恢复")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
        try:
            self.store.finish_reaudit_restore(audit_item_id, chain["records"], target, reviewer)
        except Exception:
            shutil.move(str(target), str(source))
            raise
        return {"restored_path": str(target), "paper_job_id": self.store.paper_job_id_for_audit_item(audit_item_id)}

    def contains_stored_path(self, path: Path) -> bool:
        candidate = Path(path).resolve()
        return any(
            candidate == root or root in candidate.parents
            for root in (self.quarantine_root, self.identity_mismatch_root)
        )

    def contains_quarantine_path(self, path: Path) -> bool:
        candidate = Path(path).resolve()
        return candidate == self.quarantine_root or self.quarantine_root in candidate.parents

    def contains_identity_mismatch_path(self, path: Path) -> bool:
        candidate = Path(path).resolve()
        return candidate == self.identity_mismatch_root or self.identity_mismatch_root in candidate.parents


class CheckManager:
    """Move manual-review PDFs into a traceable review workspace."""

    def __init__(self, store, pdf_root: Path, check_root: Path):
        self.store = store
        self.pdf_root = Path(pdf_root).resolve()
        self.pdf_roots = {self.pdf_root}
        self.check_root = Path(check_root).resolve()

    def register_pdf_root(self, pdf_root: Path) -> None:
        self.pdf_roots.add(Path(pdf_root).resolve())

    def _require_pdf_child(self, path: Path) -> None:
        for root in self.pdf_roots:
            try:
                require_child(path, root)
                return
            except ValueError:
                continue
        raise ValueError("PDF 路径不在已登记的下载目录中")

    def contains_check_path(self, path: Path) -> bool:
        candidate = Path(path).resolve()
        return candidate == self.check_root or self.check_root in candidate.parents

    def move_to_check(self, audit_item_id: int, reviewer: str = "") -> Dict:
        item = self.store.get_audit_item(audit_item_id)
        if not item:
            raise ValueError("审计记录不存在")
        if item.get("audit_status") != "manual_review":
            raise ValueError("只有待人工复核论文才能移入复核区")
        source = Path(item["pdf_path"]).resolve()
        self._require_pdf_child(source)
        if not source.is_file():
            raise ValueError("原 PDF 不存在")
        target_dir = (
            self.check_root
            / (item.get("knowledge_base") or "unknown")
            / (item.get("language") or "unknown")
            / item["audit_job_id"]
        )
        target_dir.mkdir(parents=True, exist_ok=True)
        target = unique_target(target_dir / source.name)
        paper_job_id = self.store.paper_job_id_for_audit_item(audit_item_id)
        shutil.move(str(source), str(target))
        try:
            record_id = self.store.create_check_record(audit_item_id, source, target, reviewer)
        except Exception:
            shutil.move(str(target), str(source))
            raise
        return {
            "record_id": record_id,
            "original_path": str(source),
            "check_path": str(target),
            "status": "checking",
            "paper_job_id": paper_job_id,
        }

def infer_profile(path: Path, pdf_root: Path) -> tuple[str, str]:
    try:
        parts = path.resolve().relative_to(pdf_root.resolve()).parts
    except ValueError:
        return "unknown", "unknown"
    knowledge_base = parts[0] if parts and parts[0] in {"vaccine_vector", "antigen_antibody_detection"} else "unknown"
    language_map = {"Chinese": "zh", "English": "en", "中文": "zh", "英文": "en"}
    language = language_map.get(parts[1], "unknown") if len(parts) > 1 else "unknown"
    return knowledge_base, language


def audit_payload(
    path,
    item,
    kb,
    language,
    doi,
    identity,
    relevance,
    status,
    score,
    reason,
    audit_method="pdf_full",
    metadata_source="",
    metadata_completeness="",
):
    return {
        "paper_item_id": (item or {}).get("id"), "knowledge_base": kb, "language": language,
        "pdf_path": str(path.resolve()), "expected_doi": doi, "detected_pdf_doi": "",
        "canonical_title": "", "pdf_title": "", "title_similarity": None,
        "identity_status": identity, "relevance_status": relevance, "relevance_score": score,
        "audit_status": status, "reason": reason, "file_sha256": sha256_file(path),
        "audit_method": audit_method, "metadata_source": metadata_source,
        "metadata_completeness": metadata_completeness,
        **file_signature_payload(path),
    }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def current_signature(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return int(stat.st_size), int(stat.st_mtime_ns)


def doi_from_pdf_filename(path: Path) -> str:
    """Reverse the pipeline's <safe DOI>_<sequence>.pdf naming convention."""
    match = re.match(r"^(10\.\d{4,9})_(.+)_\d+$", path.stem, flags=re.IGNORECASE)
    if not match:
        return ""
    return normalize_doi(f"{match.group(1)}/{match.group(2)}")


def pdf_parser_error() -> str:
    return "PDF解析组件 pypdf 未安装，历史审计已停止；请安装 requirements.txt 后重启后端"


def require_pdf_parser() -> None:
    if not pdf_parser_available():
        raise RuntimeError(pdf_parser_error())


def file_signature_payload(path: Path) -> Dict[str, int | None]:
    signature = current_signature(path)
    return {
        "file_size": signature[0] if signature else None,
        "file_mtime_ns": signature[1] if signature else None,
    }


def require_child(path: Path, root: Path) -> None:
    if path != root and root not in path.parents:
        raise ValueError("文件路径超出允许目录")


def unique_target(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(1, 10000):
        candidate = path.with_name(f"{path.stem}_{index}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise ValueError("无法生成唯一隔离文件名")
