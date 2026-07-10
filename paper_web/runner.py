import threading
from pathlib import Path

from .downloader import (
    LIBRARY_WORKERS,
    OPENALEX_WORKERS,
    USE_LIBRARY_FALLBACK,
    USE_OPENALEX_FALLBACK,
    DownloadResult,
    download_many,
    download_one_library,
    download_one_openalex,
    download_one_scihub,
    validate_pdf,
)
from .failure_csv import write_failure_csv
from .failure_report import generate_failure_report
from .library_profile import categorized_pdf_dir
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
    ):
        self.store = store
        self.pdf_root = Path(pdf_root)
        self.failure_report_dir = Path(failure_report_dir) if failure_report_dir else None
        self.failure_csv_dir = Path(failure_csv_dir) if failure_csv_dir else None
        self._threads = {}
        self._lock = threading.Lock()

    def enqueue(self, job_id: str, mode: str = "auto") -> None:
        with self._lock:
            thread = self._threads.get(job_id)
            if thread and thread.is_alive():
                return
        thread = threading.Thread(target=self._run_job, args=(job_id, mode), daemon=True)
        with self._lock:
            self._threads[job_id] = thread
        thread.start()

    def enqueue_channel(self, job_id: str, channel: str) -> None:
        self.enqueue(job_id, mode=channel)

    def is_running(self, job_id: str) -> bool:
        with self._lock:
            thread = self._threads.get(job_id)
            return bool(thread and thread.is_alive())

    def _run_job(self, job_id: str, mode: str = "auto") -> None:
        try:
            self.store.requeue_stale_downloading(job_id, stale_seconds=0)
            output_dir = self._output_dir_for_job(job_id)

            if mode in {"auto", PHASE_SCIHUB}:
                self._run_scihub_phase(job_id, output_dir)
                self._run_validation_phase(job_id)

            if USE_OPENALEX_FALLBACK and mode in {"auto", PHASE_OPENALEX, PHASE_SCIHUB}:
                self._run_openalex_phase(job_id, output_dir)

            if USE_LIBRARY_FALLBACK and mode in {"auto", PHASE_SCIHUB, PHASE_OPENALEX}:
                self._run_library_phase(job_id, output_dir)
            elif mode == PHASE_LIBRARY:
                self._run_library_phase(job_id, output_dir)

            self.store.finish_job_if_complete(job_id)
            self._write_failure_outputs(job_id)
        except Exception as exc:
            self.store.requeue_stale_downloading(job_id, stale_seconds=0)
            self.store.refresh_counts(job_id)
            self.store.set_job_status(job_id, "error", str(exc))
            self._write_failure_outputs(job_id)
        finally:
            with self._lock:
                self._threads.pop(job_id, None)

    def _output_dir_for_job(self, job_id: str) -> Path:
        job = self.store.get_job(job_id) or {}
        return categorized_pdf_dir(
            self.pdf_root,
            job.get("knowledge_base", ""),
            job.get("language", ""),
            job_id,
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
        self.store.finish_phase(job_id, PHASE_SCIHUB)
        self.store.refresh_counts(job_id)

    def _run_validation_phase(self, job_id: str) -> None:
        validation_items = self.store.success_items_with_pdfs(job_id)
        validation_run = self.store.start_phase(job_id, PHASE_VALIDATION, "PDF 重新校验", len(validation_items))
        self._validate_success_pdfs(job_id, validation_run)
        self.store.finish_phase(job_id, PHASE_VALIDATION)
        self.store.refresh_counts(job_id)

    def _run_openalex_phase(self, job_id: str, output_dir: Path) -> None:
        oa_items = self.store.items_by_status(job_id, ["failed", "broken"])
        if not oa_items:
            return
        oa_run = self.store.start_phase(job_id, PHASE_OPENALEX, "渠道 2：OpenAlex/OA", len(oa_items))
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
        self.store.finish_phase(job_id, PHASE_OPENALEX)
        self.store.refresh_counts(job_id)

    def _run_library_phase(self, job_id: str, output_dir: Path) -> None:
        library_items = self.store.items_by_status(job_id, ["failed", "broken"])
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
        self.store.finish_phase(job_id, PHASE_LIBRARY)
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
                )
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
        )

    def _validate_success_pdfs(self, job_id: str, run_id: int) -> None:
        for item in self.store.success_items_with_pdfs(job_id):
            attempt_id = self.store.record_attempt_start(item, PHASE_VALIDATION, run_id, mark_item=False)
            pdf_path = Path(item["pdf_path"])
            if not pdf_path.exists():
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
                self.store.record_attempt_result(
                    attempt_id,
                    job_id,
                    PHASE_VALIDATION,
                    item["id"],
                    "success",
                    pdf_path,
                )

def _append_channel_error(existing: str, channel: str, error: str) -> str:
    error = error or "未知错误"
    if existing:
        return f"{existing}\n\n[{channel}] {error}"
    return f"[{channel}] {error}"
