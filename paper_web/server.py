import cgi
import hashlib
import json
import mimetypes
import os
import posixpath
import re
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .doi_parser import DoiParseError, parse_dois_from_upload
from .exporter import ExportManager
from .library_profile import (
    DEFAULT_KNOWLEDGE_BASE,
    DEFAULT_LANGUAGE,
    DEFAULT_SOURCE,
    KNOWLEDGE_BASE_DIRS,
    LANGUAGE_DIRS,
    SOURCE_DIRS,
    categorized_pdf_dir,
    ensure_pdf_library_dirs,
)
from .runner import JobRunner
from .storage import PaperStore


ROOT = Path(__file__).resolve().parent.parent
APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("PAPER_PIPELINE_DATA_DIR", ROOT / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
PDF_DIR = DATA_DIR / "pdfs"
EXPORT_DIR = DATA_DIR / "exports"
FAILURE_REPORT_DIR = DATA_DIR / "failure_details"
FAILURE_CSV_DIR = DATA_DIR / "failure_csv"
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
runner = JobRunner(store, PDF_DIR, FAILURE_REPORT_DIR, FAILURE_CSV_DIR)
exporter = ExportManager(store, PDF_DIR, EXPORT_DIR)


def create_handler():
    class PaperPipelineHandler(BaseHTTPRequestHandler):
        server_version = "PaperPipeline/0.1"

        def do_GET(self):
            path = urllib.parse.urlparse(self.path).path
            if path == "/":
                return self._serve_file(APP_DIR / "static" / "index.html", "text/html; charset=utf-8")
            if path.startswith("/static/"):
                relative = path.removeprefix("/static/")
                return self._serve_static(relative)
            if path == "/api/jobs":
                return self._json({"jobs": [job_payload(job) for job in store.list_jobs()]})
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
            if path.startswith("/api/jobs/") and path.endswith("/export/success"):
                return self._handle_start_export(path)
            if path.startswith("/api/jobs/") and path.endswith("/resume"):
                return self._handle_resume_job(path)
            if path.startswith("/api/jobs/") and "/retry/" in path:
                return self._handle_retry_channel(path)
            if path.startswith("/api/jobs/") and path.endswith("/retry"):
                return self._handle_retry_job(path)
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
            dois = upload["dois"]

            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            job_id = unique_job_id(profile["job_id"])
            upload_path = UPLOAD_DIR / f"{job_id}{Path(filename).suffix}"
            upload_path.write_bytes(content)

            store.create_job(job_id, filename, upload_path, dois, knowledge_base, source, language, upload_hash)
            runner.enqueue(job_id)
            job = store.get_job(job_id) or {}
            return self._json(
                {
                    "job_id": job_id,
                    "total": len(dois),
                    "knowledge_base": knowledge_base,
                    "source": source,
                    "language": language,
                    "upload_count": job.get("upload_count", 1),
                    "duplicate_upload": bool(job.get("duplicate_upload", 0)),
                    "pdf_output_path": pdf_output_path_for_job(
                        {
                            "id": job_id,
                            "knowledge_base": knowledge_base,
                            "language": language,
                        }
                    ),
                },
                HTTPStatus.CREATED,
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
                dois = parse_dois_from_upload(filename, content)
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
                "dois": dois,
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
            if not store.resume_job(job_id):
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            runner.enqueue(job_id)
            return self._json({"job_id": job_id, "status": "queued", "running": runner.is_running(job_id)})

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

            item = store.get_item(job_id, item_id)
            if not item or item["status"] != "success" or not item["pdf_path"]:
                return self._json({"error": "pdf not available"}, HTTPStatus.NOT_FOUND)

            pdf_path = Path(item["pdf_path"]).resolve()
            pdf_root = PDF_DIR.resolve()
            if pdf_root not in pdf_path.parents:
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
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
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
            PDF_DIR,
            job.get("knowledge_base") or DEFAULT_KNOWLEDGE_BASE,
            job.get("language") or DEFAULT_LANGUAGE,
            job["id"],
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
    ensure_pdf_library_dirs(PDF_DIR)
    store.migrate_pdf_layout(
        PDF_DIR,
        lambda job: categorized_pdf_dir(
            PDF_DIR,
            job.get("knowledge_base") or DEFAULT_KNOWLEDGE_BASE,
            job.get("language") or DEFAULT_LANGUAGE,
            job["id"],
        ),
    )
    for job_id in store.recover_interrupted_jobs():
        runner.enqueue(job_id)
    server = ThreadingHTTPServer((host, port), create_handler())
    print(f"Paper Pipeline Web running at http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
