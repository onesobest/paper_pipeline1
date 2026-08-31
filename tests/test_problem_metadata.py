import tempfile
import unittest
import zipfile
from pathlib import Path

from paper_web.problem_metadata import GROUPS, ProblemMetadataExportRunner
from paper_web.storage import PaperStore


class ProblemMetadataExportTests(unittest.TestCase):
    def test_exports_one_workbook_for_each_issue_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            data_dir = Path(temporary) / "data"
            store = PaperStore(data_dir / "paper_pipeline.sqlite3")
            store.create_audit_job("audit-test")
            paths = {
                "check": data_dir / "check" / "review.pdf",
                "quarantine": data_dir / "quarantine" / "isolated.pdf",
                "identity_mismatch": data_dir / "Identity mismatch" / "mismatch.pdf",
            }
            for index, (category, path) in enumerate(paths.items(), start=1):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"%PDF-1.4\nfixture\n")
                store.save_audit_item(
                    "audit-test",
                    {
                        "pdf_path": str(path),
                        "expected_doi": f"10.1000/{category}",
                        "canonical_title": f"{category} title",
                        "audit_status": category,
                        "reason": f"{category} reason",
                        "file_size": path.stat().st_size,
                        "file_mtime_ns": path.stat().st_mtime_ns,
                    },
                )

            runner = ProblemMetadataExportRunner(store, data_dir, data_dir / "exports" / "problem_metadata")
            export_id = "problem_metadata_test"
            store.create_problem_metadata_export(export_id, [key for key, _, _ in GROUPS])
            runner._run(export_id)

            task = store.get_problem_metadata_export(export_id)
            self.assertEqual("finished", task["status"])
            self.assertEqual(3, task["completed"])
            self.assertEqual(3, task["matched"])
            for group in task["groups"]:
                output_path = Path(group["output_path"])
                self.assertEqual("finished", group["status"])
                self.assertTrue(output_path.is_file())
                with zipfile.ZipFile(output_path) as workbook:
                    worksheet = workbook.read("xl/worksheets/sheet1.xml").decode("utf-8")
                self.assertIn("当前 PDF 路径", worksheet)


if __name__ == "__main__":
    unittest.main()
