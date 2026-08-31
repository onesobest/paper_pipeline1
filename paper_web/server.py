import cgi
import csv
import hashlib
import io
import json
import mimetypes
import os
import posixpath
import re
import urllib.parse
import zipfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .doi_parser import DoiParseError, parse_papers_from_upload
from .directory_import import discover_csv_files, infer_csv_profile, user_path
from .exporter import ExportManager
from .library_profile import (
    DEFAULT_KNOWLEDGE_BASE,
    DEFAULT_LANGUAGE,
    DEFAULT_SOURCE,
    KNOWLEDGE_BASE_DIRS,
    LANGUAGE_DIRS,
    SOURCE_DIRS,
    categorized_pdf_dir,
    pdf_subdir_for_job,
    ensure_pdf_library_dirs,
    ensure_metadata_library_dirs,
)
from .metadata import metadata_output_path
from .pdf_stats import PdfLibraryStats
from .runner import JobRunner
from .storage import PaperStore
from .text_safety import sanitize_unicode
from .audit import CheckManager, LibraryAuditRunner, QuarantineManager
from .identity_repair import IdentityRepairRunner
from .identity_reverify import IdentityReverifyRunner
from .problem_metadata import ProblemMetadataExportRunner


ROOT = Path(__file__).resolve().parent.parent
APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("PAPER_PIPELINE_DATA_DIR", ROOT / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
IMPORT_DIR = DATA_DIR / "imports"
PDF_DIR = DATA_DIR / "pdfs"
PAPER_METADATA_DIR = DATA_DIR / "paper_metadata"
AUDIT_METADATA_DIR = DATA_DIR / "audit_metadata"
EXPORT_DIR = DATA_DIR / "exports"
PROBLEM_METADATA_EXPORT_DIR = EXPORT_DIR / "problem_metadata"
FAILURE_REPORT_DIR = DATA_DIR / "failure_details"
FAILURE_CSV_DIR = DATA_DIR / "failure_csv"
QUARANTINE_DIR = DATA_DIR / "quarantine"
CHECK_DIR = DATA_DIR / "check"
IDENTITY_MISMATCH_DIR = DATA_DIR / "Identity mismatch"
DB_PATH = Path(os.environ.get("PAPER_PIPELINE_DB_PATH", DATA_DIR / "paper_pipeline.sqlite3"))

KNOWLEDGE_BASES = set(KNOWLEDGE_BASE_DIRS)
SOURCES = set(SOURCE_DIRS)
LANGUAGES = set(LANGUAGE_DIRS)
UPLOAD_PROFILE_PATTERN = re.compile(
    r"^(?P<knowledge_base>vaccine_vector|antigen_antibody_detection)_(?P<source>CNKI|WOS)_(?P<language>中文|英文)_\d{8}_\d+$",
    re.IGNORECASE,
)
LANGUAGE_NAME_TO_KEY = {"中文": "zh", "英文": "en"}

store = PaperStore(DB_PATH)
pdf_library_stats = PdfLibraryStats(PDF_DIR)
runner = JobRunner(
    store,
    PDF_DIR,
    FAILURE_REPORT_DIR,
    FAILURE_CSV_DIR,
    metadata_dir=PAPER_METADATA_DIR,
    pdf_stats=pdf_library_stats,
    audit_metadata_dir=AUDIT_METADATA_DIR,
)
exporter = ExportManager(store, PDF_DIR, EXPORT_DIR)
audit_runner = LibraryAuditRunner(
    store,
    PDF_DIR,
    QUARANTINE_DIR,
    PAPER_METADATA_DIR,
    on_metadata_changed=runner.enqueue_metadata,
)
quarantine_manager = QuarantineManager(
    store,
    PDF_DIR,
    QUARANTINE_DIR,
    IDENTITY_MISMATCH_DIR,
)
check_manager = CheckManager(store, PDF_DIR, CHECK_DIR)
identity_repair_runner = IdentityRepairRunner(
    store,
    quarantine_manager,
    CHECK_DIR,
    on_repaired=audit_runner.start_for_download_job,
)
identity_reverify_runner = IdentityReverifyRunner(
    store,
    quarantine_manager,
    PAPER_METADATA_DIR,
    on_confirmed_mismatch=identity_repair_runner.enqueue,
)
problem_metadata_runner = ProblemMetadataExportRunner(store, DATA_DIR, PROBLEM_METADATA_EXPORT_DIR)

# A full historical audit must include PDFs moved by an earlier rule version.
# These roots are also allowed as safe sources when reclassification moves a
# PDF between the formal library, review area, and the two isolation areas.
for _historical_pdf_root in (CHECK_DIR, QUARANTINE_DIR, IDENTITY_MISMATCH_DIR):
    audit_runner.register_pdf_root(_historical_pdf_root)
    audit_runner.register_issue_pdf_root(_historical_pdf_root)
    quarantine_manager.register_pdf_root(_historical_pdf_root)
    check_manager.register_pdf_root(_historical_pdf_root)


def auto_organize_audit_results(audit_id: str) -> None:
    """Move all actionable audit results without permanently deleting PDFs."""
    actions = (
        ("suggested_quarantine", "quarantine"),
        ("manual_review", "check"),
        ("identity_mismatch", "identity"),
    )
    moved = {"quarantine": 0, "check": 0, "identity": 0}
    already_in_destination = {"quarantine": 0, "check": 0, "identity": 0}
    restored_to_library = 0
    failures = []
    for item in store.list_audit_items(audit_id, status="passed", limit=100000):
        source = Path(item["pdf_path"])
        if not (check_manager.contains_check_path(source) or quarantine_manager.contains_stored_path(source)):
            continue
        try:
            quarantine_manager.restore_after_reaudit(int(item["id"]), "全库重新审核自动恢复")
            restored_to_library += 1
        except Exception as exc:
            failures.append(f"{item.get('id')}: {sanitize_unicode(str(exc))}")
    for source_status, action in actions:
        for item in store.list_audit_items(audit_id, status=source_status, limit=100000):
            try:
                source = Path(item["pdf_path"])
                # A full historical audit scans the three problem folders too.
                # Avoid nesting a file under a new audit ID when it is already
                # in the folder that matches its fresh classification.
                if (
                    (action == "check" and check_manager.contains_check_path(source))
                    or (action == "quarantine" and quarantine_manager.contains_quarantine_path(source))
                    or (action == "identity" and quarantine_manager.contains_identity_mismatch_path(source))
                ):
                    already_in_destination[action] += 1
                    continue
                if action == "check":
                    check_manager.move_to_check(int(item["id"]), "后端自动分流")
                else:
                    quarantine_manager.quarantine(
                        int(item["id"]),
                        "后端自动分流",
                        allow_suggested=action == "quarantine",
                        allow_identity=action == "identity",
                    )
                moved[action] += 1
            except Exception as exc:
                failures.append(f"{item.get('id')}: {sanitize_unicode(str(exc))}")
    audit = store.get_audit_job(audit_id) or {}
    message = str(audit.get("message") or "")
    distribution = (
        f"自动分流：待人工复核 {moved['check']} 篇 → data/check；"
        f"建议隔离 {moved['quarantine']} 篇 → data/quarantine；"
        f"疑似身份不匹配 {moved['identity']} 篇 → data/Identity mismatch；"
        f"原位置已正确：复核区 {already_in_destination['check']} 篇、"
        f"隔离区 {already_in_destination['quarantine']} 篇、"
        f"身份不匹配区 {already_in_destination['identity']} 篇；"
        f"重新审核通过并恢复正式库 {restored_to_library} 篇；"
        "只移动文件，不永久删除PDF"
    )
    if failures:
        distribution += f"；失败 {len(failures)} 篇（可使用页面批量按钮重试）"
    store.update_audit_job(audit_id, message=f"{message}；{distribution}")
    # Do not automatically redownload every initial mismatch.  Historical PDF
    # title extraction can be unreliable; the dedicated identity reverify
    # operation first separates real DOI-B evidence from weak evidence.


audit_runner.set_audit_finished_callback(auto_organize_audit_results)
runner.set_job_completed_callback(audit_runner.start_for_download_job)
for _registered_output_root in store.job_output_roots():
    pdf_library_stats.register_root(Path(_registered_output_root))
    audit_runner.register_pdf_root(Path(_registered_output_root))
    quarantine_manager.register_pdf_root(Path(_registered_output_root))
    check_manager.register_pdf_root(Path(_registered_output_root))


def create_handler():
    class PaperPipelineHandler(BaseHTTPRequestHandler):
        server_version = "PaperPipeline/0.1"

        def do_GET(self):
            parsed_url = urllib.parse.urlparse(self.path)
            path = parsed_url.path
            query = urllib.parse.parse_qs(parsed_url.query)
            if path == "/":
                return self._serve_file(APP_DIR / "static" / "index.html", "text/html; charset=utf-8")
            if path.startswith("/static/"):
                relative = path.removeprefix("/static/")
                return self._serve_static(relative)
            if path == "/api/jobs":
                return self._json(
                    {
                        "jobs": [job_payload(job) for job in store.list_jobs()],
                        "download_activity": store.download_activity_summary(),
                    }
                )
            if path == "/api/directory-imports/config":
                return self._json({"default_download_root": str(PDF_DIR.resolve())})
            if path == "/api/library-stats":
                return self._handle_library_stats()
            if path == "/api/ocr/status":
                force = (query.get("force") or ["0"])[0] == "1"
                return self._json(audit_runner.ocr_status(force=force))
            if path == "/api/prechecks/items":
                status = (query.get("status") or [""])[0]
                limit = int((query.get("limit") or ["500"])[0])
                return self._json({"items": store.list_precheck_items(status, limit)})
            if path == "/api/prechecks/summary":
                return self._json(store.precheck_summary())
            if path == "/api/prechecks/report.csv":
                return self._handle_precheck_report()
            if path == "/api/audits":
                return self._json({"items": store.list_audit_jobs()})
            if path == "/api/quarantine":
                return self._json({"items": store.list_quarantine_records()})
            if path.startswith("/api/quarantine/") and path.endswith("/pdf"):
                return self._handle_quarantine_pdf(path)
            if path == "/api/check":
                return self._json({"items": store.list_check_records()})
            if path.startswith("/api/audits/items/") and path.endswith("/pdf"):
                return self._handle_audit_pdf(path)
            if path.startswith("/api/audits/") and path.endswith("/report.csv"):
                knowledge_base = (query.get("knowledge_base") or [""])[0]
                return self._handle_audit_report(path, knowledge_base)
            if path.startswith("/api/audits/") and path.endswith("/summary"):
                knowledge_base = (query.get("knowledge_base") or [""])[0]
                return self._handle_audit_summary(path, knowledge_base)
            if path.startswith("/api/audits/") and path.endswith("/items"):
                status = (query.get("status") or [""])[0]
                knowledge_base = (query.get("knowledge_base") or [""])[0]
                limit = int((query.get("limit") or ["500"])[0])
                offset = int((query.get("offset") or ["0"])[0])
                return self._handle_audit_items(path, status, limit, offset, knowledge_base)
            if path == "/api/metadata":
                return self._handle_metadata_list()
            if path.startswith("/api/metadata/") and path.endswith("/download"):
                return self._handle_metadata_download(path)
            if path == "/api/problem-metadata/exports/latest":
                return self._json({"item": store.latest_problem_metadata_export()})
            if path.startswith("/api/problem-metadata/exports/") and "/download/" in path:
                return self._handle_problem_metadata_download(path)
            if path.startswith("/api/problem-metadata/exports/"):
                return self._handle_problem_metadata_export(path)
            if path.startswith("/api/exports/"):
                return self._handle_export_download(path)
            if path.startswith("/api/jobs/") and path.endswith("/export/success"):
                return self._handle_export_status(path)
            if path.startswith("/api/jobs/"):
                return self._handle_get_job(path)
            if path.startswith("/api/pdfs/"):
                return self._handle_pdf(path)
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path
            if path == "/api/uploads/check":
                return self._handle_check_upload()
            if path == "/api/jobs":
                return self._handle_create_job()
            if path == "/api/directory-imports":
                return self._handle_directory_import()
            if path == "/api/directory-imports/upload":
                return self._handle_uploaded_directory_import()
            if path.startswith("/api/prechecks/items/") and path.endswith("/review"):
                return self._handle_precheck_review(path)
            if path == "/api/audits":
                return self._handle_create_audit()
            if path.startswith("/api/audits/items/") and path.endswith("/review"):
                return self._handle_audit_review(path)
            if path.startswith("/api/audits/items/") and path.endswith("/quarantine"):
                return self._handle_quarantine(path)
            if path.startswith("/api/audits/") and path.endswith("/bulk-quarantine"):
                return self._handle_bulk_audit_action(path, "quarantine")
            if path.startswith("/api/audits/") and path.endswith("/bulk-check"):
                return self._handle_bulk_audit_action(path, "check")
            if path.startswith("/api/audits/") and path.endswith("/bulk-identity"):
                return self._handle_bulk_audit_action(path, "identity")
            if path.startswith("/api/audits/") and path.endswith("/identity-repair"):
                return self._handle_identity_repair(path)
            if path.startswith("/api/audits/") and path.endswith("/identity-reverify"):
                return self._handle_identity_reverify(path)
            if path.startswith("/api/audits/") and path.endswith("/delete-and-reaudit"):
                return self._handle_delete_and_reaudit(path)
            if path.startswith("/api/audits/") and path.endswith("/pause"):
                return self._handle_audit_pause(path)
            if path.startswith("/api/audits/") and path.endswith("/resume"):
                return self._handle_audit_resume(path)
            if path.startswith("/api/quarantine/") and path.endswith("/restore"):
                return self._handle_restore(path)
            if path.startswith("/api/metadata/") and path.endswith("/generate"):
                return self._handle_generate_metadata(path)
            if path == "/api/problem-metadata/exports":
                return self._handle_start_problem_metadata_export()
            if path.startswith("/api/jobs/") and path.endswith("/export/success"):
                return self._handle_start_export(path)
            if path.startswith("/api/jobs/") and path.endswith("/pause"):
                return self._handle_pause_job(path)
            if path.startswith("/api/jobs/") and path.endswith("/resume"):
                return self._handle_resume_job(path)
            if path.startswith("/api/jobs/") and "/retry/" in path:
                return self._handle_retry_channel(path)
            if path.startswith("/api/jobs/") and path.endswith("/retry"):
                return self._handle_retry_job(path)
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def do_DELETE(self):
            path = urllib.parse.urlparse(self.path).path
            if path.startswith("/api/audits/") and len(path.strip("/").split("/")) == 3:
                return self._handle_delete_audit(path)
            return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)

        def log_message(self, format, *args):
            print("[%s] %s" % (self.log_date_time_string(), format % args))

        def _handle_check_upload(self):
            upload = self._read_upload()
            if "error" in upload:
                return self._json({"error": upload["error"]}, upload.get("status", HTTPStatus.BAD_REQUEST))

            summary = store.upload_duplicate_summary(upload["upload_hash"])
            return self._json(
                {
                    "filename": upload["filename"],
                    "total": len(upload["dois"]),
                    "knowledge_base": upload["knowledge_base"],
                    "source": upload["source"],
                    "language": upload["language"],
                    "upload_count": summary["upload_count"],
                    "previous_count": summary["previous_count"],
                    "duplicate_upload": summary["duplicate_upload"],
                    "matches": [job_payload(match) for match in summary["matches"]],
                }
            )

        def _handle_create_job(self):
            upload = self._read_upload()
            if "error" in upload:
                return self._json({"error": upload["error"]}, upload.get("status", HTTPStatus.BAD_REQUEST))

            filename = upload["filename"]
            profile = upload["profile"]
            knowledge_base = upload["knowledge_base"]
            source = upload["source"]
            language = upload["language"]
            content = upload["content"]
            upload_hash = upload["upload_hash"]
            papers = upload["papers"]

            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            job_id = unique_job_id(profile["job_id"])
            upload_path = UPLOAD_DIR / f"{job_id}{Path(filename).suffix}"
            upload_path.write_bytes(content)

            pdf_subdir = profile["job_id"]
            store.create_job(
                job_id, filename, upload_path, papers, knowledge_base, source, language, upload_hash,
                pdf_subdir=pdf_subdir,
            )
            reused_existing = store.reuse_existing_pdfs_for_job(
                job_id,
                categorized_pdf_dir(PDF_DIR, knowledge_base, language, pdf_subdir),
            )
            runner.enqueue(job_id)
            job = store.get_job(job_id) or {}
            return self._json(
                {
                    "job_id": job_id,
                    "total": len(papers),
                    "knowledge_base": knowledge_base,
                    "source": source,
                    "language": language,
                    "upload_count": job.get("upload_count", 1),
                    "duplicate_upload": bool(job.get("duplicate_upload", 0)),
                    "reused_existing": reused_existing,
                    "pdf_output_path": pdf_output_path_for_job(
                        {
                            "id": job_id,
                            "knowledge_base": knowledge_base,
                            "language": language,
                            "pdf_subdir": pdf_subdir,
                        }
                    ),
                },
                HTTPStatus.CREATED,
            )

        def _handle_directory_import(self):
            payload = self._read_json_body()
            try:
                csv_root = user_path(payload.get("csv_directory"), ROOT)
                download_root = user_path(payload.get("download_root") or PDF_DIR, ROOT)
            except (OSError, ValueError) as exc:
                return self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

            if not csv_root.is_dir():
                return self._json({"error": f"CSV 目录不存在或不是文件夹：{csv_root}"}, HTTPStatus.BAD_REQUEST)
            try:
                download_root.mkdir(parents=True, exist_ok=True)
                pdf_library_stats.register_root(download_root)
                audit_runner.register_pdf_root(download_root)
                quarantine_manager.register_pdf_root(download_root)
                check_manager.register_pdf_root(download_root)
                for knowledge_base in KNOWLEDGE_BASES:
                    for language_dir in LANGUAGE_DIRS.values():
                        (download_root / knowledge_base / language_dir).mkdir(parents=True, exist_ok=True)
                csv_files = discover_csv_files(csv_root)
            except OSError as exc:
                return self._json({"error": f"无法读取或创建目录：{exc}"}, HTTPStatus.BAD_REQUEST)

            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            imported_jobs = []
            details = []
            counts = {
                "found": len(csv_files),
                "imported": 0,
                "previously_processed": 0,
                "unclassified": 0,
                "invalid": 0,
                "doi_total": 0,
                "vaccine_vector": 0,
                "antigen_antibody_detection": 0,
            }

            for csv_path in csv_files:
                relative_path = str(csv_path.relative_to(csv_root))
                try:
                    content = csv_path.read_bytes()
                    upload_hash = hashlib.sha256(content).hexdigest()
                    duplicate = store.upload_duplicate_summary(upload_hash)
                    if duplicate["previous_count"]:
                        counts["previously_processed"] += 1
                        details.append({"path": relative_path, "status": "previously_processed", "message": "数据库中已有相同内容的 CSV"})
                        continue

                    papers = parse_papers_from_upload(csv_path.name, content)
                    profile = infer_csv_profile(csv_path, csv_root, content)
                    knowledge_base = profile["knowledge_base"]
                    if knowledge_base not in KNOWLEDGE_BASES:
                        counts["unclassified"] += 1
                        details.append({"path": relative_path, "status": "unclassified", "message": "无法识别属于疫苗载体还是抗原抗体检测"})
                        continue

                    job_id = unique_job_id(f"{csv_path.stem}_{upload_hash[:8]}")
                    upload_path = UPLOAD_DIR / f"{job_id}.csv"
                    upload_path.write_bytes(content)
                    store.create_job(
                        job_id,
                        csv_path.name,
                        upload_path,
                        papers,
                        knowledge_base,
                        profile["source"],
                        profile["language"],
                        upload_hash,
                        str(download_root),
                        str(csv_path),
                        safe_job_id(csv_path.stem),
                    )
                    reused_existing = store.reuse_existing_pdfs_for_job(
                        job_id,
                        categorized_pdf_dir(
                            download_root, knowledge_base, profile["language"], safe_job_id(csv_path.stem)
                        ),
                    )
                    imported_jobs.append(job_id)
                    counts["imported"] += 1
                    counts["doi_total"] += len(papers)
                    counts[knowledge_base] += len(papers)
                    details.append(
                        {
                            "path": relative_path,
                            "status": "imported",
                            "job_id": job_id,
                            "knowledge_base": knowledge_base,
                            "language": profile["language"],
                            "doi_count": len(papers),
                            "reused_existing": reused_existing,
                        }
                    )
                except (DoiParseError, OSError, ValueError) as exc:
                    counts["invalid"] += 1
                    details.append({"path": relative_path, "status": "invalid", "message": str(exc)})

            runner.enqueue_batch(imported_jobs)
            return self._json(
                {
                    "csv_directory": str(csv_root),
                    "download_root": str(download_root),
                    "counts": counts,
                    "job_ids": imported_jobs,
                    "details": details[:500],
                    "details_truncated": len(details) > 500,
                },
                HTTPStatus.CREATED if imported_jobs else HTTPStatus.OK,
            )

        def _handle_uploaded_directory_import(self):
            """Accept a browser-selected CSV folder or ZIP, then scan it server-side."""
            try:
                form = self._read_multipart_form()
                download_root = user_path(_form_value(form, "download_root") or PDF_DIR, ROOT)
                imported_root, upload_kind, received_files = _save_uploaded_csv_bundle(form)
                result = create_jobs_from_csv_root(imported_root, download_root)
                result.update(
                    {
                        "upload_kind": upload_kind,
                        "received_files": received_files,
                        "server_import_directory": str(imported_root),
                    }
                )
            except (OSError, ValueError, zipfile.BadZipFile) as exc:
                return self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            return self._json(result, HTTPStatus.CREATED if result["job_ids"] else HTTPStatus.OK)

        def _read_multipart_form(self) -> cgi.FieldStorage:
            ctype, pdict = cgi.parse_header(self.headers.get("content-type", ""))
            if ctype != "multipart/form-data":
                raise ValueError("Please use multipart/form-data to upload files")
            if not pdict.get("boundary"):
                raise ValueError("Missing multipart boundary")
            pdict["boundary"] = bytes(pdict["boundary"], "utf-8")
            pdict["CONTENT-LENGTH"] = int(self.headers.get("content-length", 0))
            return cgi.FieldStorage(
                fp=self.rfile,
                headers=self.headers,
                environ={
                    "REQUEST_METHOD": "POST",
                    "CONTENT_TYPE": self.headers.get("content-type"),
                },
            )

        def _read_upload(self):
            ctype, pdict = cgi.parse_header(self.headers.get("content-type", ""))
            if ctype != "multipart/form-data":
                return {"error": "请使用 multipart/form-data 上传文件", "status": HTTPStatus.BAD_REQUEST}

            pdict["boundary"] = bytes(pdict["boundary"], "utf-8")
            pdict["CONTENT-LENGTH"] = int(self.headers.get("content-length", 0))
            form = cgi.FieldStorage(
                fp=self.rfile,
                headers=self.headers,
                environ={
                    "REQUEST_METHOD": "POST",
                    "CONTENT_TYPE": self.headers.get("content-type"),
                },
            )
            field = form["file"] if "file" in form else None
            if field is None or not field.filename:
                return {"error": "请上传包含 doi 列的 csv/xlsx 文件", "status": HTTPStatus.BAD_REQUEST}
            requested_knowledge_base = _form_value(form, "knowledge_base")
            requested_language = _form_value(form, "language")
            filename = os.path.basename(field.filename)
            profile = upload_profile_from_filename(filename, requested_knowledge_base, requested_language)
            knowledge_base = profile["knowledge_base"]
            source = profile["source"]
            language = profile["language"]
            if knowledge_base not in KNOWLEDGE_BASES:
                return {"error": "请选择论文所属知识库", "status": HTTPStatus.BAD_REQUEST}
            if source not in SOURCES:
                return {"error": "无法识别论文来源，请使用包含 CNKI 或 WOS 的 CSV 文件名", "status": HTTPStatus.BAD_REQUEST}
            if language not in LANGUAGES:
                return {"error": "请选择论文语言", "status": HTTPStatus.BAD_REQUEST}

            content = field.file.read()
            upload_hash = hashlib.sha256(content).hexdigest()
            try:
                papers = parse_papers_from_upload(filename, content)
            except DoiParseError as exc:
                return {"error": str(exc), "status": HTTPStatus.BAD_REQUEST}
            return {
                "filename": filename,
                "profile": profile,
                "knowledge_base": knowledge_base,
                "source": source,
                "language": language,
                "content": content,
                "upload_hash": upload_hash,
                "papers": papers,
                "dois": [paper["doi"] for paper in papers],
            }

        def _handle_retry_job(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 4 or parts[3] != "retry":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job_id = decode_path_part(parts[2])
            if not store.retry_job(job_id):
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            runner.enqueue(job_id)
            return self._json({"job_id": job_id, "status": "queued"})

        def _handle_precheck_review(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 5:
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            try:
                item_id = int(parts[3])
            except ValueError:
                return self._json({"error": "invalid item id"}, HTTPStatus.BAD_REQUEST)
            payload = self._read_json_body()
            item = store.get_item_by_id(item_id)
            if not item:
                return self._json({"error": "item not found"}, HTTPStatus.NOT_FOUND)
            if not store.review_precheck_item(item_id, str(payload.get("decision") or ""), str(payload.get("reviewer") or ""), str(payload.get("note") or "")):
                return self._json({"error": "invalid review decision"}, HTTPStatus.BAD_REQUEST)
            if payload.get("decision") == "accepted":
                runner.enqueue(item["job_id"])
            return self._json({"item_id": item_id, "decision": payload.get("decision"), "status": "saved"})

        def _handle_create_audit(self):
            payload = self._read_json_body()
            knowledge_base = str(payload.get("knowledge_base") or "")
            mode = str(payload.get("mode") or "incremental")
            if knowledge_base and knowledge_base not in KNOWLEDGE_BASES:
                return self._json({"error": "unknown knowledge base"}, HTTPStatus.BAD_REQUEST)
            if mode not in {"incremental", "full", "issue_only"}:
                return self._json({"error": "audit mode must be incremental, full, or issue_only"}, HTTPStatus.BAD_REQUEST)
            if store.has_unpaused_download_jobs():
                return self._json(
                    {"error": "仍有未暂停的论文任务正在排队或下载；请先暂停全部未完成任务"},
                    HTTPStatus.CONFLICT,
                )
            if store.has_inflight_download_items():
                return self._json(
                    {"error": "暂停任务仍有下载请求正在收尾；请等待“全局同时下载中”为 0 后再开始审核"},
                    HTTPStatus.CONFLICT,
                )
            audit_id = audit_runner.create(
                knowledge_base,
                mode=mode,
                strategy="metadata_first",
            )
            return self._json(
                {
                    "audit_id": audit_id,
                    "status": "queued",
                    "read_only": True,
                    "mode": mode,
                    "strategy": "metadata_first",
                },
                HTTPStatus.ACCEPTED,
            )

        def _handle_audit_items(
            self,
            path: str,
            status: str,
            limit: int,
            offset: int,
            knowledge_base: str = "",
        ):
            parts = path.strip("/").split("/")
            if len(parts) != 4:
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            audit_id = decode_path_part(parts[2])
            if not store.get_audit_job(audit_id):
                return self._json({"error": "audit not found"}, HTTPStatus.NOT_FOUND)
            if knowledge_base and knowledge_base not in KNOWLEDGE_BASES:
                return self._json({"error": "unknown knowledge base"}, HTTPStatus.BAD_REQUEST)
            return self._json({"items": store.list_audit_items(audit_id, status, limit, offset, knowledge_base)})

        def _handle_audit_summary(self, path: str, knowledge_base: str = ""):
            audit_id = decode_path_part(path.strip("/").split("/")[2])
            if not store.get_audit_job(audit_id):
                return self._json({"error": "audit not found"}, HTTPStatus.NOT_FOUND)
            if knowledge_base and knowledge_base not in KNOWLEDGE_BASES:
                return self._json({"error": "unknown knowledge base"}, HTTPStatus.BAD_REQUEST)
            return self._json(store.audit_item_summary(audit_id, knowledge_base))

        def _handle_delete_audit(self, path: str):
            audit_id = decode_path_part(path.strip("/").split("/")[2])
            try:
                result = audit_runner.delete(audit_id)
            except ValueError as exc:
                return self._json({"error": str(exc)}, HTTPStatus.CONFLICT)
            except RuntimeError as exc:
                return self._json({"error": str(exc)}, HTTPStatus.CONFLICT)
            return self._json(result)

        def _handle_delete_and_reaudit(self, path: str):
            audit_id = decode_path_part(path.strip("/").split("/")[2])
            if store.has_unpaused_download_jobs():
                return self._json(
                    {"error": "仍有未暂停的论文任务正在排队或下载；请先暂停全部未完成任务"},
                    HTTPStatus.CONFLICT,
                )
            if store.has_inflight_download_items():
                return self._json(
                    {"error": "暂停任务仍有下载请求正在收尾；请等待“全局同时下载中”为 0 后再重新审核"},
                    HTTPStatus.CONFLICT,
                )
            try:
                result = audit_runner.delete_and_reaudit(audit_id)
            except ValueError as exc:
                return self._json({"error": str(exc)}, HTTPStatus.CONFLICT)
            except RuntimeError as exc:
                return self._json({"error": str(exc)}, HTTPStatus.CONFLICT)
            return self._json(result)

        def _handle_audit_review(self, path: str):
            parts = path.strip("/").split("/")
            try:
                item_id = int(parts[3])
            except (ValueError, IndexError):
                return self._json({"error": "invalid audit item id"}, HTTPStatus.BAD_REQUEST)
            payload = self._read_json_body()
            job_id = store.paper_job_id_for_audit_item(item_id)
            if not store.review_audit_item(item_id, str(payload.get("decision") or ""), str(payload.get("reviewer") or ""), str(payload.get("note") or "")):
                return self._json({"error": "invalid review decision"}, HTTPStatus.BAD_REQUEST)
            metadata_refresh_queued = bool(job_id and runner.enqueue_metadata(job_id))
            return self._json({
                "item_id": item_id,
                "decision": payload.get("decision"),
                "status": "saved",
                "metadata_refresh_queued": metadata_refresh_queued,
            })

        def _handle_audit_pause(self, path: str):
            audit_id = decode_path_part(path.strip("/").split("/")[2])
            if not audit_runner.pause(audit_id):
                return self._json({"error": "audit not found"}, HTTPStatus.NOT_FOUND)
            return self._json({"audit_id": audit_id, "status": "paused"})

        def _handle_audit_resume(self, path: str):
            audit_id = decode_path_part(path.strip("/").split("/")[2])
            if not store.get_audit_job(audit_id):
                return self._json({"error": "audit not found"}, HTTPStatus.NOT_FOUND)
            active_audit = next(
                (
                    item
                    for item in store.list_audit_jobs()
                    if item.get("status") in {"queued", "running"} and item.get("id") != audit_id
                ),
                None,
            )
            if active_audit:
                return self._json(
                    {"error": f"已有审核任务正在运行：{active_audit['id']}；请直接查看该任务进度"},
                    HTTPStatus.CONFLICT,
                )
            # Paused download jobs are safe: they are not creating/changing
            # PDFs.  Only unpaused work or an in-flight request should block a
            # historical audit from resuming.
            if store.has_unpaused_download_jobs():
                return self._json(
                    {"error": "仍有未暂停的论文任务正在排队或下载；请先暂停全部未完成任务"},
                    HTTPStatus.CONFLICT,
                )
            if store.has_inflight_download_items():
                return self._json(
                    {"error": "暂停任务仍有下载请求正在收尾；请等待“全局同时下载中”为 0 后再继续审核"},
                    HTTPStatus.CONFLICT,
                )
            audit_runner.enqueue(audit_id)
            return self._json({"audit_id": audit_id, "status": "running"}, HTTPStatus.ACCEPTED)

        def _handle_quarantine(self, path: str):
            try:
                item_id = int(path.strip("/").split("/")[3])
                payload = self._read_json_body()
                result = quarantine_manager.quarantine(item_id, str(payload.get("reviewer") or ""))
            except ValueError as exc:
                return self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            job_id = str(result.get("paper_job_id") or "")
            result["metadata_refresh_queued"] = bool(job_id and runner.enqueue_metadata(job_id))
            return self._json(result, HTTPStatus.CREATED)

        def _handle_bulk_audit_action(self, path: str, action: str):
            audit_id = decode_path_part(path.strip("/").split("/")[2])
            audit = store.get_audit_job(audit_id)
            if not audit:
                return self._json({"error": "audit not found"}, HTTPStatus.NOT_FOUND)
            try:
                payload = self._read_json_body()
                knowledge_base = str(payload.get("knowledge_base") or "")
                if knowledge_base and knowledge_base not in KNOWLEDGE_BASES:
                    raise ValueError("unknown knowledge base")
                reviewer = str(payload.get("reviewer") or "")
                source_status = {
                    "quarantine": "suggested_quarantine",
                    "check": "manual_review",
                    "identity": "identity_mismatch",
                }.get(action)
                if not source_status:
                    raise ValueError("unknown bulk action")
                items = store.list_audit_items(
                    audit_id,
                    status=source_status,
                    limit=100000,
                    knowledge_base=knowledge_base,
                )
                moved = 0
                failures = []
                affected_jobs = set()
                for item in items:
                    try:
                        if action == "quarantine":
                            result = quarantine_manager.quarantine(
                                int(item["id"]), reviewer, allow_suggested=True
                            )
                        elif action == "identity":
                            result = quarantine_manager.quarantine(
                                int(item["id"]), reviewer, allow_identity=True
                            )
                        else:
                            result = check_manager.move_to_check(int(item["id"]), reviewer)
                        moved += 1
                        if result.get("paper_job_id"):
                            affected_jobs.add(str(result["paper_job_id"]))
                    except Exception as exc:
                        failures.append({"item_id": item.get("id"), "error": sanitize_unicode(str(exc))})
                counts = store.audit_counts(audit_id)
                store.update_audit_job(audit_id, **counts)
                refresh_queued = sum(bool(runner.enqueue_metadata(job_id)) for job_id in affected_jobs)
                return self._json(
                    {
                        "audit_id": audit_id,
                        "action": action,
                        "matched": len(items),
                        "moved": moved,
                        "failed": len(failures),
                        "failures": failures[:100],
                        "failure_details_truncated": len(failures) > 100,
                        "metadata_refresh_queued": refresh_queued,
                    },
                    HTTPStatus.CREATED,
                )
            except ValueError as exc:
                return self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

        def _handle_identity_repair(self, path: str):
            audit_id = decode_path_part(path.strip("/").split("/")[2])
            if not store.get_audit_job(audit_id):
                return self._json({"error": "audit not found"}, HTTPStatus.NOT_FOUND)
            payload = self._read_json_body()
            knowledge_base = str(payload.get("knowledge_base") or "")
            if knowledge_base and knowledge_base not in KNOWLEDGE_BASES:
                return self._json({"error": "unknown knowledge base"}, HTTPStatus.BAD_REQUEST)
            result = identity_repair_runner.enqueue(audit_id, knowledge_base)
            return self._json(result, HTTPStatus.ACCEPTED if result.get("started") else HTTPStatus.OK)

        def _handle_identity_reverify(self, path: str):
            audit_id = decode_path_part(path.strip("/").split("/")[2])
            if not store.get_audit_job(audit_id):
                return self._json({"error": "audit not found"}, HTTPStatus.NOT_FOUND)
            payload = self._read_json_body()
            knowledge_base = str(payload.get("knowledge_base") or "")
            if knowledge_base and knowledge_base not in KNOWLEDGE_BASES:
                return self._json({"error": "unknown knowledge base"}, HTTPStatus.BAD_REQUEST)
            result = identity_reverify_runner.enqueue(audit_id, knowledge_base)
            return self._json(result, HTTPStatus.ACCEPTED if result.get("started") else HTTPStatus.OK)

        def _handle_restore(self, path: str):
            try:
                record_id = int(path.strip("/").split("/")[2])
                payload = self._read_json_body()
                result = quarantine_manager.restore(record_id, str(payload.get("reviewer") or ""))
            except ValueError as exc:
                return self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
            job_id = str(result.get("paper_job_id") or "")
            result["metadata_refresh_queued"] = bool(job_id and runner.enqueue_metadata(job_id))
            return self._json(result)

        def _handle_quarantine_pdf(self, path: str):
            try:
                record_id = int(path.strip("/").split("/")[2])
            except (ValueError, IndexError):
                return self._json({"error": "invalid quarantine record id"}, HTTPStatus.BAD_REQUEST)
            record = store.get_quarantine_record(record_id)
            if not record or record.get("status") != "quarantined":
                return self._json({"error": "quarantine record not found"}, HTTPStatus.NOT_FOUND)
            pdf_path = Path(record["quarantine_path"]).resolve()
            if not quarantine_manager.contains_stored_path(pdf_path):
                return self._json({"error": "invalid quarantine pdf path"}, HTTPStatus.BAD_REQUEST)
            return self._serve_file(pdf_path, "application/pdf")

        def _handle_audit_pdf(self, path: str):
            try:
                item_id = int(path.strip("/").split("/")[3])
            except (ValueError, IndexError):
                return self._json({"error": "invalid item id"}, HTTPStatus.BAD_REQUEST)
            item = store.get_audit_item(item_id)
            if not item:
                return self._json({"error": "item not found"}, HTTPStatus.NOT_FOUND)
            pdf_path = Path(item["pdf_path"]).resolve()
            # Old audit records kept the pre-move path.  Resolve their active
            # quarantine record so evidence PDFs can still be previewed.
            if not pdf_path.is_file():
                record = store.latest_quarantine_record_for_audit_item(item_id)
                if record:
                    pdf_path = Path(record["quarantine_path"]).resolve()
            special_roots = [
                CHECK_DIR.resolve(),
                QUARANTINE_DIR.resolve(),
                IDENTITY_MISMATCH_DIR.resolve(),
            ]
            in_special_root = any(pdf_path == root or root in pdf_path.parents for root in special_roots)
            if not audit_runner.contains_pdf_path(pdf_path) and not in_special_root:
                return self._json({"error": "invalid pdf path"}, HTTPStatus.BAD_REQUEST)
            return self._serve_file(pdf_path, "application/pdf")

        def _handle_audit_report(self, path: str, knowledge_base: str = ""):
            audit_id = decode_path_part(path.strip("/").split("/")[2])
            if not store.get_audit_job(audit_id):
                return self._json({"error": "audit not found"}, HTTPStatus.NOT_FOUND)
            if knowledge_base and knowledge_base not in KNOWLEDGE_BASES:
                return self._json({"error": "unknown knowledge base"}, HTTPStatus.BAD_REQUEST)
            rows = store.list_audit_items(audit_id, "", 100000, 0, knowledge_base)
            fields = [
                "id", "knowledge_base", "language", "pdf_path", "expected_doi", "detected_pdf_doi",
                "canonical_title", "pdf_title", "title_similarity", "identity_status", "relevance_status",
                "relevance_score", "audit_status", "reason", "review_decision", "review_note", "reviewed_by",
                "audit_method", "metadata_source", "metadata_completeness",
                "fulltext_quality", "fulltext_pages", "fulltext_scanned_pages", "fulltext_extracted_pages",
                "fulltext_characters", "fulltext_coverage",
            ]
            output = io.StringIO()
            writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
            data = output.getvalue().encode("utf-8-sig")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f"attachment; filename={audit_id}_report.csv")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _handle_precheck_report(self):
            rows = store.precheck_report_rows()
            fields = [
                "id", "job_id", "filename", "knowledge_base", "source", "language", "doi",
                "source_record_id", "source_title", "canonical_title", "source_abstract",
                "canonical_abstract", "source_keywords", "canonical_keywords", "source_authors",
                "source_year", "metadata_status", "metadata_source", "rule_version",
                "title_similarity", "relevance_score", "precheck_status", "download_action",
                "precheck_reason", "reviewed_by", "reviewed_at", "review_note",
            ]
            output = io.StringIO()
            writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
            data = output.getvalue().encode("utf-8-sig")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", "attachment; filename=precheck_download_decisions.csv")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _handle_retry_channel(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 5 or parts[3] != "retry":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job_id = decode_path_part(parts[2])
            channel = parts[4]
            if channel not in {"scihub", "openalex", "library"}:
                return self._json({"error": "unknown channel"}, HTTPStatus.BAD_REQUEST)
            if not store.retry_channel(job_id, channel):
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            runner.enqueue_channel(job_id, channel)
            return self._json({"job_id": job_id, "status": "queued", "channel": channel})

        def _handle_start_export(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 5 or parts[3] != "export" or parts[4] != "success":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job_id = decode_path_part(parts[2])
            if not store.get_job(job_id):
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            return self._json(exporter.start_success_export(job_id))

        def _handle_library_stats(self):
            return self._json(pdf_library_stats.snapshot(background=True))

        def _handle_metadata_list(self):
            items = []
            for row in store.list_metadata_overview():
                output_path = metadata_output_path(PAPER_METADATA_DIR, row)
                output_exists = output_path.is_file()
                payload = dict(row)
                payload["output_path"] = str(output_path)
                payload["output_exists"] = output_exists
                payload["output_size"] = output_path.stat().st_size if output_exists else 0
                payload["download_url"] = (
                    f"/api/metadata/{urllib.parse.quote(row['id'], safe='')}/download" if output_exists else ""
                )
                items.append(payload)
            return self._json({"items": items})

        def _handle_generate_metadata(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 4 or parts[3] != "generate":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job_id = decode_path_part(parts[2])
            job = store.get_job(job_id)
            if not job:
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            if int(job.get("success") or 0) <= 0:
                return self._json({"error": "当前 DOI CSV 没有下载成功的 PDF"}, HTTPStatus.BAD_REQUEST)
            request = self._read_json_body()
            force = bool(request.get("force", False))
            queued = runner.enqueue_metadata(job_id, force=force)
            task = store.metadata_task(job_id) or {}
            return self._json(
                {
                    "job_id": job_id,
                    "queued": queued,
                    "status": task.get("status") or ("queued" if queued else "pending"),
                    "force": force,
                },
                HTTPStatus.ACCEPTED,
            )

        def _handle_metadata_download(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 4 or parts[3] != "download":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job_id = decode_path_part(parts[2])
            job = store.get_job(job_id)
            if not job:
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            output_path = metadata_output_path(PAPER_METADATA_DIR, job).resolve()
            metadata_root = PAPER_METADATA_DIR.resolve()
            if metadata_root not in output_path.parents:
                return self._json({"error": "invalid metadata path"}, HTTPStatus.BAD_REQUEST)
            return self._serve_file(
                output_path,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                download_name=output_path.name,
            )

        def _handle_start_problem_metadata_export(self):
            task = problem_metadata_runner.start()
            return self._json({"item": task}, HTTPStatus.ACCEPTED)

        def _handle_problem_metadata_export(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 4:
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            task = store.get_problem_metadata_export(decode_path_part(parts[3]))
            if not task:
                return self._json({"error": "export not found"}, HTTPStatus.NOT_FOUND)
            return self._json({"item": task})

        def _handle_problem_metadata_download(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 6 or parts[4] != "download":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            export_id = decode_path_part(parts[3])
            category = decode_path_part(parts[5])
            if category not in {"check", "quarantine", "identity_mismatch"}:
                return self._json({"error": "invalid category"}, HTTPStatus.BAD_REQUEST)
            task = store.get_problem_metadata_export(export_id)
            if not task:
                return self._json({"error": "export not found"}, HTTPStatus.NOT_FOUND)
            group = next((item for item in task.get("groups", []) if item.get("category") == category), None)
            output_path = Path(str((group or {}).get("output_path") or "")).resolve()
            allowed_root = PROBLEM_METADATA_EXPORT_DIR.resolve()
            if not group or group.get("status") != "finished" or allowed_root not in output_path.parents:
                return self._json({"error": "export file is not ready"}, HTTPStatus.NOT_FOUND)
            return self._serve_file(
                output_path,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                download_name=output_path.name,
            )

        def _handle_export_status(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 5 or parts[3] != "export" or parts[4] != "success":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job_id = decode_path_part(parts[2])
            if not store.get_job(job_id):
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            return self._json(exporter.status(job_id))

        def _handle_resume_job(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 4 or parts[3] != "resume":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job_id = decode_path_part(parts[2])
            if not runner.resume(job_id):
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            return self._json({"job_id": job_id, "status": "queued", "running": runner.is_running(job_id)})

        def _handle_pause_job(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 4 or parts[3] != "pause":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job_id = decode_path_part(parts[2])
            if not store.get_job(job_id):
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            if not runner.pause(job_id):
                return self._json({"error": "当前任务不在排队或下载状态，无法暂停"}, HTTPStatus.CONFLICT)
            return self._json({"job_id": job_id, "status": "paused", "running": runner.is_running(job_id)})

        def _handle_get_job(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 3:
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job = store.get_job_with_items(decode_path_part(parts[2]))
            if not job:
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            return self._json(job_payload(job))

        def _handle_pdf(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 4:
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            _, _, job_id, item_id_text = parts
            job_id = decode_path_part(job_id)
            try:
                item_id = int(item_id_text)
            except ValueError:
                return self._json({"error": "invalid item id"}, HTTPStatus.BAD_REQUEST)

            job = store.get_job(job_id)
            item = store.get_item(job_id, item_id)
            if not item or item["status"] != "success" or not item["pdf_path"]:
                return self._json({"error": "pdf not available"}, HTTPStatus.NOT_FOUND)

            pdf_path = Path(item["pdf_path"]).resolve()
            pdf_root = Path((job or {}).get("output_root") or PDF_DIR).resolve()
            if pdf_path != pdf_root and pdf_root not in pdf_path.parents:
                return self._json({"error": "invalid pdf path"}, HTTPStatus.BAD_REQUEST)
            return self._serve_file(pdf_path, "application/pdf")

        def _handle_export_download(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 4 or parts[3] != "success-pdfs.zip":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job_id = decode_path_part(parts[2])
            zip_path = exporter.zip_path(job_id).resolve()
            export_root = EXPORT_DIR.resolve()
            if export_root not in zip_path.parents:
                return self._json({"error": "invalid export path"}, HTTPStatus.BAD_REQUEST)
            return self._serve_file(
                zip_path,
                "application/zip",
                download_name=f"{job_id}_success_pdfs.zip",
            )

        def _serve_static(self, relative: str):
            normalized = posixpath.normpath(urllib.parse.unquote(relative)).lstrip("/")
            if normalized.startswith(".."):
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            path = APP_DIR / "static" / normalized
            content_type = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            if content_type.startswith("text/") or content_type == "application/javascript":
                content_type += "; charset=utf-8"
            return self._serve_file(path, content_type)

        def _read_json_body(self):
            try:
                length = int(self.headers.get("content-length", 0))
            except (TypeError, ValueError):
                length = 0
            if length <= 0:
                return {}
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return {}
            return payload if isinstance(payload, dict) else {}

        def _serve_file(self, path: Path, content_type: str, download_name: str = ""):
            if not path.exists() or not path.is_file():
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            size = path.stat().st_size
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(size))
            self.send_header("Cache-Control", "no-store")
            if download_name:
                quoted = urllib.parse.quote(download_name)
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quoted}")
            self.end_headers()
            with path.open("rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)

        def _json(self, payload, status=HTTPStatus.OK):
            data = json.dumps(sanitize_unicode(payload), ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

    return PaperPipelineHandler


def _form_value(form: cgi.FieldStorage, name: str) -> str:
    field = form[name] if name in form else None
    if field is None:
        return ""
    if isinstance(field, list):
        field = field[0] if field else None
    value = getattr(field, "value", "")
    return str(value).strip()


def _field_list(form: cgi.FieldStorage, name: str) -> list[cgi.FieldStorage]:
    """Return every uploaded field with this name."""
    value = form[name] if name in form else None
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _safe_import_relative_path(filename: str) -> Path:
    """Preserve a browser folder's nesting without accepting path traversal."""
    text = str(filename or "").replace("\\", "/").strip("/")
    raw_parts = [part for part in text.split("/") if part]
    if any(part in {".", ".."} for part in raw_parts):
        raise ValueError("Invalid uploaded file path")
    parts = raw_parts
    if not parts or any("\x00" in part for part in parts):
        raise ValueError("Invalid uploaded file path")
    relative = Path(*parts)
    if relative.suffix.lower() != ".csv":
        raise ValueError("Only CSV files are supported for folder import")
    return relative


def _save_uploaded_csv_bundle(form: cgi.FieldStorage) -> tuple[Path, str, int]:
    """Persist a local folder or ZIP below data/imports, then return its root."""
    IMPORT_DIR.mkdir(parents=True, exist_ok=True)
    bundle_root = IMPORT_DIR / f"local_import_{os.urandom(6).hex()}"
    csv_root = bundle_root / "csv"
    csv_root.mkdir(parents=True, exist_ok=False)
    saved = 0
    total_bytes = 0
    max_files = 5000
    max_bytes = 500 * 1024 * 1024

    archive_fields = _field_list(form, "archive")
    folder_fields = _field_list(form, "files")
    if archive_fields and getattr(archive_fields[0], "filename", ""):
        archive = archive_fields[0]
        filename = str(archive.filename or "")
        if Path(filename).suffix.lower() != ".zip":
            raise ValueError("Please upload a ZIP file")
        raw = archive.file.read()
        if len(raw) > max_bytes:
            raise ValueError("ZIP file is too large (maximum 500 MB)")
        with zipfile.ZipFile(io.BytesIO(raw)) as package:
            for member in package.infolist():
                if member.is_dir() or Path(member.filename).suffix.lower() != ".csv":
                    continue
                relative = _safe_import_relative_path(member.filename)
                if saved >= max_files:
                    raise ValueError("Too many CSV files in ZIP (maximum 5000)")
                total_bytes += int(member.file_size)
                if total_bytes > max_bytes:
                    raise ValueError("Uncompressed CSV files exceed 500 MB")
                target = csv_root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(package.read(member))
                saved += 1
        kind = "zip"
    else:
        for field in folder_fields:
            if not getattr(field, "filename", ""):
                continue
            relative = _safe_import_relative_path(str(field.filename))
            content = field.file.read()
            if saved >= max_files:
                raise ValueError("Too many CSV files in folder (maximum 5000)")
            total_bytes += len(content)
            if total_bytes > max_bytes:
                raise ValueError("Uploaded CSV files exceed 500 MB")
            target = csv_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            saved += 1
        kind = "folder"

    if not saved:
        raise ValueError("No CSV file was found in the uploaded folder or ZIP")
    return csv_root, kind, saved


def create_jobs_from_csv_root(csv_root: Path, download_root: Path) -> dict:
    """Shared folder-import logic used by uploads from a browser folder/ZIP."""
    if not csv_root.is_dir():
        raise ValueError(f"CSV directory does not exist: {csv_root}")
    download_root.mkdir(parents=True, exist_ok=True)
    pdf_library_stats.register_root(download_root)
    audit_runner.register_pdf_root(download_root)
    quarantine_manager.register_pdf_root(download_root)
    check_manager.register_pdf_root(download_root)
    for knowledge_base in KNOWLEDGE_BASES:
        for language_dir in LANGUAGE_DIRS.values():
            (download_root / knowledge_base / language_dir).mkdir(parents=True, exist_ok=True)
    csv_files = discover_csv_files(csv_root)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    imported_jobs: list[str] = []
    details: list[dict] = []
    counts = {
        "found": len(csv_files), "imported": 0, "previously_processed": 0,
        "unclassified": 0, "invalid": 0, "doi_total": 0,
        "vaccine_vector": 0, "antigen_antibody_detection": 0,
    }
    for csv_path in csv_files:
        relative_path = str(csv_path.relative_to(csv_root))
        try:
            content = csv_path.read_bytes()
            upload_hash = hashlib.sha256(content).hexdigest()
            duplicate = store.upload_duplicate_summary(upload_hash)
            if duplicate["previous_count"]:
                counts["previously_processed"] += 1
                details.append({"path": relative_path, "status": "previously_processed", "message": "Same CSV content was already processed"})
                continue
            papers = parse_papers_from_upload(csv_path.name, content)
            profile = infer_csv_profile(csv_path, csv_root, content)
            knowledge_base = profile["knowledge_base"]
            if knowledge_base not in KNOWLEDGE_BASES:
                counts["unclassified"] += 1
                details.append({"path": relative_path, "status": "unclassified", "message": "Knowledge base could not be identified"})
                continue
            job_id = unique_job_id(f"{csv_path.stem}_{upload_hash[:8]}")
            upload_path = UPLOAD_DIR / f"{job_id}.csv"
            upload_path.write_bytes(content)
            store.create_job(
                job_id, csv_path.name, upload_path, papers, knowledge_base,
                profile["source"], profile["language"], upload_hash,
                str(download_root), str(csv_path), safe_job_id(csv_path.stem),
            )
            reused_existing = store.reuse_existing_pdfs_for_job(
                job_id,
                categorized_pdf_dir(download_root, knowledge_base, profile["language"], safe_job_id(csv_path.stem)),
            )
            imported_jobs.append(job_id)
            counts["imported"] += 1
            counts["doi_total"] += len(papers)
            counts[knowledge_base] += len(papers)
            details.append({
                "path": relative_path, "status": "imported", "job_id": job_id,
                "knowledge_base": knowledge_base, "language": profile["language"],
                "doi_count": len(papers), "reused_existing": reused_existing,
            })
        except (DoiParseError, OSError, ValueError) as exc:
            counts["invalid"] += 1
            details.append({"path": relative_path, "status": "invalid", "message": str(exc)})
    runner.enqueue_batch(imported_jobs)
    return {
        "csv_directory": str(csv_root), "download_root": str(download_root),
        "counts": counts, "job_ids": imported_jobs, "details": details[:500],
        "details_truncated": len(details) > 500,
    }


def upload_profile_from_filename(filename: str, requested_knowledge_base: str, requested_language: str) -> dict:
    stem = Path(filename).stem
    safe_stem = safe_job_id(stem)
    match = UPLOAD_PROFILE_PATTERN.fullmatch(stem)
    if match:
        source = match.group("source").lower()
        language = LANGUAGE_NAME_TO_KEY[match.group("language")]
        return {
            "job_id": safe_stem,
            "knowledge_base": match.group("knowledge_base").lower(),
            "source": source,
            "language": language,
        }

    source = infer_source_from_filename(filename)
    language = infer_language_from_filename(filename)
    if language not in LANGUAGES:
        language = requested_language if requested_language in LANGUAGES else DEFAULT_LANGUAGE
    if source == "cnki":
        language = "zh"
    elif source == "wos":
        language = "en"
    knowledge_base = infer_knowledge_base_from_filename(filename)
    if knowledge_base not in KNOWLEDGE_BASES:
        knowledge_base = requested_knowledge_base if requested_knowledge_base in KNOWLEDGE_BASES else DEFAULT_KNOWLEDGE_BASE
    return {
        "job_id": safe_stem,
        "knowledge_base": knowledge_base,
        "source": source,
        "language": language,
    }


def infer_knowledge_base_from_filename(filename: str) -> str:
    lower = filename.lower()
    if "antigen_antibody_detection" in lower or "抗原抗体检测" in filename:
        return "antigen_antibody_detection"
    if "vaccine_vector" in lower or "疫苗载体" in filename:
        return "vaccine_vector"
    return ""


def infer_source_from_filename(filename: str) -> str:
    lower = filename.lower()
    suffix = Path(lower).suffix
    if "wos" in lower or "savedrecs" in lower or suffix == ".ris":
        return "wos"
    if "cnki" in lower or "知网" in filename or "中文" in filename:
        return "cnki"
    return DEFAULT_SOURCE


def infer_language_from_filename(filename: str) -> str:
    lower = filename.lower()
    if "中文" in filename or "_zh" in lower or "chinese" in lower:
        return "zh"
    if "英文" in filename or "_en" in lower or "english" in lower:
        return "en"
    return ""


def safe_job_id(value: str) -> str:
    value = re.sub(r"[<>:\"/\\|?*\x00-\x1f]+", "_", value)
    value = re.sub(r"\s+", "_", value, flags=re.UNICODE)
    value = value.strip("._ ")
    return value[:180] or "uploaded_dois"


def unique_job_id(base_job_id: str) -> str:
    base_job_id = safe_job_id(base_job_id)
    if not store.get_job(base_job_id):
        return base_job_id
    for index in range(1, 1000):
        candidate = safe_job_id(f"{base_job_id}_{index}")
        if not store.get_job(candidate):
            return candidate
    raise RuntimeError(f"任务名已存在过多次：{base_job_id}")


def decode_path_part(value: str) -> str:
    return urllib.parse.unquote(value)


def pdf_output_path_for_job(job: dict) -> str:
    return str(
        categorized_pdf_dir(
            Path(job.get("output_root") or PDF_DIR),
            job.get("knowledge_base") or DEFAULT_KNOWLEDGE_BASE,
            job.get("language") or DEFAULT_LANGUAGE,
            pdf_subdir_for_job(job),
        )
    )


def job_payload(job: dict) -> dict:
    payload = dict(job)
    payload["pdf_output_path"] = pdf_output_path_for_job(payload)
    return payload


def run_server(host: str, port: int):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    FAILURE_REPORT_DIR.mkdir(parents=True, exist_ok=True)
    FAILURE_CSV_DIR.mkdir(parents=True, exist_ok=True)
    PROBLEM_METADATA_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)
    CHECK_DIR.mkdir(parents=True, exist_ok=True)
    IDENTITY_MISMATCH_DIR.mkdir(parents=True, exist_ok=True)
    ensure_pdf_library_dirs(PDF_DIR)
    ensure_metadata_library_dirs(PAPER_METADATA_DIR)
    ensure_metadata_library_dirs(AUDIT_METADATA_DIR)
    store.migrate_pdf_layout(
        PDF_DIR,
        lambda job: categorized_pdf_dir(
            PDF_DIR,
            job.get("knowledge_base") or DEFAULT_KNOWLEDGE_BASE,
            job.get("language") or DEFAULT_LANGUAGE,
            pdf_subdir_for_job(job),
        ),
    )
    deleted_broken_pdfs = runner.delete_previously_detected_broken_pdfs()
    precheck_release = store.disable_precheck_and_release_items()
    runner.enqueue_batch(store.recover_interrupted_jobs())
    runner.recover_metadata_jobs()
    runner.start_metadata_backfill()
    recovered_problem_metadata_exports = problem_metadata_runner.recover()
    recovered_audits = audit_runner.recover_interrupted()
    server = ThreadingHTTPServer((host, port), create_handler())
    print(f"Paper Pipeline Web running at http://{host}:{port}")
    if precheck_release["released_items"]:
        print(
            f"Pre-download quality screening disabled: released "
            f"{precheck_release['released_items']} DOI record(s) across "
            f"{len(precheck_release['job_ids'])} job(s)"
        )
    if recovered_audits:
        print(f"Recovered {len(recovered_audits)} interrupted library audit job(s)")
    if recovered_problem_metadata_exports:
        print(f"Recovered {len(recovered_problem_metadata_exports)} problem metadata export(s)")
    if deleted_broken_pdfs:
        print(f"Deleted {deleted_broken_pdfs} previously detected broken PDF file(s)")
    print("Per-CSV post-download quality audit is enabled; hourly full-library polling is disabled")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
