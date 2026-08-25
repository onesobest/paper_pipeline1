"""Remote PaddleOCR-VL client used only when normal PDF text extraction fails."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Dict
from urllib.parse import urlsplit, urlunsplit

import requests

from .text_safety import sanitize_unicode

try:
    from pypdf import PdfReader, PdfWriter
except ImportError:  # pragma: no cover - deployment dependency
    PdfReader = None
    PdfWriter = None


OCR_API_URL = os.environ.get("PAPER_OCR_API_URL", "").strip()
OCR_ENABLED = os.environ.get("PAPER_OCR_ENABLED", "1").strip().lower() not in {
    "0", "false", "no", "off",
}
OCR_TIMEOUT = max(30, int(os.environ.get("PAPER_OCR_TIMEOUT", "900")))
OCR_WORKERS = max(1, int(os.environ.get("PAPER_OCR_WORKERS", "2")))
OCR_MAX_FILE_MB = max(1, int(os.environ.get("PAPER_OCR_MAX_FILE_MB", "80")))
OCR_MAX_PAGES = max(1, int(os.environ.get("PAPER_OCR_MAX_PAGES", "20")))
OCR_CACHE_VERSION = "paddleocr-vl-layout-parsing-v1"


def _health_url(api_url: str) -> str:
    parsed = urlsplit(api_url)
    return urlunsplit((parsed.scheme, parsed.netloc, "/health", "", ""))


class RemotePaddleOCRClient:
    """Small, cached client for PaddleOCR-VL's ``/layout-parsing`` API."""

    _semaphore = threading.BoundedSemaphore(OCR_WORKERS)

    def __init__(self, cache_dir: Path, api_url: str | None = None):
        self.api_url = (OCR_API_URL if api_url is None else api_url).strip()
        self.cache_dir = Path(cache_dir)
        self._health_lock = threading.Lock()
        self._health_cache: Dict = {}
        self._health_checked_at = 0.0

    @property
    def enabled(self) -> bool:
        return bool(OCR_ENABLED and self.api_url)

    def status(self, force: bool = False) -> Dict:
        now = time.time()
        with self._health_lock:
            if not force and self._health_cache and now - self._health_checked_at < 60:
                return dict(self._health_cache)
            payload = {
                "enabled": self.enabled,
                "configured": bool(self.api_url),
                "healthy": False,
                "api_url": self.api_url,
                "workers": OCR_WORKERS,
                "max_pages": OCR_MAX_PAGES,
                "max_file_mb": OCR_MAX_FILE_MB,
                "message": "远程 OCR 未配置",
            }
            if self.enabled:
                try:
                    response = requests.get(_health_url(self.api_url), timeout=min(10, OCR_TIMEOUT))
                    body = response.json() if response.content else {}
                    response.raise_for_status()
                    healthy = int(body.get("errorCode", 0)) == 0
                    payload.update(
                        healthy=healthy,
                        message=str(body.get("errorMsg") or ("Healthy" if healthy else "OCR 服务异常")),
                    )
                except Exception as exc:
                    payload["message"] = f"远程 OCR 不可用：{exc}"
            self._health_cache = payload
            self._health_checked_at = now
            return dict(payload)

    def extract_pdf(self, path: Path) -> Dict:
        path = Path(path)
        if not self.enabled:
            return self._failure("远程 PaddleOCR 未启用")
        file_sha256 = _sha256_file(path)
        cache_path = self.cache_dir / f"{file_sha256}.json"
        cached = self._read_cache(cache_path)
        if cached:
            return {**cached, "cached": True}

        try:
            pdf_bytes, total_pages, selected_pages = _limited_pdf_bytes(path, OCR_MAX_PAGES)
        except Exception as exc:
            return self._failure(f"准备 OCR PDF 失败：{exc}")
        if len(pdf_bytes) > OCR_MAX_FILE_MB * 1024 * 1024:
            return self._failure(f"OCR PDF 超过 {OCR_MAX_FILE_MB} MB 限制")

        request_payload = {
            "file": base64.b64encode(pdf_bytes).decode("ascii"),
            "fileType": 0,
            "visualize": False,
            "prettifyMarkdown": True,
            "restructurePages": False,
            "mergeTables": False,
        }
        try:
            with self._semaphore:
                response = requests.post(self.api_url, json=request_payload, timeout=OCR_TIMEOUT)
            body = response.json()
            response.raise_for_status()
            if int(body.get("errorCode", 0)) != 0:
                raise RuntimeError(str(body.get("errorMsg") or "PaddleOCR 返回错误"))
            results = (body.get("result") or {}).get("layoutParsingResults") or []
            page_texts = [str((item.get("markdown") or {}).get("text") or "") for item in results]
            text = "\n\n".join(page_texts)
            characters = len("".join(text.split()))
            extracted_pages = sum(1 for value in page_texts if len("".join(value.split())) >= 40)
            scanned_pages = len(page_texts)
            coverage = round(extracted_pages / max(1, scanned_pages), 4)
            if characters < 1500 or extracted_pages == 0:
                return self._failure("PaddleOCR 返回的正文文字不足")
            quality = "complete" if characters >= 5000 and coverage >= 0.60 else "partial"
            result = {
                "text": text,
                "focus_text": _focus_markdown(text),
                "page_texts": page_texts,
                "identity_text": "\n".join(page_texts[:2]),
                "total_pages": total_pages,
                "scanned_pages": scanned_pages,
                "extracted_pages": extracted_pages,
                "characters": characters,
                "coverage": coverage,
                "quality": quality,
                "error": "" if quality == "complete" else "OCR 正文较短，自动结论需谨慎",
                "source": "remote_paddleocr_vl",
                "selected_pages": selected_pages,
                "cached": False,
                "cache_version": OCR_CACHE_VERSION,
            }
            result = sanitize_unicode(result)
            self._write_cache(cache_path, result)
            return result
        except Exception as exc:
            return self._failure(f"远程 PaddleOCR 调用失败：{exc}")

    def _read_cache(self, cache_path: Path) -> Dict | None:
        try:
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            if payload.get("cache_version") == OCR_CACHE_VERSION and payload.get("text"):
                return sanitize_unicode(payload)
        except (OSError, ValueError, TypeError):
            pass
        return None

    def _write_cache(self, cache_path: Path, payload: Dict) -> None:
        temporary = cache_path.with_suffix(f".{threading.get_ident()}.tmp")
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            safe_payload = sanitize_unicode(payload)
            temporary.write_text(json.dumps(safe_payload, ensure_ascii=False), encoding="utf-8")
            os.replace(temporary, cache_path)
        except (OSError, UnicodeError, ValueError, TypeError):
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    @staticmethod
    def _failure(message: str) -> Dict:
        return {
            "text": "",
            "focus_text": "",
            "page_texts": [],
            "identity_text": "",
            "total_pages": 0,
            "scanned_pages": 0,
            "extracted_pages": 0,
            "characters": 0,
            "coverage": 0.0,
            "quality": "ocr_required",
            "error": message,
            "source": "remote_paddleocr_vl",
            "selected_pages": [],
            "cached": False,
            "cache_version": OCR_CACHE_VERSION,
        }


def _limited_pdf_bytes(path: Path, max_pages: int) -> tuple[bytes, int, list[int]]:
    raw = path.read_bytes()
    if PdfReader is None or PdfWriter is None:
        return raw, 0, []
    reader = PdfReader(io.BytesIO(raw), strict=False)
    total_pages = len(reader.pages)
    selected_pages = _selected_page_indexes(total_pages, max_pages)
    if len(selected_pages) >= total_pages:
        return raw, total_pages, [index + 1 for index in selected_pages]
    writer = PdfWriter()
    for index in selected_pages:
        writer.add_page(reader.pages[index])
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue(), total_pages, [index + 1 for index in selected_pages]


def _selected_page_indexes(total_pages: int, max_pages: int) -> list[int]:
    if total_pages <= 0:
        return []
    if total_pages <= max_pages:
        return list(range(total_pages))
    first_count = min(8, max_pages)
    last_count = min(4, max(0, max_pages - first_count))
    selected = set(range(first_count))
    selected.update(range(max(first_count, total_pages - last_count), total_pages))
    remaining = max_pages - len(selected)
    if remaining > 0:
        start = first_count
        end = max(start, total_pages - last_count - 1)
        for position in range(1, remaining + 1):
            index = start + round((end - start) * position / (remaining + 1))
            selected.add(min(total_pages - 1, index))
    return sorted(selected)[:max_pages]


def _focus_markdown(text: str) -> str:
    """Keep method/result/discussion/conclusion sections from OCR Markdown."""
    focus_pattern = re.compile(
        r"\b(materials?\s+and\s+methods?|methods?|methodology|results?|discussion|conclusions?|experimental)\b|"
        r"材料与方法|方法|结果|讨论|结论",
        re.IGNORECASE,
    )
    stop_pattern = re.compile(r"\b(references|bibliography|acknowledg(?:e)?ments?)\b|参考文献|致谢", re.IGNORECASE)
    selected = []
    in_focus = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        heading = re.sub(r"^[#\s\d.、]+", "", line).strip()
        looks_like_heading = line.startswith("#") or len(heading) <= 70
        if looks_like_heading and stop_pattern.search(heading):
            in_focus = False
            continue
        if looks_like_heading and focus_pattern.search(heading):
            in_focus = True
            continue
        if in_focus:
            selected.append(raw_line)
    return "\n".join(selected)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
