"""Fast, filesystem-backed PDF totals for the management UI."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Dict, Optional

from .library_profile import KNOWLEDGE_BASE_DIRS


PDF_STATS_REFRESH_SECONDS = max(
    5,
    int(os.environ.get("PAPER_PIPELINE_PDF_STATS_REFRESH_SECONDS", "30")),
)


class PdfLibraryStats:
    """Cache actual PDF paths and periodically reconcile manual file deletions."""

    def __init__(self, pdf_root: Path, refresh_seconds: int = PDF_STATS_REFRESH_SECONDS):
        self.pdf_root = Path(pdf_root)
        self.pdf_roots = {self.pdf_root.resolve(strict=False)}
        self.refresh_seconds = max(0, int(refresh_seconds))
        self._paths: Dict[str, set[str]] = {key: set() for key in KNOWLEDGE_BASE_DIRS}
        self._last_scanned_at = 0.0
        self._initialized = False
        self._scan_in_progress = False
        self._lock = threading.RLock()

    def register_root(self, pdf_root: Path) -> None:
        root = Path(pdf_root).resolve(strict=False)
        with self._lock:
            if root not in self.pdf_roots:
                self.pdf_roots.add(root)
                self._last_scanned_at = 0.0

    def snapshot(self, force: bool = False, background: bool = False) -> Dict[str, int | float | str | bool]:
        should_scan = False
        with self._lock:
            now = time.time()
            expired = not self._initialized or now - self._last_scanned_at >= self.refresh_seconds
            if (force or expired) and not self._scan_in_progress:
                self._scan_in_progress = True
                should_scan = True
            current = self._snapshot_locked()

        if should_scan and background:
            threading.Thread(
                target=self._scan_and_commit,
                daemon=True,
                name="pdf-library-stats",
            ).start()
            return current
        if should_scan:
            self._scan_and_commit()
            with self._lock:
                return self._snapshot_locked()
        return current

    def record_pdf(self, pdf_path: Optional[str | Path]) -> None:
        """Reflect a newly downloaded PDF immediately without waiting for a rescan."""
        location = self._classify_pdf(pdf_path)
        if location is None:
            return
        knowledge_base, normalized_path = location
        if not Path(normalized_path).is_file():
            return
        with self._lock:
            if self._initialized:
                self._paths[knowledge_base].add(normalized_path)

    def discard_pdf(self, pdf_path: Optional[str | Path]) -> None:
        """Remove a known missing path immediately; periodic scans remain authoritative."""
        location = self._classify_pdf(pdf_path)
        if location is None:
            return
        knowledge_base, normalized_path = location
        with self._lock:
            self._paths[knowledge_base].discard(normalized_path)

    def _scan_and_commit(self) -> None:
        scanned: Dict[str, set[str]] = {key: set() for key in KNOWLEDGE_BASE_DIRS}
        try:
            with self._lock:
                roots = list(self.pdf_roots)
            for root in roots:
                for knowledge_base, directory_name in KNOWLEDGE_BASE_DIRS.items():
                    directory = root / directory_name
                    if not directory.is_dir():
                        continue
                    for parent, _, filenames in os.walk(directory):
                        for filename in filenames:
                            if not filename.lower().endswith(".pdf"):
                                continue
                            scanned[knowledge_base].add(str((Path(parent) / filename).resolve(strict=False)))
            with self._lock:
                self._paths = scanned
                self._last_scanned_at = time.time()
                self._initialized = True
        finally:
            with self._lock:
                self._scan_in_progress = False

    def _snapshot_locked(self) -> Dict[str, int | float | str | bool]:
        counts = {key: len(self._paths[key]) for key in KNOWLEDGE_BASE_DIRS}
        return {
            **counts,
            "total": sum(counts.values()),
            "source": "filesystem" if self._initialized else "initializing",
            "last_scanned_at": self._last_scanned_at,
            "scanning": self._scan_in_progress,
        }

    def _classify_pdf(self, pdf_path: Optional[str | Path]) -> Optional[tuple[str, str]]:
        if not pdf_path:
            return None
        path = Path(pdf_path)
        if path.suffix.lower() != ".pdf":
            return None
        normalized = path.resolve(strict=False)
        with self._lock:
            roots = list(self.pdf_roots)
        relative = None
        for root in roots:
            try:
                relative = normalized.relative_to(root)
                break
            except ValueError:
                continue
        if relative is None:
            return None
        if not relative.parts:
            return None
        directory_to_key = {directory: key for key, directory in KNOWLEDGE_BASE_DIRS.items()}
        knowledge_base = directory_to_key.get(relative.parts[0])
        if not knowledge_base:
            return None
        return knowledge_base, str(normalized)
