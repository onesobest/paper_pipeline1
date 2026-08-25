import csv
import io
import threading
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional
from urllib.parse import quote


@dataclass
class ExportStatus:
    status: str
    total: int = 0
    completed: int = 0
    included: int = 0
    skipped: int = 0
    message: str = ""
    size: int = 0
    updated_at: float = 0


class ExportManager:
    def __init__(self, store, pdf_root: Path, export_root: Path):
        self.store = store
        self.pdf_root = Path(pdf_root)
        self.export_root = Path(export_root)
        self.export_root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._threads: Dict[str, threading.Thread] = {}
        self._statuses: Dict[str, ExportStatus] = {}

    def zip_path(self, job_id: str) -> Path:
        return self.export_root / job_id / "success-pdfs.zip"

    def start_success_export(self, job_id: str) -> Dict:
        with self._lock:
            thread = self._threads.get(job_id)
            if thread and thread.is_alive():
                return self.status(job_id)
            status = ExportStatus(status="running", message="正在准备成功 PDF 导出", updated_at=time.time())
            self._statuses[job_id] = status
            thread = threading.Thread(target=self._build_success_zip, args=(job_id,), daemon=True)
            self._threads[job_id] = thread
            thread.start()
        return self.status(job_id)

    def status(self, job_id: str) -> Dict:
        with self._lock:
            status = self._statuses.get(job_id)
            thread = self._threads.get(job_id)
            running = bool(thread and thread.is_alive())
            if status:
                payload = status.__dict__.copy()
                if running:
                    payload["status"] = "running"
                return self._with_file_info(job_id, payload)

        path = self.zip_path(job_id)
        if path.exists():
            return self._with_file_info(
                job_id,
                {
                    "status": "ready",
                    "message": "成功 PDF 压缩包已生成",
                    "updated_at": path.stat().st_mtime,
                },
            )
        return {
            "status": "idle",
            "total": 0,
            "completed": 0,
            "included": 0,
            "skipped": 0,
            "message": "尚未生成导出文件",
            "size": 0,
            "download_url": "",
        }

    def _with_file_info(self, job_id: str, payload: Dict) -> Dict:
        path = self.zip_path(job_id)
        if path.exists():
            payload["size"] = path.stat().st_size
            payload["download_url"] = f"/api/exports/{quote(job_id, safe='')}/success-pdfs.zip"
            if payload.get("status") != "running":
                payload["status"] = "ready"
        else:
            payload.setdefault("size", 0)
            payload.setdefault("download_url", "")
        return payload

    def _build_success_zip(self, job_id: str) -> None:
        target = self.zip_path(job_id)
        tmp = target.with_suffix(".zip.tmp")
        target.parent.mkdir(parents=True, exist_ok=True)
        items = self.store.success_items_with_pdfs(job_id)
        job = self.store.get_job(job_id) or {}
        job_pdf_root = Path(job.get("output_root") or self.pdf_root).resolve()
        self._set_status(job_id, total=len(items), message=f"正在压缩 {len(items)} 个成功 PDF")

        manifest_rows = []
        included = 0
        skipped = 0
        try:
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
                for index, item in enumerate(items, 1):
                    pdf_path = Path(item["pdf_path"]).resolve() if item.get("pdf_path") else None
                    arcname = ""
                    reason = ""
                    if not pdf_path or not pdf_path.exists():
                        skipped += 1
                        reason = "PDF 文件不存在"
                    elif not self._is_pdf_under_root(pdf_path, job_pdf_root):
                        skipped += 1
                        reason = "PDF 路径不在数据目录内"
                    else:
                        arcname = f"pdfs/{item['id']}_{pdf_path.name}"
                        archive.write(pdf_path, arcname)
                        included += 1

                    manifest_rows.append(
                        {
                            "item_id": item["id"],
                            "doi": item["doi"],
                            "status": "included" if arcname else "skipped",
                            "zip_path": arcname,
                            "pdf_path": str(pdf_path or ""),
                            "reason": reason,
                        }
                    )

                    if index % 50 == 0 or index == len(items):
                        self._set_status(
                            job_id,
                            completed=index,
                            included=included,
                            skipped=skipped,
                            message=f"正在压缩成功 PDF：{index}/{len(items)}",
                        )

                archive.writestr("manifest.csv", _manifest_csv(manifest_rows))

            tmp.replace(target)
            self._set_status(
                job_id,
                status="ready",
                completed=len(items),
                included=included,
                skipped=skipped,
                size=target.stat().st_size,
                message=f"导出完成：包含 {included} 个 PDF，跳过 {skipped} 个",
            )
        except Exception as exc:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
            self._set_status(job_id, status="error", message=f"导出失败：{exc}")
        finally:
            with self._lock:
                self._threads.pop(job_id, None)

    def _is_pdf_under_root(self, pdf_path: Path, root: Optional[Path] = None) -> bool:
        root = Path(root or self.pdf_root).resolve()
        return pdf_path == root or root in pdf_path.parents

    def _set_status(self, job_id: str, **changes) -> None:
        with self._lock:
            status = self._statuses.setdefault(job_id, ExportStatus(status="running"))
            for key, value in changes.items():
                setattr(status, key, value)
            status.updated_at = time.time()


def _manifest_csv(rows: list[dict]) -> str:
    output = io.StringIO()
    fieldnames = ["item_id", "doi", "status", "zip_path", "pdf_path", "reason"]
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()
