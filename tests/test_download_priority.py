import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from paper_web import downloader
from paper_web.downloader import DownloadResult
from paper_web.runner import JobRunner
from paper_web.storage import PaperStore


class DownloadPriorityTests(unittest.TestCase):
    def test_default_download_pool_is_sixteen(self):
        self.assertEqual(downloader.DEFAULT_WORKERS, 16)
        self.assertEqual(downloader.OPENALEX_WORKERS, 16)

    def test_all_scihub_mirrors_are_returned_by_default(self):
        pool = downloader.SciHubMirrorPool(["https://one/", "https://two/", "https://three/"])
        with patch.object(downloader, "SCIHUB_MIRROR_LIMIT", 0):
            self.assertEqual(
                pool.urls_for_request(),
                ["https://one/", "https://two/", "https://three/"],
            )

    def test_fallback_sources_are_strictly_ordered_and_stop_on_success(self):
        calls = []

        def candidates(source, urls, output_path, errors):
            calls.append(source)
            if source == "Semantic Scholar":
                return DownloadResult(status="success", pdf_path=output_path, source=source)
            return None

        with tempfile.TemporaryDirectory() as temp_dir, patch.multiple(
            downloader,
            _get_openalex_work=lambda doi: {"locations": []},
            _download_candidates=candidates,
            download_via_pmc=lambda doi, path: calls.append("PMC") or DownloadResult(status="failed"),
            download_via_europe_pmc=lambda doi, path: calls.append("Europe PMC") or DownloadResult(status="failed"),
            _crossref_pdf_candidates=lambda doi: [],
            _semantic_scholar_pdf_candidates=lambda doi: [],
            _doaj_pdf_candidates=lambda doi: [],
        ):
            result = downloader.download_via_openalex(
                "10.1000/test",
                Path(temp_dir) / "paper.pdf",
            )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.source, "Semantic Scholar")
        self.assertEqual(
            calls,
            ["OpenAlex", "PMC", "Europe PMC", "Crossref", "Semantic Scholar"],
        )

    def test_identity_repair_prefers_official_sources_and_never_uses_scihub(self):
        calls = []

        def candidates(source, urls, output_path, errors):
            calls.append(source)
            if source == "DOI official page":
                return DownloadResult(status="success", pdf_path=output_path, source=source)
            return None

        with tempfile.TemporaryDirectory() as temp_dir, patch.multiple(
            downloader,
            _download_candidates=candidates,
            download_via_pmc=lambda doi, path: calls.append("PMC") or DownloadResult(status="failed"),
            download_via_europe_pmc=lambda doi, path: calls.append("Europe PMC") or DownloadResult(status="failed"),
            _crossref_pdf_candidates=lambda doi: [],
            _direct_publisher_candidates=lambda doi: [],
        ):
            result = downloader.download_via_identity_repair(
                "10.1000/test", Path(temp_dir) / "paper.pdf"
            )

        self.assertEqual(result.status, "success")
        self.assertEqual(calls, ["PMC", "Europe PMC", "Crossref", "DOI official page"])
        self.assertNotIn("Sci-Hub", calls)

    def test_final_failure_is_recorded_only_after_every_source(self):
        calls = []

        def candidates(source, urls, output_path, errors):
            calls.append(source)
            return None

        with tempfile.TemporaryDirectory() as temp_dir, patch.multiple(
            downloader,
            _get_openalex_work=lambda doi: {"locations": []},
            _download_candidates=candidates,
            download_via_pmc=lambda doi, path: calls.append("PMC") or DownloadResult(status="failed"),
            download_via_europe_pmc=lambda doi, path: calls.append("Europe PMC") or DownloadResult(status="failed"),
            _crossref_pdf_candidates=lambda doi: [],
            _semantic_scholar_pdf_candidates=lambda doi: [],
            _doaj_pdf_candidates=lambda doi: [],
            _direct_publisher_candidates=lambda doi: [],
        ):
            result = downloader.download_via_openalex(
                "10.1000/test",
                Path(temp_dir) / "paper.pdf",
            )

        self.assertEqual(result.status, "failed")
        self.assertEqual(
            calls,
            [
                "OpenAlex",
                "PMC",
                "Europe PMC",
                "Crossref",
                "Semantic Scholar",
                "DOAJ",
                "DOI official page",
                "publisher address",
            ],
        )

    def test_scihub_timeout_also_enters_complete_fallback_chain(self):
        requested_statuses = []

        class Store:
            @staticmethod
            def items_by_status(job_id, statuses):
                requested_statuses.extend(statuses)
                return []

        runner = JobRunner(Store(), Path(tempfile.gettempdir()) / "paper-pipeline-timeout")
        runner._run_openalex_phase("timeout-job", Path(tempfile.gettempdir()))

        self.assertEqual(requested_statuses, ["failed", "broken", "timeout"])

    def test_jobs_share_one_serial_dispatcher(self):
        class Store:
            @staticmethod
            def get_job(job_id):
                return {"id": job_id, "status": "queued"}

        runner = JobRunner(Store(), Path(tempfile.gettempdir()) / "paper-pipeline-test")
        order = []
        active = 0
        maximum = 0
        lock = threading.Lock()
        completed = threading.Event()

        def run_job(job_id, mode="auto"):
            nonlocal active, maximum
            with lock:
                active += 1
                maximum = max(maximum, active)
                order.append(job_id)
            time.sleep(0.05)
            with lock:
                active -= 1
                if len(order) == 2:
                    completed.set()

        runner._run_job = run_job
        runner.enqueue("first")
        runner.enqueue("second")

        self.assertTrue(completed.wait(2))
        self.assertEqual(order, ["first", "second"])
        self.assertEqual(maximum, 1)

    def test_pdf_validation_runs_after_all_automatic_download_sources(self):
        class Store:
            @staticmethod
            def get_job(job_id):
                return {"id": job_id, "status": "queued"}

            @staticmethod
            def requeue_stale_downloading(job_id, stale_seconds=0):
                return None

            @staticmethod
            def finish_job_if_complete(job_id):
                return None

            @staticmethod
            def has_unpaused_download_jobs():
                return False

            @staticmethod
            def has_inflight_download_items():
                return False

        runner = JobRunner(Store(), Path(tempfile.gettempdir()) / "paper-pipeline-order")
        order = []
        runner._output_dir_for_job = lambda job_id: Path(tempfile.gettempdir())
        runner._run_scihub_phase = lambda job_id, output: order.append("scihub")
        runner._run_openalex_phase = lambda job_id, output: order.append("fallbacks")
        runner._run_validation_phase = lambda job_id: order.append("validation")
        runner._write_failure_outputs = lambda job_id: None
        runner._write_metadata_output = lambda job_id: None

        runner._run_job("ordered-job")

        self.assertEqual(order, ["scihub", "fallbacks", "validation"])

    def test_new_download_round_invalidates_previous_validation_progress(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = PaperStore(root / "pipeline.sqlite3")
            upload = root / "papers.csv"
            upload.write_text("doi\n10.1000/stale-validation\n", encoding="utf-8")
            store.create_job("stale-validation", upload.name, upload, ["10.1000/stale-validation"])
            store.start_phase("stale-validation", "validation", "PDF 统一校验", 1)
            store.finish_phase("stale-validation", "validation")

            store.start_phase("stale-validation", "openalex", "下载来源", 1)

            phases = {
                phase["phase_key"]: phase
                for phase in store.get_job_with_items("stale-validation")["phases"]
            }
            self.assertEqual(phases["validation"]["status"], "queued")
            self.assertEqual(phases["validation"]["total"], 0)
            self.assertEqual(phases["validation"]["completed"], 0)

    def test_validation_refuses_to_start_while_download_items_are_unfinished(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = PaperStore(root / "pipeline.sqlite3")
            upload = root / "papers.csv"
            upload.write_text("doi\n10.1000/not-ready\n", encoding="utf-8")
            store.create_job("not-ready", upload.name, upload, ["10.1000/not-ready"])
            runner = JobRunner(store, root / "pdfs")

            with self.assertRaisesRegex(RuntimeError, "禁止提前执行"):
                runner._run_validation_phase("not-ready")

    def test_success_source_is_saved_and_counted(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = PaperStore(root / "pipeline.sqlite3")
            upload = root / "papers.csv"
            upload.write_text("doi\n10.1000/source\n", encoding="utf-8")
            store.create_job(
                "source-job",
                upload.name,
                upload,
                ["10.1000/source"],
                "vaccine_vector",
                "wos",
                "en",
                "source-hash",
            )
            item = store.get_job_with_items("source-job")["items"][0]
            run_id = store.start_phase("source-job", "openalex", "fallback", 1)
            attempt_id = store.record_attempt_start(item, "openalex", run_id)
            store.record_attempt_result(
                attempt_id,
                "source-job",
                "openalex",
                item["id"],
                "success",
                root / "paper.pdf",
                download_source="PMC",
            )

            payload = store.get_job_with_items("source-job")
            self.assertEqual(payload["items"][0]["download_source"], "PMC")
            self.assertEqual(payload["download_source_counts"], {"PMC": 1})

    def test_retry_job_requeues_every_unsuccessful_status(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = PaperStore(root / "pipeline.sqlite3")
            upload = root / "retry.csv"
            upload.write_text(
                "doi\n10.1000/failed\n10.1000/broken\n10.1000/timeout\n",
                encoding="utf-8",
            )
            store.create_job(
                "retry-job",
                upload.name,
                upload,
                ["10.1000/failed", "10.1000/broken", "10.1000/timeout"],
                "vaccine_vector",
                "wos",
                "en",
                "retry-hash",
            )
            items = store.get_job_with_items("retry-job")["items"]
            for item, status in zip(items, ("failed", "broken", "timeout")):
                store.set_item_status(item["id"], status, error=status)

            self.assertTrue(store.retry_job("retry-job"))
            statuses = {item["status"] for item in store.get_job_with_items("retry-job")["items"]}
            self.assertEqual(statuses, {"queued"})


if __name__ == "__main__":
    unittest.main()
