import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

from pypdf import PdfWriter

from paper_web.audit import LibraryAuditRunner
from paper_web.metadata import COLUMNS, MetadataWriter, _write_xlsx, load_metadata_audit_index
from paper_web.storage import PaperStore


class MetadataWriterTest(unittest.TestCase):
    def test_metadata_audit_index_drives_fast_audit_without_opening_pdf(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            metadata_dir = data_dir / "paper_metadata" / "antigen_antibody_detection" / "English"
            workbook = metadata_dir / "paper_metadata_job.xlsx"
            _write_xlsx(
                workbook,
                [[
                    "An ELISA for porcine antibody detection",
                    "Test Author",
                    "2025",
                    "Veterinary Journal",
                    "10.1000/elisa",
                    "WOS",
                    "https://doi.org/10.1000/elisa",
                    "A veterinary immunoassay for serological diagnosis.",
                    "ELISA; antibody detection",
                    "",
                    "",
                ]],
            )
            index, stats = load_metadata_audit_index(data_dir / "paper_metadata")
            record = index[("antigen_antibody_detection", "10.1000/elisa")]
            self.assertEqual(record["completeness"], "complete")
            self.assertEqual(stats["workbooks"], 1)
            self.assertEqual(stats["with_abstract"], 1)

            pdf_root = data_dir / "pdfs"
            pdf_path = (
                pdf_root
                / "antigen_antibody_detection"
                / "English"
                / "job"
                / "10.1000_elisa_1.pdf"
            )
            pdf_path.parent.mkdir(parents=True)
            pdf_path.write_bytes(b"metadata fast path must not read this file")
            runner = LibraryAuditRunner(object(), pdf_root, data_dir / "quarantine", data_dir / "paper_metadata")
            with mock.patch("paper_web.audit.validate_pdf", side_effect=AssertionError("不应读取 PDF")):
                result = runner._audit_one(pdf_path, None, "metadata_first", index)
            self.assertEqual(result["audit_method"], "metadata_excel")
            self.assertEqual(result["identity_status"], "not_checked")
            self.assertEqual(result["relevance_status"], "accepted")
            self.assertEqual(result["file_sha256"], "")

    def test_generates_exact_columns_for_only_valid_success_pdfs_and_resumes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            data_dir = Path(tmpdir)
            upload = data_dir / "uploads" / "antigen_antibody_detection_WOS_英文_20260708_1.csv"
            upload.parent.mkdir(parents=True)
            upload.write_text(
                "doi,doi_url,title,year\n"
                "10.1000/example,https://publisher.example/article,CSV中的论文标题,2024\n"
                "10.1000/failed,https://publisher.example/failed,失败论文,2023\n",
                encoding="utf-8-sig",
            )

            store = PaperStore(data_dir / "paper_pipeline.sqlite3")
            store.create_job(
                "antigen_antibody_detection_WOS_英文_20260708_1",
                upload.name,
                upload,
                ["10.1000/example", "10.1000/failed"],
                "antigen_antibody_detection",
                "wos",
                "en",
            )
            items = store.get_job_with_items("antigen_antibody_detection_WOS_英文_20260708_1")["items"]
            pdf_path = data_dir / "pdfs" / "example.pdf"
            pdf_path.parent.mkdir(parents=True)
            _write_pdf(pdf_path)
            store.set_item_status(items[0]["id"], "success", pdf_path)
            store.set_item_status(items[1]["id"], "failed", error="download failed")
            store.refresh_counts("antigen_antibody_detection_WOS_英文_20260708_1")
            store.finish_job_if_complete("antigen_antibody_detection_WOS_英文_20260708_1")

            online = {
                "title": "Crossref title",
                "authors": "Smith John; Wang Li",
                "year": "2024",
                "container": "Journal of Tests",
                "abstract": "A compact abstract.",
                "keywords": "antigen; assay",
                "url": "https://doi.org/10.1000/example",
                "volume": "12",
                "issue": "3",
                "pages": "10-20",
                "type": "journal-article",
            }
            writer = MetadataWriter(store, data_dir / "paper_metadata", data_dir / "pdfs")
            with mock.patch("paper_web.metadata._online_record", return_value=online):
                pending_result = writer.generate("antigen_antibody_detection_WOS_英文_20260708_1")

            self.assertEqual(pending_result["rows"], 0)
            self.assertEqual(pending_result["audit_rows"], 1)
            self.assertFalse(Path(data_dir / "paper_metadata").joinpath(
                "antigen_antibody_detection", "English",
                "paper_metadata_antigen_antibody_detection_WOS_英文_20260708_1.xlsx",
            ).exists())
            self.assertTrue(Path(pending_result["audit_output_path"]).is_file())

            store.create_audit_job("audit-final", "antigen_antibody_detection")
            store.save_audit_item(
                "audit-final",
                {
                    "paper_item_id": items[0]["id"],
                    "knowledge_base": "antigen_antibody_detection",
                    "language": "en",
                    "pdf_path": str(pdf_path),
                    "expected_doi": "10.1000/example",
                    "identity_status": "passed",
                    "relevance_status": "accepted",
                    "audit_status": "passed",
                },
            )
            result = writer.generate("antigen_antibody_detection_WOS_英文_20260708_1")

            output = Path(result["output_path"])
            self.assertTrue(output.is_file())
            self.assertEqual(
                output.name,
                "paper_metadata_antigen_antibody_detection_WOS_英文_20260708_1.xlsx",
            )
            self.assertEqual(output.parent.name, "English")
            rows = _read_inline_xlsx(output)
            self.assertEqual(rows[0], COLUMNS)
            self.assertEqual(len(rows), 2)
            self.assertEqual(len(rows[1]), 11)
            self.assertEqual(rows[1][0], "CSV中的论文标题")
            self.assertEqual(rows[1][5], "WOS")
            self.assertEqual(rows[1][6], "https://publisher.example/article")
            self.assertEqual(rows[1][7], "A compact abstract.")
            self.assertIn("https://doi.org/10.1000/example", rows[1][9])
            self.assertIn("DOI:10.1000/example", rows[1][10])
            self.assertNotIn("10.1000/failed", "\n".join("\t".join(row) for row in rows))
            self.assertFalse(writer.needs_generation(store.get_job("antigen_antibody_detection_WOS_英文_20260708_1")))
            with zipfile.ZipFile(output) as archive:
                styles = archive.read("xl/styles.xml").decode("utf-8")
            self.assertIn('<fills count="3">', styles)
            self.assertIn('<patternFill patternType="gray125"/>', styles)
            self.assertIn('fillId="2"', styles)

            counts = store.library_success_counts()
            self.assertEqual(counts["antigen_antibody_detection"], 1)
            overview = store.list_metadata_overview()
            self.assertEqual(len(overview), 1)
            self.assertEqual(overview[0]["filename"], upload.name)
            self.assertEqual(overview[0]["success_pdf_count"], 1)
            self.assertEqual(overview[0]["metadata_status"], "finished")
            self.assertEqual(overview[0]["metadata_completed"], 1)
            self.assertEqual(overview[0]["metadata_success"], 1)
            self.assertTrue(overview[0]["metadata_finished_at"])

            output.unlink()
            self.assertTrue(writer.needs_generation(store.get_job("antigen_antibody_detection_WOS_英文_20260708_1")))
            with mock.patch("paper_web.metadata._metadata_row", side_effect=AssertionError("不应重复解析")):
                resumed = writer.generate("antigen_antibody_detection_WOS_英文_20260708_1")
            self.assertEqual(resumed["rows"], 1)

            output.unlink()
            with mock.patch.object(writer, "enqueue", return_value=True) as enqueue:
                self.assertEqual(writer.enqueue_historical_backfill(), 1)
            enqueue.assert_called_once_with("antigen_antibody_detection_WOS_英文_20260708_1")

            pdf_path.unlink()
            with mock.patch.object(writer, "enqueue", return_value=True) as enqueue:
                self.assertEqual(writer.enqueue_historical_backfill(), 1)
            enqueue.assert_called_once_with("antigen_antibody_detection_WOS_英文_20260708_1")

    def test_final_metadata_requires_latest_eligible_audit_and_existing_pdf(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            upload = root / "uploads" / "papers.csv"
            upload.parent.mkdir(parents=True)
            upload.write_text("doi,title\n10.1000/keep,ELISA test\n", encoding="utf-8")
            store = PaperStore(root / "paper_pipeline.sqlite3")
            store.create_job(
                "job-final",
                upload.name,
                upload,
                ["10.1000/keep"],
                "antigen_antibody_detection",
                "wos",
                "en",
            )
            item = store.get_job_with_items("job-final")["items"][0]
            pdf_path = root / "pdfs" / "keep.pdf"
            pdf_path.parent.mkdir(parents=True)
            _write_pdf(pdf_path)
            store.set_item_status(item["id"], "success", pdf_path)
            store.refresh_counts("job-final")
            store.finish_job_if_complete("job-final")
            writer = MetadataWriter(store, root / "paper_metadata", root / "pdfs", root / "audit_metadata")

            with mock.patch("paper_web.metadata._online_record", return_value={"title": "ELISA test"}):
                first = writer.generate("job-final")
            self.assertEqual(first["audit_rows"], 1)
            self.assertEqual(first["rows"], 0)

            store.create_audit_job("audit-1", "antigen_antibody_detection")
            store.save_audit_item("audit-1", {
                "paper_item_id": item["id"], "pdf_path": str(pdf_path),
                "identity_status": "passed", "relevance_status": "manual_review",
                "audit_status": "manual_review",
            })
            self.assertEqual(writer.generate("job-final")["rows"], 0)
            audit_item = store.list_audit_items("audit-1")[0]
            self.assertTrue(store.review_audit_item(audit_item["id"], "relevant", "reviewer"))
            self.assertEqual(writer.generate("job-final")["rows"], 1)

            store.create_audit_job("audit-2", "antigen_antibody_detection")
            store.save_audit_item("audit-2", {
                "paper_item_id": item["id"], "pdf_path": str(pdf_path),
                "identity_status": "mismatch", "relevance_status": "accepted",
                "audit_status": "identity_mismatch",
            })
            final = writer.generate("job-final")
            self.assertEqual(final["rows"], 0)
            self.assertFalse((root / "paper_metadata" / "antigen_antibody_detection" / "English" / "paper_metadata_papers.xlsx").exists())


def _write_pdf(path: Path) -> None:
    writer = PdfWriter()
    for _ in range(3):
        writer.add_blank_page(width=612, height=792)
    writer.add_metadata({"/Title": "PDF title", "/Author": "PDF author", "/Subject": "x" * 2500})
    with path.open("wb") as handle:
        writer.write(handle)


def _read_inline_xlsx(path: Path):
    with zipfile.ZipFile(path) as archive:
        root = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
    namespace = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rows = []
    for row in root.findall(".//x:sheetData/x:row", namespace):
        rows.append(["".join(node.text or "" for node in cell.findall(".//x:t", namespace)) for cell in row])
    return rows


if __name__ == "__main__":
    unittest.main()
