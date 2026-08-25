import threading
from collections import deque
from pathlib import Path

from .downloader import (
    LIBRARY_WORKERS,
    OPENALEX_WORKERS,
    DownloadResult,
    download_many,
    download_one_library,
    download_one_openalex,
    download_one_scihub,
    validate_pdf,
)
from .failure_csv import write_failure_csv
from .failure_report import generate_failure_report
from .library_profile import categorized_pdf_dir, pdf_subdir_for_job
from .metadata import AUTO_METADATA, BACKFILL_METADATA_ON_START, MetadataWriter
from .quality import validate_pdf_identity
from .storage import PaperStore

PROGRESS_REFRESH_EVERY = 50
PHASE_SCIHUB = "scihub"
PHASE_VALIDATION = "validation"
PHASE_OPENALEX = "openalex"
PHASE_LIBRARY = "library"
FALLBACK_PHASES = {PHASE_OPENALEX, PHASE_LIBRARY}


class JobRunner:
    def __init__(
        self,
        store: PaperStore,
        pdf_root: Path,
        failure_report_dir: Path | None = None,
        failure_csv_dir: Path | None = None,
        metadata_dir: Path | None = None,
        pdf_stats=None,
        audit_metadata_dir: Path | None = None,
    ):
        self.store = store
        self.pdf_root = Path(pdf_root)
        self.failure_report_dir = Path(failure_report_dir) if failure_report_dir else None
        self.failure_csv_dir = Path(failure_csv_dir) if failure_csv_dir else None
        self.metadata_writer = (
            MetadataWriter(store, metadata_dir, self.pdf_root, audit_metadata_dir)
            if metadata_dir
            else None
        )
        self.pdf_stats = pdf_stats
        self._threads = {}
        self._lock = threading.Lock()
        self._batch_queue = deque()
        self._batch_pending = set()
        self._batch_thread = None
        self._downloads_idle_callback = None
        self._job_completed_callback = None
        self._pause_requested = set()

    def set_downloads_idle_callback(self, callback) -> None:
        """Run callback after the final queued/running download job has ended."""
        self._downloads_idle_callback = callback

    def set_job_completed_callback(self, callback) -> None:
        """Run callback whenever one CSV download batch reaches its final state."""
        self._job_completed_callback = callback

    def enqueue(self, job_id: str, mode: str = "auto") -> None:
        if (self.store.get_job(job_id) or {}).get("status") == "paused":
            return
        with self._lock:
            thread = self._threads.get(job_id)
            if (thread and thread.is_alive()) or job_id in self._batch_pending:
                return
            self._batch_pending.add(job_id)
            self._batch_queue.append((job_id, mode))
            if self._batch_thread and self._batch_thread.is_alive():
                return
            self._batch_thread = threading.Thread(
                target=self._run_batch,
                daemon=True,
                name="paper-download-dispatcher",
            )
            self._batch_thread.start()

    def enqueue_channel(self, job_id: str, channel: str) -> None:
        self.enqueue(job_id, mode=channel)

    def enqueue_batch(self, job_ids) -> None:
        """Add directory-imported jobs to the same global, strictly serial queue."""
        pending = [str(job_id) for job_id in job_ids if job_id]
        if not pending:
            return
        with self._lock:
            for job_id in pending:
                if job_id not in self._batch_pending:
                    self._batch_pending.add(job_id)
                    self._batch_queue.append((job_id, "auto"))
            if self._batch_thread and self._batch_thread.is_alive():
                return
            self._batch_thread = threading.Thread(target=self._run_batch, daemon=True, name="directory-import-jobs")
            self._batch_thread.start()

    def _run_batch(self) -> None:
        while True:
            with self._lock:
                if not self._batch_queue:
                    self._batch_thread = None
                    return
                job_id, mode = self._batch_queue.popleft()
                self._batch_pending.discard(job_id)
                active = self._threads.get(job_id)
                if active and active.is_alive():
                    continue
                self._threads[job_id] = threading.current_thread()
            self._run_job(job_id, mode)

    def is_running(self, job_id: str) -> bool:
        with self._lock:
            thread = self._threads.get(job_id)
            return bool((thread and thread.is_alive()) or job_id in self._batch_pending)

    def recover_metadata_jobs(self) -> None:
        if self.metadata_writer:
            self.metadata_writer.recover()

    def start_metadata_backfill(self) -> None:
        if not AUTO_METADATA or not BACKFILL_METADATA_ON_START or not self.metadata_writer:
            return
        thread = threading.Thread(
            target=self.metadata_writer.enqueue_historical_backfill,
            name="paper-metadata-backfill-scan",
            daemon=True,
        )
        thread.start()

    def pause(self, job_id: str) -> bool:
        job = self.store.get_job(job_id)
        if not job or job.get("status") not in {"queued", "running"}:
            return False
        with self._lock:
            self._pause_requested.add(job_id)
        self.store.set_job_status(
            job_id,
            "paused",
            "已暂停领取新的 DOI；正在执行的下载请求完成后停止",
        )
        return True

    def resume(self, job_id: str) -> bool:
        job = self.store.get_job(job_id)
        if not job or job.get("status") not in {"paused", "error", "interrupted"}:
            return False
        if not self.store.resume_job(job_id):
            return False
        with self._lock:
            self._pause_requested.discard(job_id)
            active = self._threads.get(job_id)
        if active and active.is_alive():
            threading.Thread(
                target=self._enqueue_after_thread,
                args=(job_id, active),
                daemon=True,
                name=f"resume-{job_id}",
            ).start()
        else:
            self.enqueue(job_id)
        return True

    def _enqueue_after_thread(self, job_id: str, active: threading.Thread) -> None:
        active.join()
        if (self.store.get_job(job_id) or {}).get("status") == "queued":
            self.enqueue(job_id)

    def _pause_is_requested(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._pause_requested

    def _finish_pause(self, job_id: str) -> None:
        self.store.set_job_status(job_id, "paused", "下载已暂停；点击“继续下载”可恢复")

    def enqueue_metadata(self, job_id: str, force: bool = False) -> bool:
        if not self.metadata_writer:
            return False
        return self.metadata_writer.enqueue(job_id, force=force)

    def _run_job(self, job_id: str, mode: str = "auto") -> None:
        try:
            if self._pause_is_requested(job_id) or (self.store.get_job(job_id) or {}).get("status") == "paused":
                self._finish_pause(job_id)
                return
            self.store.requeue_stale_downloading(job_id, stale_seconds=0)
            output_dir = self._output_dir_for_job(job_id)

            if mode in {"auto", PHASE_SCIHUB}:
                self._run_scihub_phase(job_id, output_dir)
                if self._pause_is_requested(job_id):
                    self._finish_pause(job_id)
                    return

            if mode in {"auto", PHASE_OPENALEX, PHASE_SCIHUB}:
                self._run_openalex_phase(job_id, output_dir)
                if self._pause_is_requested(job_id):
                    self._finish_pause(job_id)
                    return

            if mode == PHASE_LIBRARY:
                self._run_library_phase(job_id, output_dir)
            if self._pause_is_requested(job_id):
                self._finish_pause(job_id)
                return

            # Validate only after every configured download source has finished.
            if mode in {"auto", PHASE_SCIHUB, PHASE_OPENALEX, PHASE_LIBRARY}:
                self._run_validation_phase(job_id)
            if self._pause_is_requested(job_id):
                self._finish_pause(job_id)
                return

            self.store.finish_job_if_complete(job_id)
            self._write_failure_outputs(job_id)
            self._write_metadata_output(job_id)
            completed_job = self.store.get_job(job_id) or {}
            if completed_job.get("status") == "finished" and self._job_completed_callback:
                try:
                    self._job_completed_callback(job_id)
                except Exception as exc:
                    print(f"Failed to start CSV batch quality audit for {job_id}: {exc}", flush=True)
        except Exception as exc:
            self.store.requeue_stale_downloading(job_id, stale_seconds=0)
            self.store.refresh_counts(job_id)
            self.store.set_job_status(job_id, "error", str(exc))
            self._write_failure_outputs(job_id)
        finally:
            with self._lock:
                self._threads.pop(job_id, None)
            callback = self._downloads_idle_callback
            if (
                callback
                and not self.store.has_unpaused_download_jobs()
                and not self.store.has_inflight_download_items()
            ):
                try:
                    callback()
                except Exception as exc:
                    print(f"Failed to start post-download library audit: {exc}", flush=True)

    def _output_dir_for_job(self, job_id: str) -> Path:
        job = self.store.get_job(job_id) or {}
        return categorized_pdf_dir(
            Path(job.get("output_root") or self.pdf_root),
            job.get("knowledge_base", ""),
            job.get("language", ""),
            pdf_subdir_for_job(job),
        )

    def _write_failure_outputs(self, job_id: str) -> None:
        if not self.failure_report_dir and not self.failure_csv_dir:
            return
        try:
            report_data = self.store.failure_report_data(job_id)
            if report_data and self.failure_report_dir:
                generate_failure_report(report_data, self.failure_report_dir)
            if report_data and self.failure_csv_dir:
                write_failure_csv(report_data, self.failure_csv_dir)
        except Exception as exc:
            print(f"Failed to generate failure outputs for {job_id}: {exc}", flush=True)

    def _write_metadata_output(self, job_id: str) -> None:
        if AUTO_METADATA and self.metadata_writer and self.store.success_items_with_pdfs(job_id):
            self.metadata_writer.enqueue(job_id)

    def _run_scihub_phase(self, job_id: str, output_dir: Path) -> None:
        scihub_items = self.store.queued_items(job_id)
        if not scihub_items:
            return
        scihub_run = self.store.start_phase(job_id, PHASE_SCIHUB, "渠道 1：Sci-Hub", len(scihub_items))
        self._run_download_phase(
            job_id,
            scihub_items,
            output_dir,
            download_one_scihub,
            PHASE_SCIHUB,
            "Sci-Hub",
            scihub_run,
        )
        self.store.finish_phase(job_id, PHASE_SCIHUB, "paused" if self._pause_is_requested(job_id) else "finished")
        self.store.refresh_counts(job_id)

    def _run_validation_phase(self, job_id: str) -> None:
        unfinished = self.store.items_by_status(job_id, ["queued", "downloading"])
        if unfinished:
            raise RuntimeError(
                f"仍有 {len(unfinished)} 篇论文等待下载或正在下载，禁止提前执行 PDF 统一校验"
            )
        validation_items = self.store.success_items_with_pdfs(job_id)
        validation_run = self.store.start_phase(
            job_id,
            PHASE_VALIDATION,
            "PDF 统一校验（全部下载来源完成后）",
            len(validation_items),
        )
        self._validate_success_pdfs(job_id, validation_run)
        self.store.finish_phase(job_id, PHASE_VALIDATION, "paused" if self._pause_is_requested(job_id) else "finished")
        self.store.refresh_counts(job_id)

    def _run_openalex_phase(self, job_id: str, output_dir: Path) -> None:
        # Every DOI that did not produce a usable PDF from Sci-Hub must enter
        # the complete fallback chain.  A timeout is only a Sci-Hub phase
        # result; it is not a final DOI failure.
        oa_items = self.store.items_by_status(job_id, ["failed", "broken", "timeout"])
        if not oa_items:
            return
        oa_run = self.store.start_phase(
            job_id,
            PHASE_OPENALEX,
            "渠道 2：OpenAlex→PMC→Europe PMC→Crossref→Semantic Scholar→DOAJ→DOI/出版商",
            len(oa_items),
        )
        self._run_download_phase(
            job_id,
            oa_items,
            output_dir,
            download_one_openalex,
            PHASE_OPENALEX,
            "OpenAlex/OA",
            oa_run,
            max_workers=OPENALEX_WORKERS,
        )
        self.store.finish_phase(job_id, PHASE_OPENALEX, "paused" if self._pause_is_requested(job_id) else "finished")
        self.store.refresh_counts(job_id)

    def _run_library_phase(self, job_id: str, output_dir: Path) -> None:
        library_items = self.store.items_by_status(job_id, ["failed", "broken", "timeout"])
        if not library_items:
            return
        library_run = self.store.start_phase(job_id, PHASE_LIBRARY, "渠道 3：图书馆/出版社", len(library_items))
        self._run_download_phase(
            job_id,
            library_items,
            output_dir,
            download_one_library,
            PHASE_LIBRARY,
            "图书馆/出版社",
            library_run,
            max_workers=LIBRARY_WORKERS,
        )
        self.store.finish_phase(job_id, PHASE_LIBRARY, "paused" if self._pause_is_requested(job_id) else "finished")
        self.store.refresh_counts(job_id)

    def _mark_done(self, item: dict, result: DownloadResult) -> None:
        self.store.set_item_status(item["id"], result.status, result.pdf_path, result.error)

    def _run_download_phase(
        self,
        job_id: str,
        items: list[dict],
        output_dir: Path,
        download_func,
        phase_key: str,
        channel_label: str,
        run_id: int,
        max_workers: int | None = None,
    ) -> None:
        if not items:
            return
        completed_since_refresh = 0
        progress_lock = threading.Lock()
        attempts = {}
        attempts_lock = threading.Lock()

        def mark_start(item: dict) -> None:
            attempt_id = self.store.record_attempt_start(item, phase_key, run_id)
            with attempts_lock:
                attempts[item["id"]] = attempt_id

        def mark_done(item: dict, result: DownloadResult) -> None:
            nonlocal completed_since_refresh
            with attempts_lock:
                attempt_id = attempts.get(item["id"])
            if attempt_id is None:
                attempt_id = self.store.record_attempt_start(item, phase_key, run_id)
            if phase_key in FALLBACK_PHASES and item["status"] == "broken" and result.status == "failed":
                error = _append_channel_error(item.get("error", ""), channel_label, result.error)
                self.store.record_attempt_result(
                    attempt_id,
                    job_id,
                    phase_key,
                    item["id"],
                    result.status,
                    result.pdf_path,
                    error,
                    keep_item_status="broken",
                    download_source=(result.source or channel_label) if result.status in {"success", "broken"} else "",
                )
            else:
                if result.error:
                    result.error = _append_channel_error("", channel_label, result.error)
                self.store.record_attempt_result(
                    attempt_id,
                    job_id,
                    phase_key,
                    item["id"],
                    result.status,
                    result.pdf_path,
                    result.error,
                    download_source=(result.source or channel_label) if result.status in {"success", "broken"} else "",
                )
            if result.status == "success" and result.pdf_path and self.pdf_stats:
                self.pdf_stats.record_pdf(result.pdf_path)
            with progress_lock:
                completed_since_refresh += 1
                if completed_since_refresh >= PROGRESS_REFRESH_EVERY:
                    self.store.refresh_phase_counts(job_id, phase_key)
                    self.store.refresh_counts(job_id)
                    completed_since_refresh = 0

        download_many(
            items,
            output_dir,
            on_start=mark_start,
            on_done=mark_done,
            download_func=download_func,
            max_workers=max_workers if max_workers is not None else None,
            should_stop=lambda: self._pause_is_requested(job_id),
        )

    def _validate_success_pdfs(self, job_id: str, run_id: int) -> None:
        for item in self.store.success_items_with_pdfs(job_id):
            if self._pause_is_requested(job_id):
                return
            attempt_id = self.store.record_attempt_start(item, PHASE_VALIDATION, run_id, mark_item=False)
            pdf_path = Path(item["pdf_path"])
            if not pdf_path.exists():
                if self.pdf_stats:
                    self.pdf_stats.discard_pdf(pdf_path)
                self.store.record_attempt_result(
                    attempt_id,
                    job_id,
                    PHASE_VALIDATION,
                    item["id"],
                    "broken",
                    error="PDF 文件不存在，校验后标记为损坏",
                )
                continue
            valid, error = validate_pdf(pdf_path)
            if not valid:
                deleted = False
                try:
                    pdf_path.unlink()
                    deleted = True
                except OSError as exc:
                    error = f"{error}; failed to delete broken PDF: {exc}"
                if deleted and self.pdf_stats:
                    self.pdf_stats.discard_pdf(pdf_path)
                if deleted:
                    error = f"{error}; broken PDF file deleted"
                self.store.record_attempt_result(
                    attempt_id,
                    job_id,
                    PHASE_VALIDATION,
                    item["id"],
                    "broken",
                    pdf_path,
                    f"PDF 重新校验失败：{error}",
                )
            else:
                identity = validate_pdf_identity(
                    pdf_path,
                    item.get("doi") or "",
                    item.get("canonical_title") or "",
                )
                self.store.save_identity_result(item["id"], identity)
                if identity["status"] == "mismatch":
                    self.store.record_attempt_result(
                        attempt_id,
                        job_id,
                        PHASE_VALIDATION,
                        item["id"],
                        "success",
                        pdf_path,
                        f"PDF身份校验失败：{identity['reason']}",
                    )
                    continue
                if self.pdf_stats:
                    self.pdf_stats.record_pdf(pdf_path)
                self.store.record_attempt_result(
                    attempt_id,
                    job_id,
                    PHASE_VALIDATION,
                    item["id"],
                    "success",
                    pdf_path,
                )

    def delete_previously_detected_broken_pdfs(self) -> int:
        """Delete files previously flagged broken only after validating them again."""
        removed = 0
        for path_text in self.store.validation_broken_pdf_paths():
            pdf_path = Path(path_text)
            if not pdf_path.is_file():
                continue
            valid, _ = validate_pdf(pdf_path)
            if valid:
                continue
            try:
                pdf_path.unlink()
                if self.pdf_stats:
                    self.pdf_stats.discard_pdf(pdf_path)
                removed += 1
            except OSError as exc:
                print(f"Failed to delete broken PDF {pdf_path}: {exc}", flush=True)
        return removed

def _append_channel_error(existing: str, channel: str, error: str) -> str:
    error = error or "未知错误"
    if existing:
        return f"{existing}\n\n[{channel}] {error}"
    return f"[{channel}] {error}"
