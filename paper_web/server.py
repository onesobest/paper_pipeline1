import cgi
import json
import mimetypes
import os
import posixpath
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .doi_parser import DoiParseError, parse_dois_from_upload
from .exporter import ExportManager
from .runner import JobRunner, new_job_id
from .storage import PaperStore


ROOT = Path(__file__).resolve().parent.parent
APP_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("PAPER_PIPELINE_DATA_DIR", ROOT / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
PDF_DIR = DATA_DIR / "pdfs"
EXPORT_DIR = DATA_DIR / "exports"
DB_PATH = Path(os.environ.get("PAPER_PIPELINE_DB_PATH", DATA_DIR / "paper_pipeline.sqlite3"))

store = PaperStore(DB_PATH)
runner = JobRunner(store, PDF_DIR)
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
                return self._json({"jobs": store.list_jobs()})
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

        def _handle_create_job(self):
            ctype, pdict = cgi.parse_header(self.headers.get("content-type", ""))
            if ctype != "multipart/form-data":
                return self._json({"error": "请使用 multipart/form-data 上传文件"}, HTTPStatus.BAD_REQUEST)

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
                return self._json({"error": "请上传包含 doi 列的 csv/xlsx 文件"}, HTTPStatus.BAD_REQUEST)

            filename = os.path.basename(field.filename)
            content = field.file.read()
            try:
                dois = parse_dois_from_upload(filename, content)
            except DoiParseError as exc:
                return self._json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            job_id = new_job_id()
            upload_path = UPLOAD_DIR / f"{job_id}_{filename}"
            upload_path.write_bytes(content)

            store.create_job(job_id, filename, upload_path, dois)
            runner.enqueue(job_id)
            return self._json({"job_id": job_id, "total": len(dois)}, HTTPStatus.CREATED)

        def _handle_retry_job(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 4 or parts[3] != "retry":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job_id = parts[2]
            if not store.retry_job(job_id):
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            runner.enqueue(job_id)
            return self._json({"job_id": job_id, "status": "queued"})

        def _handle_retry_channel(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 5 or parts[3] != "retry":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job_id = parts[2]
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
            job_id = parts[2]
            if not store.get_job(job_id):
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            return self._json(exporter.start_success_export(job_id))

        def _handle_export_status(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 5 or parts[3] != "export" or parts[4] != "success":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job_id = parts[2]
            if not store.get_job(job_id):
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            return self._json(exporter.status(job_id))

        def _handle_resume_job(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 4 or parts[3] != "resume":
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job_id = parts[2]
            if not store.resume_job(job_id):
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            runner.enqueue(job_id)
            return self._json({"job_id": job_id, "status": "queued", "running": runner.is_running(job_id)})

        def _handle_get_job(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 3:
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            job = store.get_job_with_items(parts[2])
            if not job:
                return self._json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
            return self._json(job)

        def _handle_pdf(self, path: str):
            parts = path.strip("/").split("/")
            if len(parts) != 4:
                return self._json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            _, _, job_id, item_id_text = parts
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
            job_id = parts[2]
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


def run_server(host: str, port: int):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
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
