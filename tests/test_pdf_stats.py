import tempfile
import unittest
from pathlib import Path

from paper_web.pdf_stats import PdfLibraryStats


class PdfLibraryStatsTest(unittest.TestCase):
    def test_counts_only_existing_pdf_files_and_reconciles_manual_deletion(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_root = Path(tmpdir) / "pdfs"
            vaccine = pdf_root / "vaccine_vector" / "English" / "job-a" / "paper.pdf"
            antigen = pdf_root / "antigen_antibody_detection" / "Chinese" / "job-b" / "paper.PDF"
            ignored = pdf_root / "vaccine_vector" / "English" / "job-a" / "notes.txt"
            for path in (vaccine, antigen, ignored):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"content")

            stats = PdfLibraryStats(pdf_root, refresh_seconds=3600)
            first = stats.snapshot()
            self.assertEqual(first["vaccine_vector"], 1)
            self.assertEqual(first["antigen_antibody_detection"], 1)
            self.assertEqual(first["total"], 2)
            self.assertEqual(first["source"], "filesystem")

            vaccine.unlink()
            cached = stats.snapshot()
            self.assertEqual(cached["vaccine_vector"], 1)
            refreshed = stats.snapshot(force=True)
            self.assertEqual(refreshed["vaccine_vector"], 0)
            self.assertEqual(refreshed["total"], 1)

    def test_new_download_is_added_without_full_rescan(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pdf_root = Path(tmpdir) / "pdfs"
            stats = PdfLibraryStats(pdf_root, refresh_seconds=3600)
            self.assertEqual(stats.snapshot()["total"], 0)

            downloaded = pdf_root / "vaccine_vector" / "English" / "job-new" / "new.pdf"
            downloaded.parent.mkdir(parents=True)
            downloaded.write_bytes(b"%PDF-test")
            stats.record_pdf(downloaded)

            current = stats.snapshot()
            self.assertEqual(current["vaccine_vector"], 1)
            self.assertEqual(current["total"], 1)

    def test_registered_custom_download_root_is_counted(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            default_root = root / "default"
            custom_root = root / "custom"
            custom_pdf = custom_root / "antigen_antibody_detection" / "English" / "job" / "paper.pdf"
            custom_pdf.parent.mkdir(parents=True)
            custom_pdf.write_bytes(b"%PDF-test")

            stats = PdfLibraryStats(default_root, refresh_seconds=3600)
            stats.register_root(custom_root)
            snapshot = stats.snapshot()
            self.assertEqual(snapshot["antigen_antibody_detection"], 1)
            self.assertEqual(snapshot["total"], 1)


if __name__ == "__main__":
    unittest.main()
