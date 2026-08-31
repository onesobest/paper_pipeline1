import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from paper_web.audit import (
    FULLTEXT_CACHE_VERSION,
    LibraryAuditRunner,
    _fulltext_cache_path,
    _read_fulltext_cache,
    _write_fulltext_cache,
)
from paper_web.storage import PaperStore


class AuditPerformanceTests(unittest.TestCase):
    def test_fulltext_cache_round_trip_and_file_change_invalidation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pdf = root / "paper.pdf"
            pdf.write_bytes(b"%PDF-test")
            cache = _fulltext_cache_path(root / "cache", pdf)
            payload = {
                "text": "article body",
                "focus_text": "methods and results",
                "quality": "complete",
                "cache_version": FULLTEXT_CACHE_VERSION,
            }
            _write_fulltext_cache(cache, payload)
            self.assertEqual(_read_fulltext_cache(cache)["text"], "article body")
            pdf.write_bytes(b"%PDF-test-changed")
            self.assertNotEqual(cache, _fulltext_cache_path(root / "cache", pdf))

    def test_fulltext_cache_replaces_invalid_pdf_surrogates(self):
        with tempfile.TemporaryDirectory() as temporary:
            cache = Path(temporary) / "cache.json.gz"
            _write_fulltext_cache(
                cache,
                {
                    "text": "valid\udfc1text",
                    "focus_text": "methods \ud800 results",
                    "quality": "complete",
                },
            )
            restored = _read_fulltext_cache(cache)
            self.assertEqual(restored["text"], "valid\ufffdtext")
            self.assertEqual(restored["focus_text"], "methods \ufffd results")
            restored["text"].encode("utf-8")

    def test_local_excel_metadata_skips_online_metadata_request(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pdf_root = root / "pdfs"
            pdf = pdf_root / "paper.pdf"
            pdf.parent.mkdir(parents=True)
            pdf.write_bytes(b"%PDF-test")
            store = PaperStore(root / "store.sqlite3")
            runner = LibraryAuditRunner(store, pdf_root, root / "quarantine")
            metadata = {
                "title": "A local metadata title",
                "abstract": "Local abstract",
                "keywords": "local keywords",
                "completeness": "complete",
            }
            identity = {"status": "passed", "reason": "ok", "detected_dois": [], "pdf_title": "", "title_similarity": 1.0}
            relevance = {"status": "accepted", "reason": "ok", "score": 1.0}
            with (
                patch("paper_web.audit.validate_pdf", return_value=(True, "")),
                patch("paper_web.audit._pdf_record", return_value={"_pdf_text": "", "_pdf_page_texts": []}),
                patch("paper_web.audit.validate_pdf_identity", return_value=identity),
                patch("paper_web.audit.classify_relevance", return_value=relevance),
                patch("paper_web.audit._online_record", side_effect=AssertionError("online metadata must not be called")),
            ):
                result = runner._audit_one_pdf(
                    pdf,
                    None,
                    "antigen_antibody_detection",
                    "en",
                    "10.1000/local",
                    metadata,
                    "metadata_first",
                )
            self.assertEqual(result["audit_status"], "passed")

    def test_identity_unverified_confirmed_keep_word_passes_to_library(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            pdf_root = root / "pdfs"
            pdf = pdf_root / "paper.pdf"
            pdf.parent.mkdir(parents=True)
            pdf.write_bytes(b"%PDF-test")
            store = PaperStore(root / "store.sqlite3")
            runner = LibraryAuditRunner(store, pdf_root, root / "quarantine")
            identity = {
                "status": "unverified",
                "reason": "PDF 缺少可核验 DOI",
                "detected_dois": [],
                "pdf_title": "",
                "title_similarity": None,
            }
            relevance = {"status": "accepted", "reason": "命中直接主题证据", "score": 0.8}
            with (
                patch("paper_web.audit.validate_pdf", return_value=(True, "")),
                patch(
                    "paper_web.audit._pdf_record",
                    return_value={"_pdf_text": "Protein expression platform", "_pdf_page_texts": []},
                ),
                patch("paper_web.audit.validate_pdf_identity", return_value=identity),
                patch("paper_web.audit.classify_relevance", return_value=relevance),
            ):
                result = runner._audit_one_pdf(
                    pdf,
                    None,
                    "vaccine_vector",
                    "en",
                    "10.1000/example",
                    None,
                    "pdf_full",
                )
            self.assertEqual(result["audit_status"], "passed")
            self.assertEqual(result["relevance_status"], "accepted")
            self.assertIn("正式论文库", result["reason"])


if __name__ == "__main__":
    unittest.main()
