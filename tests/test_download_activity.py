import gc
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from paper_web.downloader import DownloadResult, download_many
from paper_web.runner import JobRunner
from paper_web.storage import PaperStore


class DownloadActivityTests(unittest.TestCase):
    def test_download_many_stops_submitting_new_items_after_pause(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            stopped = {"value": False}
            processed = []

            def on_done(item, result):
                processed.append(item["id"])
                stopped["value"] = True

            with patch("paper_web.downloader.fetch_proxies", return_value=[]):
                download_many(
                    [{"id": 1, "doi": "10.1000/one"}, {"id": 2, "doi": "10.1000/two"}],
                    Path(temp_dir) / "pdfs",
                    on_start=lambda item: None,
                    on_done=on_done,
                    max_workers=1,
                    download_func=lambda doi, output, proxy, sequence: DownloadResult(status="failed"),
                    should_stop=lambda: stopped["value"],
                )

            self.assertEqual(processed, [1])

    def test_runner_pauses_and_resumes_a_queued_job(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = PaperStore(root / "pipeline.sqlite3")
            upload = root / "papers.csv"
            upload.write_text("doi\n10.1000/pause\n", encoding="utf-8")
            store.create_job(
                "pause-job",
                upload.name,
                upload,
                ["10.1000/pause"],
                "vaccine_vector",
                "wos",
                "en",
                "hash-pause",
            )
            runner = JobRunner(store, root / "pdfs")

            self.assertTrue(runner.pause("pause-job"))
            self.assertEqual(store.get_job("pause-job")["status"], "paused")
            self.assertTrue(store.has_active_download_jobs())
            self.assertFalse(store.has_unpaused_download_jobs())
            self.assertFalse(store.has_inflight_download_items())

            with patch.object(runner, "enqueue") as enqueue:
                self.assertTrue(runner.resume("pause-job"))
                enqueue.assert_called_once_with("pause-job")
            self.assertEqual(store.get_job("pause-job")["status"], "queued")
            self.assertTrue(store.has_unpaused_download_jobs())
            del runner, store
            gc.collect()

    def test_summary_counts_downloading_items_across_jobs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = PaperStore(root / "pipeline.sqlite3")
            first_csv = root / "first.csv"
            second_csv = root / "second.csv"
            first_csv.write_text("doi\n10.1000/first\n", encoding="utf-8")
            second_csv.write_text("doi\n10.1000/second\n", encoding="utf-8")
            for job_id, upload in (("first", first_csv), ("second", second_csv)):
                store.create_job(
                    job_id,
                    upload.name,
                    upload,
                    [f"10.1000/{job_id}"],
                    "vaccine_vector",
                    "wos",
                    "en",
                    f"hash-{job_id}",
                )

            first_item = store.get_job_with_items("first")["items"][0]
            store.set_item_downloading(first_item["id"], "queued")

            summary = store.download_activity_summary()
            self.assertEqual(summary["downloading_items"], 1)
            self.assertEqual(summary["queued_items"], 1)
            self.assertEqual(summary["queued_jobs"], 2)
            del store
            gc.collect()


if __name__ == "__main__":
    unittest.main()
