"""Background repair for PDFs whose content does not match the requested DOI."""

from __future__ import annotations

import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Dict

from .downloader import download_via_identity_repair
from .quality import validate_pdf_identity
from .text_safety import sanitize_unicode


class IdentityRepairRunner:
    """Fetch verified replacement PDFs without ever changing the requested DOI."""

    def __init__(
        self,
        store,
        quarantine_manager,
        check_root: Path,
        on_repaired: Callable[[str], object] | None = None,
        max_workers: int = 4,
    ):
        self.store = store
        self.quarantine_manager = quarantine_manager
        self.check_root = Path(check_root).resolve()
        self.on_repaired = on_repaired
        self.max_workers = max(1, min(int(max_workers), 8))
        self._active: set[str] = set()
        self._lock = threading.RLock()

    def enqueue(self, audit_id: str, knowledge_base: str = "") -> Dict:
        with self._lock:
            if audit_id in self._active:
                return {"audit_id": audit_id, "started": False, "running": True, "total": 0}
            candidates = self.store.identity_repair_candidates(audit_id, knowledge_base)
            if not candidates:
                return {"audit_id": audit_id, "started": False, "running": False, "total": 0}
            self._active.add(audit_id)
        thread = threading.Thread(
            target=self._run,
            args=(audit_id, knowledge_base),
            name=f"identity-repair-{audit_id[:12]}",
            daemon=True,
        )
        thread.start()
        return {"audit_id": audit_id, "started": True, "running": True, "total": len(candidates)}

    def _run(self, audit_id: str, knowledge_base: str) -> None:
        repaired_jobs: set[str] = set()
        try:
            candidates = self.store.identity_repair_candidates(audit_id, knowledge_base)
            with ThreadPoolExecutor(max_workers=min(self.max_workers, max(1, len(candidates)))) as executor:
                futures = [executor.submit(self._repair_one, item) for item in candidates]
                for future in as_completed(futures):
                    try:
                        job_id = future.result()
                        if job_id:
                            repaired_jobs.add(job_id)
                    except Exception:
                        # Per-item state is recorded by _repair_one.  A worker
                        # must never stop repair attempts for the other PDFs.
                        pass
            if self.on_repaired:
                for job_id in repaired_jobs:
                    try:
                        self.on_repaired(job_id)
                    except Exception:
                        pass
        finally:
            with self._lock:
                self._active.discard(audit_id)

    def _repair_one(self, item: Dict) -> str:
        item_id = int(item["id"])
        expected_doi = str(item.get("expected_doi") or "").strip()
        if not expected_doi:
            self.store.set_identity_repair_state(item_id, "failed", "Missing expected DOI; automatic replacement skipped")
            return ""

        original = Path(item.get("original_path") or item.get("pdf_path") or "").resolve()
        temporary = original.with_name(f".{original.stem}.identity-repair-{item_id}.pdf")
        self.store.set_identity_repair_state(item_id, "running", "Searching PMC, Europe PMC and official/OA sources")
        try:
            # The wrong PDF must first be retained as evidence.  Most new
            # mismatches have already been auto-routed; this also supports old
            # audit records that predate automatic routing.
            if not item.get("quarantine_path"):
                moved = self.quarantine_manager.quarantine(
                    item_id,
                    "Automatic identity repair evidence retention",
                    allow_identity=True,
                )
                original = Path(moved["original_path"]).resolve()
                temporary = original.with_name(f".{original.stem}.identity-repair-{item_id}.pdf")

            if not original.parent.exists():
                raise FileNotFoundError(f"original PDF directory is unavailable: {original.parent}")
            temporary.unlink(missing_ok=True)
            result = download_via_identity_repair(expected_doi, temporary)
            if result.status != "success" or not temporary.is_file():
                self.store.set_identity_repair_state(
                    item_id, "failed", sanitize_unicode(result.error or "No source returned a valid replacement PDF")
                )
                temporary.unlink(missing_ok=True)
                return ""

            identity = validate_pdf_identity(
                temporary,
                expected_doi,
                str(item.get("canonical_title") or ""),
            )
            identity_status = str(identity.get("status") or "")
            if identity_status == "passed":
                if original.exists():
                    # Do not replace a file if a user restored it meanwhile.
                    temporary.unlink(missing_ok=True)
                    self.store.set_identity_repair_state(item_id, "failed", "Original location is occupied; replacement was not overwritten")
                    return ""
                temporary.replace(original)
                source = str(result.source or "official/OA source")
                return self.store.complete_identity_repair(
                    item_id,
                    original,
                    identity,
                    f"Verified replacement downloaded from {source}; original DOI retained",
                )

            if identity_status == "manual_review":
                candidate_dir = self.check_root / "identity_repair_candidates" / str(item.get("audit_job_id") or "unknown")
                candidate_dir.mkdir(parents=True, exist_ok=True)
                candidate_path = candidate_dir / f"{item_id}_{original.name}"
                index = 1
                while candidate_path.exists():
                    candidate_path = candidate_dir / f"{item_id}_{index}_{original.name}"
                    index += 1
                shutil.move(str(temporary), str(candidate_path))
                self.store.set_identity_repair_state(
                    item_id,
                    "manual_review",
                    f"Replacement has no confirmed DOI but title is close; candidate saved to {candidate_path}",
                )
                return ""

            temporary.unlink(missing_ok=True)
            self.store.set_identity_repair_state(
                item_id,
                "failed",
                "Replacement still belongs to another DOI or has an unrelated title",
            )
            return ""
        except Exception as exc:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            self.store.set_identity_repair_state(item_id, "failed", sanitize_unicode(str(exc)))
            return ""
