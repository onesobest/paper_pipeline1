"""Targeted repair of legacy false identity-mismatch audit results."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Dict

from .doi_parser import normalize_doi
from .metadata import _online_record, _pdf_record, load_metadata_audit_index
from .quality import validate_pdf_identity
from .text_safety import sanitize_unicode


class IdentityReverifyRunner:
    """Recheck only existing mismatch rows, never walk the PDF library again."""

    def __init__(
        self,
        store,
        quarantine_manager,
        metadata_root: Path,
        on_confirmed_mismatch: Callable[[str], object] | None = None,
        max_workers: int = 4,
    ):
        self.store = store
        self.quarantine_manager = quarantine_manager
        self.metadata_root = Path(metadata_root)
        self.on_confirmed_mismatch = on_confirmed_mismatch
        self.max_workers = max(1, min(int(max_workers), 8))
        self._active: set[str] = set()
        self._lock = threading.RLock()

    def enqueue(self, audit_id: str, knowledge_base: str = "") -> Dict:
        with self._lock:
            if audit_id in self._active:
                return {"audit_id": audit_id, "started": False, "running": True, "total": 0}
            candidates = self.store.identity_reverify_candidates(audit_id, knowledge_base)
            if not candidates:
                return {"audit_id": audit_id, "started": False, "running": False, "total": 0}
            self._active.add(audit_id)
        thread = threading.Thread(
            target=self._run,
            args=(audit_id, knowledge_base),
            name=f"identity-reverify-{audit_id[:12]}",
            daemon=True,
        )
        thread.start()
        return {"audit_id": audit_id, "started": True, "running": True, "total": len(candidates)}

    def _run(self, audit_id: str, knowledge_base: str) -> None:
        try:
            # This intentionally reads the maintained paper_metadata directory.
            # audit_metadata is a temporary/internal cache and must not be used
            # as an identity source for historical downloads.
            metadata_index, _ = load_metadata_audit_index(self.metadata_root)
            candidates = self.store.identity_reverify_candidates(audit_id, knowledge_base)
            with ThreadPoolExecutor(max_workers=min(self.max_workers, max(1, len(candidates)))) as executor:
                futures = [
                    executor.submit(self._reverify_one, item, metadata_index)
                    for item in candidates
                ]
                for future in as_completed(futures):
                    try:
                        future.result()
                    except Exception:
                        # One unreadable PDF cannot abort the targeted batch.
                        pass
            # Only the remaining high-confidence DOI-B rows are eligible for
            # the existing official/OA replacement downloader.
            if self.on_confirmed_mismatch:
                try:
                    self.on_confirmed_mismatch(audit_id)
                except Exception:
                    pass
        finally:
            with self._lock:
                self._active.discard(audit_id)

    def _reverify_one(self, item: Dict, metadata_index: Dict[tuple[str, str], Dict]) -> None:
        item_id = int(item["id"])
        expected_doi = str(item.get("expected_doi") or "").strip()
        knowledge_base = str(item.get("knowledge_base") or "")
        # DOI keys in historical spreadsheets may contain URL prefixes,
        # whitespace, or different casing; use the same canonical form as
        # the metadata index before looking it up.
        metadata_key = normalize_doi(expected_doi).lower()
        metadata = metadata_index.get((knowledge_base, metadata_key)) or {}
        canonical_title = str(metadata.get("title") or item.get("canonical_title") or "")
        source = Path(item.get("quarantine_path") or item.get("pdf_path") or "").resolve()
        self.store.mark_identity_reverify_running(item_id)
        if not source.is_file():
            self.store.set_identity_repair_state(item_id, "unverified", "PDF evidence file is not available for re-verification")
            return

        foreign_title_cache: Dict[str, str] = {}

        def foreign_title(doi: str) -> str:
            key = str(doi or "").lower()
            if key not in foreign_title_cache:
                try:
                    foreign_title_cache[key] = str((_online_record(self.store, doi) or {}).get("title") or "")
                except Exception:
                    foreign_title_cache[key] = ""
            return foreign_title_cache[key]

        try:
            pdf_record = _pdf_record(source)
            identity = validate_pdf_identity(
                source,
                expected_doi,
                canonical_title,
                pdf_text=str(pdf_record.get("_pdf_text") or ""),
                pdf_record=pdf_record,
                foreign_title_lookup=foreign_title,
            )
            state = str(identity.get("status") or "unverified")
            reason = sanitize_unicode(str(identity.get("reason") or ""))

            if state in {"passed", "unverified"}:
                restored_path = source
                record_id = item.get("quarantine_record_id")
                if record_id:
                    restored = self.quarantine_manager.restore(int(record_id), "automatic identity re-verification")
                    restored_path = Path(restored["restored_path"]).resolve()
                audit_status = "passed" if state == "passed" else "identity_unverified"
                self.store.complete_identity_reverification(
                    item_id,
                    restored_path,
                    identity,
                    audit_status,
                    reason,
                )
                return

            # A high-confidence DOI B stays in Identity mismatch as evidence.
            if not item.get("quarantine_record_id"):
                self.quarantine_manager.quarantine(
                    item_id,
                    "automatic identity re-verification",
                    allow_identity=True,
                )
                latest = self.store.latest_quarantine_record_for_audit_item(item_id) or {}
                source = Path(latest.get("quarantine_path") or source).resolve()
            self.store.complete_identity_reverification(
                item_id,
                source,
                identity,
                "identity_mismatch",
                reason,
            )
        except Exception as exc:
            self.store.set_identity_repair_state(item_id, "unverified", sanitize_unicode(str(exc)))
