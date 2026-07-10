import csv
import tempfile
import unittest
from pathlib import Path

from paper_web.failure_csv import write_failure_csv


class FailureCsvTest(unittest.TestCase):
    def test_writes_failed_doi_links(self):
        report_data = {
            "filename": "uploaded papers.xlsx",
            "items": [
                {
                    "doi": "10.1000/example",
                    "status": "failed",
                    "error_category": "no_pdf_link",
                    "error": "No PDF link",
                },
                {
                    "doi": "https://doi.org/10.2000/example",
                    "status": "broken",
                    "error_category": "pdf_validation_broken",
                    "error": "Broken PDF",
                },
            ],
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            path = write_failure_csv(report_data, Path(tmpdir))
            self.assertEqual(path.name, "\u5931\u8d25-uploaded_papers.csv")

            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))

        self.assertEqual(rows[0]["doi_link"], "https://doi.org/10.1000/example")
        self.assertEqual(rows[1]["doi_link"], "https://doi.org/10.2000/example")
        self.assertEqual(rows[0]["error_category"], "no_pdf_link")


if __name__ == "__main__":
    unittest.main()
