import tempfile
import unittest
import gc
import json
import time
from pathlib import Path
from unittest.mock import patch

from paper_web.audit import CheckManager, LibraryAuditRunner, QuarantineManager, doi_from_pdf_filename
from paper_web.storage import PaperStore
from paper_web.quality import precheck_paper


class QualityWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = PaperStore(self.root / "paper_pipeline.sqlite3")

    def tearDown(self):
        del self.store
        gc.collect()
        self.temp.cleanup()

    def test_structured_upload_enters_download_queue_without_precheck(self):
        upload = self.root / "papers.csv"
        upload.write_text("doi\n10.1000/test\n", encoding="utf-8")
        self.store.create_job(
            "job-1",
            upload.name,
            upload,
            [{"doi": "10.1000/test", "source_title": "An ELISA test", "source_record_id": "WOS:1"}],
            "antigen_antibody_detection",
            "wos",
            "en",
        )
        item = self.store.get_job_with_items("job-1")["items"][0]
        self.assertEqual(item["source_title"], "An ELISA test")
        self.assertEqual(item["status"], "queued")
        self.assertIsNone(item["precheck_status"])
        self.assertEqual(self.store.precheck_items("job-1"), [])
        self.assertNotIn("precheck", {phase["phase_key"] for phase in self.store.get_job_with_items("job-1")["phases"]})

    def test_precheck_uses_cached_canonical_title_and_relevance(self):
        self.store.metadata_cache_set(
            "10.1000/elisa",
            "test",
            "success",
            json.dumps({"title": "An ELISA for porcine antibody detection", "abstract": "A veterinary immunoassay"}),
        )
        result = precheck_paper(
            {"doi": "10.1000/elisa", "source_title": "An ELISA for porcine antibody detection"},
            "antigen_antibody_detection",
            self.store,
        )
        self.assertEqual(result["status"], "accepted")
        self.assertGreaterEqual(result["title_similarity"], 0.99)
        self.assertEqual(result["metadata_status"], "partial")
        self.assertTrue(result["rule_version"])

    def test_only_confirmed_audit_item_can_be_quarantined_and_restored(self):
        pdf_root = self.root / "pdfs"
        source = pdf_root / "vaccine_vector" / "English" / "job" / "paper.pdf"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"%PDF-test")
        self.store.create_audit_job("audit-1", "vaccine_vector")
        self.store.save_audit_item(
            "audit-1",
            {
                "knowledge_base": "vaccine_vector",
                "language": "en",
                "pdf_path": str(source),
                "expected_doi": "10.1000/test",
                "identity_status": "mismatch",
                "relevance_status": "manual_review",
                "audit_status": "manual_review",
                "reason": "test mismatch",
            },
        )
        item = self.store.list_audit_items("audit-1")[0]
        manager = QuarantineManager(self.store, pdf_root, self.root / "quarantine")
        with self.assertRaises(ValueError):
            manager.quarantine(item["id"], "admin")
        self.assertTrue(self.store.review_audit_item(item["id"], "identity_mismatch", "reviewer", "confirmed"))
        result = manager.quarantine(item["id"], "admin")
        self.assertFalse(source.exists())
        self.assertTrue(Path(result["quarantine_path"]).exists())
        manager.restore(result["record_id"], "admin")
        self.assertTrue(source.exists())
        self.store.update_audit_job("audit-1", status="finished")
        with self.assertRaisesRegex(ValueError, "隔离/恢复记录"):
            self.store.delete_audit_job("audit-1")

    def test_identity_filter_keeps_auto_moved_evidence_visible(self):
        pdf_root = self.root / "pdfs"
        source = pdf_root / "vaccine_vector" / "English" / "job" / "wrong.pdf"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"%PDF-test")
        self.store.create_audit_job("audit-mismatch", "vaccine_vector")
        self.store.save_audit_item(
            "audit-mismatch",
            {
                "knowledge_base": "vaccine_vector",
                "language": "en",
                "pdf_path": str(source),
                "expected_doi": "10.1000/requested",
                "identity_status": "mismatch",
                "relevance_status": "manual_review",
                "audit_status": "identity_mismatch",
            },
        )
        item = self.store.list_audit_items("audit-mismatch", status="identity_mismatch")[0]
        manager = QuarantineManager(
            self.store, pdf_root, self.root / "quarantine", self.root / "Identity mismatch"
        )
        manager.quarantine(item["id"], "automatic", allow_identity=True)

        visible = self.store.list_audit_items("audit-mismatch", status="identity_mismatch")
        self.assertEqual(len(visible), 1)
        self.assertEqual(visible[0]["identity_status"], "mismatch")
        self.assertEqual(visible[0]["audit_status"], "quarantined")
        self.assertIn("Identity mismatch", visible[0]["pdf_path"])

    def test_suggested_item_can_be_bulk_quarantined_without_individual_review(self):
        pdf_root = self.root / "pdfs"
        source = pdf_root / "vaccine_vector" / "English" / "job" / "suggested.pdf"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"%PDF-suggested")
        self.store.create_audit_job("audit-suggested", "vaccine_vector")
        self.store.save_audit_item(
            "audit-suggested",
            {
                "knowledge_base": "vaccine_vector",
                "language": "en",
                "pdf_path": str(source),
                "identity_status": "passed",
                "relevance_status": "rejected",
                "audit_status": "suggested_quarantine",
            },
        )
        item = self.store.list_audit_items("audit-suggested")[0]
        manager = QuarantineManager(self.store, pdf_root, self.root / "quarantine")

        with self.assertRaises(ValueError):
            manager.quarantine(item["id"], "admin")
        result = manager.quarantine(item["id"], "admin", allow_suggested=True)

        self.assertFalse(source.exists())
        self.assertTrue(Path(result["quarantine_path"]).exists())
        self.assertEqual(self.store.get_audit_item(item["id"])["audit_status"], "quarantined")
        self.assertEqual(len(self.store.list_quarantine_records()), 1)

    def test_identity_mismatch_moves_to_dedicated_directory_and_restores(self):
        pdf_root = self.root / "pdfs"
        identity_root = self.root / "Identity mismatch"
        source = pdf_root / "vaccine_vector" / "English" / "job" / "mismatch.pdf"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"%PDF-mismatch")
        self.store.create_audit_job("audit-identity", "vaccine_vector")
        self.store.save_audit_item(
            "audit-identity",
            {
                "knowledge_base": "vaccine_vector",
                "language": "en",
                "pdf_path": str(source),
                "identity_status": "mismatch",
                "relevance_status": "manual_review",
                "audit_status": "identity_mismatch",
            },
        )
        item = self.store.list_audit_items("audit-identity")[0]
        manager = QuarantineManager(
            self.store,
            pdf_root,
            self.root / "quarantine",
            identity_root,
        )

        result = manager.quarantine(item["id"], "auto", allow_identity=True)

        moved = Path(result["quarantine_path"])
        self.assertFalse(source.exists())
        self.assertTrue(moved.exists())
        self.assertIn(identity_root.resolve(), moved.resolve().parents)
        self.assertEqual(result["destination"], "identity_mismatch")
        manager.restore(result["record_id"], "reviewer")
        self.assertTrue(source.exists())

    def test_completed_csv_batch_audit_is_scoped_to_its_download_job(self):
        pdf_root = self.root / "pdfs"
        for job_id, doi in (("job-one", "10.1000/one"), ("job-two", "10.1000/two")):
            upload = self.root / f"{job_id}.csv"
            upload.write_text(f"doi\n{doi}\n", encoding="utf-8")
            self.store.create_job(
                job_id,
                upload.name,
                upload,
                [doi],
                "antigen_antibody_detection",
                "wos",
                "en",
            )
            pdf = pdf_root / "antigen_antibody_detection" / "English" / job_id / f"{job_id}.pdf"
            pdf.parent.mkdir(parents=True, exist_ok=True)
            pdf.write_bytes(b"not-a-real-pdf")
            item = self.store.get_job_with_items(job_id)["items"][0]
            self.store.set_item_status(item["id"], "success", pdf)
            self.store.refresh_counts(job_id)
            self.store.set_job_status(job_id, "finished")

        runner = LibraryAuditRunner(self.store, pdf_root, self.root / "quarantine")
        audit_id = runner.start_for_download_job("job-one")
        self._wait_for_audit(audit_id)

        audit = self.store.get_audit_job(audit_id)
        self.assertEqual(audit["mode"], "batch")
        self.assertEqual(audit["paper_job_id"], "job-one")
        self.assertEqual(audit["total"], 1)
        audited_items = self.store.list_audit_items(audit_id)
        self.assertEqual(len(audited_items), 1)
        self.assertIn("job-one", audited_items[0]["pdf_path"])

    def test_manual_review_item_moves_to_check_and_is_traceable(self):
        pdf_root = self.root / "pdfs"
        source = pdf_root / "antigen_antibody_detection" / "English" / "job" / "review.pdf"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"%PDF-review")
        upload = self.root / "review.csv"
        upload.write_text("doi\n10.1000/review\n", encoding="utf-8")
        self.store.create_job(
            "job-review", upload.name, upload, ["10.1000/review"],
            "antigen_antibody_detection", "wos", "en",
        )
        paper_item = self.store.get_job_with_items("job-review")["items"][0]
        self.store.set_item_status(paper_item["id"], "success", source)
        self.store.create_audit_job("audit-check", "antigen_antibody_detection")
        self.store.save_audit_item(
            "audit-check",
            {
                "paper_item_id": paper_item["id"],
                "knowledge_base": "antigen_antibody_detection",
                "language": "en",
                "pdf_path": str(source),
                "identity_status": "passed",
                "relevance_status": "manual_review",
                "audit_status": "manual_review",
            },
        )
        item = self.store.list_audit_items("audit-check")[0]
        manager = CheckManager(self.store, pdf_root, self.root / "check")

        result = manager.move_to_check(item["id"], "admin")

        check_path = Path(result["check_path"])
        self.assertFalse(source.exists())
        self.assertTrue(check_path.exists())
        moved_item = self.store.get_audit_item(item["id"])
        self.assertEqual(moved_item["audit_status"], "checking")
        self.assertEqual(Path(moved_item["pdf_path"]), check_path)
        self.assertEqual(self.store.get_job_with_items("job-review")["items"][0]["status"], "success")
        self.assertEqual(len(self.store.list_check_records()), 1)
        with self.assertRaises(ValueError):
            manager.move_to_check(item["id"], "admin")

    def test_audit_filter_summary_and_record_only_deletion(self):
        pdf_root = self.root / "pdfs"
        antigen_pdf = pdf_root / "antigen.pdf"
        vaccine_pdf = pdf_root / "vaccine.pdf"
        pdf_root.mkdir(parents=True)
        antigen_pdf.write_bytes(b"%PDF-antigen")
        vaccine_pdf.write_bytes(b"%PDF-vaccine")
        self.store.create_audit_job("audit-delete", mode="full")
        self.store.save_audit_item(
            "audit-delete",
            {
                "knowledge_base": "antigen_antibody_detection",
                "pdf_path": str(antigen_pdf),
                "identity_status": "passed",
                "relevance_status": "accepted",
                "audit_status": "passed",
            },
        )
        self.store.save_audit_item(
            "audit-delete",
            {
                "knowledge_base": "vaccine_vector",
                "pdf_path": str(vaccine_pdf),
                "identity_status": "mismatch",
                "relevance_status": "manual_review",
                "audit_status": "manual_review",
            },
        )
        summary = self.store.audit_item_summary("audit-delete", "antigen_antibody_detection")
        self.assertEqual(summary["total"], 1)
        self.assertEqual(summary["relevant"], 1)
        filtered = self.store.list_audit_items("audit-delete", knowledge_base="vaccine_vector")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["knowledge_base"], "vaccine_vector")
        with self.assertRaisesRegex(ValueError, "运行中"):
            self.store.delete_audit_job("audit-delete")
        self.store.update_audit_job("audit-delete", status="finished")
        result = self.store.delete_audit_job("audit-delete")
        self.assertEqual(result["deleted_items"], 2)
        self.assertEqual(result["pdf_deleted"], 0)
        self.assertIsNone(self.store.get_audit_job("audit-delete"))
        self.assertTrue(antigen_pdf.exists())
        self.assertTrue(vaccine_pdf.exists())

    def test_deleted_audit_is_immediately_recreated_as_full_read_only_audit(self):
        pdf_root = self.root / "pdfs"
        pdf_root.mkdir(parents=True)
        self.store.create_audit_job("audit-old", mode="full")
        self.store.update_audit_job("audit-old", status="finished")
        runner = LibraryAuditRunner(self.store, pdf_root, self.root / "quarantine")
        result = runner.delete_and_reaudit("audit-old")
        self.assertIsNone(self.store.get_audit_job("audit-old"))
        self.assertTrue(result["reaudit_id"].startswith("auto_audit_"))
        self._wait_for_audit(result["reaudit_id"])
        replacement = self.store.get_audit_job(result["reaudit_id"])
        self.assertEqual(replacement["mode"], "full")
        self.assertEqual(replacement["status"], "finished")

    def test_paused_download_jobs_do_not_block_incremental_audit(self):
        upload = self.root / "paused.csv"
        upload.write_text("doi\n10.1000/paused\n", encoding="utf-8")
        self.store.create_job("paused-job", upload.name, upload, ["10.1000/paused"])
        self.store.set_job_status("paused-job", "paused", "test pause")
        pdf_root = self.root / "pdfs"
        pdf_root.mkdir(parents=True)
        (pdf_root / "downloaded.pdf").write_bytes(b"%PDF-test")
        runner = LibraryAuditRunner(self.store, pdf_root, self.root / "quarantine")

        with patch.object(runner, "create", return_value="audit-paused") as create:
            self.assertEqual(runner._start_incremental_audit_if_needed(), "audit-paused")
            create.assert_called_once_with(mode="incremental", automatic=True, strategy="metadata_first")

        self.store.set_job_status("paused-job", "queued", "test active")
        with patch.object(runner, "create", return_value="should-not-start") as create:
            self.assertEqual(runner._start_incremental_audit_if_needed(), "")
            create.assert_not_called()

    def test_runner_can_delete_audit_without_creating_replacement(self):
        pdf_root = self.root / "pdfs"
        pdf_root.mkdir(parents=True)
        self.store.create_audit_job("audit-delete-only", mode="full")
        self.store.update_audit_job("audit-delete-only", status="finished")
        runner = LibraryAuditRunner(self.store, pdf_root, self.root / "quarantine")

        result = runner.delete("audit-delete-only")

        self.assertEqual(result["audit_id"], "audit-delete-only")
        self.assertNotIn("reaudit_id", result)
        self.assertIsNone(self.store.get_audit_job("audit-delete-only"))
        self.assertEqual(self.store.list_audit_jobs(), [])

    def test_fulltext_audit_metrics_and_suggested_quarantine_are_persisted(self):
        self.store.create_audit_job("audit-fulltext", "antigen_antibody_detection")
        self.store.save_audit_item(
            "audit-fulltext",
            {
                "pdf_path": str(self.root / "paper.pdf"),
                "knowledge_base": "antigen_antibody_detection",
                "identity_status": "passed",
                "relevance_status": "rejected",
                "relevance_score": 0.0,
                "audit_status": "suggested_quarantine",
                "reason": "全文无核心证据",
                "audit_method": "pdf_fulltext",
                "fulltext_quality": "complete",
                "fulltext_pages": 12,
                "fulltext_scanned_pages": 12,
                "fulltext_extracted_pages": 12,
                "fulltext_characters": 24000,
                "fulltext_coverage": 1.0,
            },
        )
        item = self.store.list_audit_items("audit-fulltext")[0]
        self.assertEqual(item["audit_status"], "suggested_quarantine")
        self.assertEqual(item["fulltext_characters"], 24000)
        summary = self.store.audit_item_summary("audit-fulltext")
        self.assertEqual(summary["suggested_quarantine"], 1)
        self.assertEqual(summary["fulltext_scanned"], 1)
        self.assertEqual(summary["manual_review"], 0)

    def test_legacy_items_without_precheck_status_are_not_counted_as_waiting(self):
        upload = self.root / "legacy.csv"
        upload.write_text("doi\n10.1000/legacy\n", encoding="utf-8")
        self.store.create_job("legacy-job", upload.name, upload, ["10.1000/legacy"])
        with self.store._connect() as conn:
            conn.execute("UPDATE paper_items SET precheck_status = NULL WHERE job_id = 'legacy-job'")
        summary = self.store.precheck_summary()
        self.assertEqual(summary["total"], 0)
        self.assertEqual(summary["pending"], 0)

    def test_retired_precheck_records_are_released_for_download(self):
        upload = self.root / "legacy-precheck.csv"
        upload.write_text("doi\n10.1000/legacy-precheck\n", encoding="utf-8")
        self.store.create_job("legacy-precheck", upload.name, upload, ["10.1000/legacy-precheck"])
        with self.store._connect() as conn:
            conn.execute(
                "UPDATE paper_items SET status = 'review_required', precheck_status = 'manual_review', precheck_reason = 'old rule' WHERE job_id = ?",
                ("legacy-precheck",),
            )
            conn.execute("UPDATE jobs SET status = 'review_required' WHERE id = ?", ("legacy-precheck",))
            self.store._ensure_phase(conn, "legacy-precheck", "precheck", "下载前质量预检", 1, "finished", time.time())

        result = self.store.disable_precheck_and_release_items()

        self.assertEqual(result["released_items"], 1)
        item = self.store.get_job_with_items("legacy-precheck")["items"][0]
        self.assertEqual(item["status"], "queued")
        self.assertIsNone(item["precheck_status"])
        self.assertNotIn("precheck", {phase["phase_key"] for phase in self.store.get_job_with_items("legacy-precheck")["phases"]})

    def test_historical_audit_is_read_only(self):
        pdf_root = self.root / "pdfs"
        source = pdf_root / "antigen_antibody_detection" / "English" / "job" / "broken.pdf"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"not-a-pdf")
        runner = LibraryAuditRunner(self.store, pdf_root, self.root / "quarantine")
        audit_id = runner.create("antigen_antibody_detection")
        deadline = time.time() + 5
        while time.time() < deadline:
            job = self.store.get_audit_job(audit_id)
            if job and job["status"] in {"finished", "error"}:
                break
            time.sleep(0.02)
        self.assertEqual(self.store.get_audit_job(audit_id)["status"], "finished")
        self.assertTrue(source.exists(), "只读审计不得移动或删除 PDF")
        item = self.store.list_audit_items(audit_id)[0]
        self.assertEqual(item["identity_status"], "broken")
        self.assertEqual(item["audit_status"], "manual_review")

    def test_completed_audit_queues_final_metadata_refresh_for_affected_job(self):
        pdf_root = self.root / "pdfs"
        source = pdf_root / "antigen_antibody_detection" / "English" / "job-refresh" / "paper.pdf"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"not-a-pdf")
        upload = self.root / "papers.csv"
        upload.write_text("doi\n10.1000/refresh\n", encoding="utf-8")
        self.store.create_job(
            "job-refresh", upload.name, upload, ["10.1000/refresh"],
            "antigen_antibody_detection", "wos", "en",
        )
        item = self.store.get_job_with_items("job-refresh")["items"][0]
        self.store.set_item_status(item["id"], "success", source)
        refreshed = []
        runner = LibraryAuditRunner(
            self.store,
            pdf_root,
            self.root / "quarantine",
            on_metadata_changed=lambda job_id: refreshed.append(job_id) or True,
        )

        audit_id = runner.create("antigen_antibody_detection")
        self._wait_for_audit(audit_id)
        deadline = time.time() + 1
        while not refreshed and time.time() < deadline:
            time.sleep(0.01)

        self.assertEqual(refreshed, ["job-refresh"])

    def test_incremental_audit_only_rechecks_new_or_changed_pdfs(self):
        pdf_root = self.root / "pdfs"
        source = pdf_root / "vaccine_vector" / "English" / "job" / "paper.pdf"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"not-a-pdf")
        runner = LibraryAuditRunner(self.store, pdf_root, self.root / "quarantine")

        first_id = runner.create(mode="incremental", automatic=True)
        self._wait_for_audit(first_id)
        self.assertEqual(self.store.get_audit_job(first_id)["completed"], 1)
        self.assertFalse(runner._has_incremental_work())

        source.write_bytes(b"changed-not-a-pdf")
        self.assertTrue(runner._has_incremental_work())
        second_id = runner.create(mode="incremental", automatic=True)
        self._wait_for_audit(second_id)
        second = self.store.get_audit_job(second_id)
        self.assertEqual(second["total"], 1)
        self.assertEqual(second["completed"], 1)
        self.assertTrue(source.exists(), "自动增量审计不得移动或删除 PDF")

    def test_full_audit_discovers_pdfs_in_review_and_isolation_roots(self):
        pdf_root = self.root / "pdfs"
        check_root = self.root / "check"
        quarantine_root = self.root / "quarantine"
        identity_root = self.root / "Identity mismatch"
        paths = [
            pdf_root / "vaccine_vector" / "English" / "formal.pdf",
            check_root / "vaccine_vector" / "en" / "review.pdf",
            quarantine_root / "antigen_antibody_detection" / "en" / "quarantined.pdf",
            identity_root / "antigen_antibody_detection" / "en" / "mismatch.pdf",
        ]
        for path in paths:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"%PDF-test")

        runner = LibraryAuditRunner(self.store, pdf_root, quarantine_root)
        for root in (check_root, quarantine_root, identity_root):
            runner.register_pdf_root(root)

        self.assertEqual({path.resolve() for path in runner._pdf_paths()}, {path.resolve() for path in paths})

    def test_issue_only_audit_excludes_formal_pdf_library(self):
        pdf_root = self.root / "pdfs"
        check_root = self.root / "check"
        quarantine_root = self.root / "quarantine"
        identity_root = self.root / "Identity mismatch"
        formal = pdf_root / "vaccine_vector" / "English" / "formal.pdf"
        issues = [
            check_root / "vaccine_vector" / "en" / "review.pdf",
            quarantine_root / "antigen_antibody_detection" / "en" / "quarantined.pdf",
            identity_root / "antigen_antibody_detection" / "en" / "mismatch.pdf",
        ]
        for path in [formal, *issues]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"%PDF-test")

        runner = LibraryAuditRunner(self.store, pdf_root, quarantine_root)
        for root in (check_root, quarantine_root, identity_root):
            runner.register_pdf_root(root)
            runner.register_issue_pdf_root(root)

        self.assertEqual({path.resolve() for path in runner._pdf_paths(issue_only=True)}, {path.resolve() for path in issues})
        audit_id = runner.create(mode="issue_only")
        self._wait_for_audit(audit_id)
        audit = self.store.get_audit_job(audit_id)
        audited_paths = {Path(item["pdf_path"]).resolve() for item in self.store.list_audit_items(audit_id)}
        self.assertEqual(audit["mode"], "issue_only")
        self.assertEqual(audit["total"], len(issues))
        self.assertEqual(audited_paths, {path.resolve() for path in issues})

    def test_reaudit_pass_restores_a_checked_pdf_to_its_original_library_path(self):
        pdf_root = self.root / "pdfs"
        check_root = self.root / "check"
        quarantine_root = self.root / "quarantine"
        original = pdf_root / "vaccine_vector" / "English" / "job" / "paper.pdf"
        original.parent.mkdir(parents=True)
        original.write_bytes(b"%PDF-test")
        upload = self.root / "papers.csv"
        upload.write_text("doi\n10.1000/restored\n", encoding="utf-8")
        self.store.create_job(
            "job-restore", upload.name, upload, ["10.1000/restored"],
            "vaccine_vector", "wos", "en",
        )
        paper_item = self.store.get_job_with_items("job-restore")["items"][0]
        self.store.set_item_status(paper_item["id"], "success", original)
        self.store.create_audit_job("audit-old", "vaccine_vector")
        self.store.save_audit_item(
            "audit-old",
            {
                "paper_item_id": paper_item["id"],
                "knowledge_base": "vaccine_vector",
                "language": "en",
                "pdf_path": str(original),
                "identity_status": "passed",
                "relevance_status": "manual_review",
                "audit_status": "manual_review",
            },
        )
        old_item = self.store.list_audit_items("audit-old")[0]
        check_manager = CheckManager(self.store, pdf_root, check_root)
        moved = check_manager.move_to_check(old_item["id"], "test")
        self.assertFalse(original.exists())

        self.store.create_audit_job("audit-new", "vaccine_vector")
        self.store.save_audit_item(
            "audit-new",
            {
                "paper_item_id": paper_item["id"],
                "knowledge_base": "vaccine_vector",
                "language": "en",
                "pdf_path": moved["check_path"],
                "identity_status": "passed",
                "relevance_status": "accepted",
                "audit_status": "passed",
            },
        )
        new_item = self.store.list_audit_items("audit-new")[0]
        manager = QuarantineManager(self.store, pdf_root, quarantine_root)
        manager.register_pdf_root(check_root)

        result = manager.restore_after_reaudit(new_item["id"], "test")

        self.assertEqual(Path(result["restored_path"]), original)
        self.assertTrue(original.exists())
        self.assertFalse(Path(moved["check_path"]).exists())
        self.assertEqual(self.store.list_check_records()[0]["status"], "restored")
        self.assertEqual(self.store.get_job_with_items("job-restore")["items"][0]["status"], "success")

    def test_backend_restart_recovers_queued_audit(self):
        pdf_root = self.root / "pdfs"
        source = pdf_root / "antigen_antibody_detection" / "English" / "job" / "paper.pdf"
        source.parent.mkdir(parents=True)
        source.write_bytes(b"not-a-pdf")
        self.store.create_audit_job("audit-recover", mode="incremental", automatic=True)

        runner = LibraryAuditRunner(self.store, pdf_root, self.root / "quarantine")
        self.assertEqual(runner.recover_interrupted(), ["audit-recover"])
        self._wait_for_audit("audit-recover")
        self.assertEqual(self.store.get_audit_job("audit-recover")["status"], "finished")
        self.assertTrue(source.exists())

    def test_audit_refuses_to_run_without_pdf_parser(self):
        runner = LibraryAuditRunner(self.store, self.root / "pdfs", self.root / "quarantine")
        with patch("paper_web.audit.pdf_parser_available", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "pypdf"):
                runner.create(mode="incremental", automatic=True)
        self.assertEqual(self.store.list_audit_jobs(), [])

    def test_recovers_doi_from_pipeline_pdf_filename(self):
        path = Path("10.1007_s10535-008-0058-8_799.pdf")
        self.assertEqual(doi_from_pdf_filename(path), "10.1007/s10535-008-0058-8")

    def _wait_for_audit(self, audit_id):
        deadline = time.time() + 5
        while time.time() < deadline:
            job = self.store.get_audit_job(audit_id)
            if job and job["status"] in {"finished", "error"}:
                return
            time.sleep(0.02)
        self.fail(f"audit did not finish: {audit_id}")


if __name__ == "__main__":
    unittest.main()
