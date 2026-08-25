import gc
import tempfile
import unittest
from pathlib import Path

from paper_web.directory_import import discover_csv_files, infer_csv_profile, user_path
from paper_web.runner import JobRunner
from paper_web.storage import PaperStore


class DirectoryImportTests(unittest.TestCase):
    def test_discovers_nested_csv_and_infers_both_libraries(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            antigen = root / "antigen_antibody_detection" / "英文" / "papers.CSV"
            vaccine = root / "nested" / "vaccine.csv"
            antigen.parent.mkdir(parents=True)
            vaccine.parent.mkdir(parents=True)
            antigen.write_text("doi\n10.1000/antigen\n", encoding="utf-8")
            vaccine.write_text(
                "doi,knowledge_base,language\n10.1000/vaccine,vaccine_vector,zh\n",
                encoding="utf-8",
            )

            self.assertEqual(discover_csv_files(root), [antigen, vaccine])
            antigen_profile = infer_csv_profile(antigen, root, antigen.read_bytes())
            vaccine_profile = infer_csv_profile(vaccine, root, vaccine.read_bytes())
            self.assertEqual(antigen_profile["knowledge_base"], "antigen_antibody_detection")
            self.assertEqual(antigen_profile["language"], "en")
            self.assertEqual(vaccine_profile["knowledge_base"], "vaccine_vector")
            self.assertEqual(vaccine_profile["language"], "zh")

    def test_custom_output_root_is_persisted_and_used_by_runner(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = PaperStore(root / "data" / "pipeline.sqlite3")
            upload = root / "papers.csv"
            upload.write_text("doi\n10.1000/test\n", encoding="utf-8")
            output_root = root / "custom-pdfs"
            store.create_job(
                "batch-job",
                upload.name,
                upload,
                ["10.1000/test"],
                "vaccine_vector",
                "wos",
                "en",
                "hash-one",
                str(output_root),
                str(upload),
            )

            job = store.get_job("batch-job")
            self.assertEqual(Path(job["output_root"]), output_root)
            self.assertEqual(Path(job["source_csv_path"]), upload)
            runner = JobRunner(store, root / "default-pdfs")
            self.assertEqual(
                runner._output_dir_for_job("batch-job"),
                output_root / "vaccine_vector" / "English" / "batch-job",
            )
            self.assertEqual(store.upload_duplicate_summary("hash-one")["previous_count"], 1)
            del runner, store
            gc.collect()

    def test_user_path_accepts_quoted_directory(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir).resolve()
            self.assertEqual(user_path(f'"{root}"', root.parent), root)

    def test_same_csv_folder_reuses_existing_doi_without_overwriting_pdf(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            store = PaperStore(root / "data" / "pipeline.sqlite3")
            upload = root / "papers.csv"
            upload.write_text("doi\n10.1000/reused\n", encoding="utf-8")
            output_dir = root / "pdfs" / "vaccine_vector" / "English" / "papers"
            output_dir.mkdir(parents=True)
            existing_pdf = output_dir / "10.1000_reused_0.pdf"
            existing_pdf.write_bytes(b"existing PDF must not be overwritten")

            store.create_job(
                "papers-first", upload.name, upload, ["10.1000/reused"],
                "vaccine_vector", "wos", "en", pdf_subdir="papers",
            )
            first_item = store.get_job_with_items("papers-first")["items"][0]
            store.set_item_status(first_item["id"], "success", existing_pdf)

            store.create_job(
                "papers-second", upload.name, upload, ["10.1000/reused", "10.1000/new"],
                "vaccine_vector", "wos", "en", pdf_subdir="papers",
            )
            self.assertEqual(store.reuse_existing_pdfs_for_job("papers-second", output_dir), 1)
            second = store.get_job_with_items("papers-second")
            statuses = {item["doi"]: item["status"] for item in second["items"]}
            self.assertEqual(statuses["10.1000/reused"], "success")
            self.assertEqual(statuses["10.1000/new"], "queued")
            self.assertEqual(existing_pdf.read_bytes(), b"existing PDF must not be overwritten")
            del store
            gc.collect()


if __name__ == "__main__":
    unittest.main()
