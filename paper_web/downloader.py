import concurrent.futures
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import requests

try:
    import pymupdf
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
except Exception:  # pragma: no cover - optional runtime dependency
    pymupdf = None


DEFAULT_WORKERS = int(os.environ.get("PAPER_PIPELINE_WORKERS", "16"))
DOWNLOAD_TIMEOUT = int(os.environ.get("PAPER_PIPELINE_DOWNLOAD_TIMEOUT", "60"))
DIRECT_GET_ATTEMPTS = int(os.environ.get("PAPER_PIPELINE_DIRECT_GET_ATTEMPTS", "2"))
MAX_SCIHUB_URLS = int(os.environ.get("PAPER_PIPELINE_MAX_SCIHUB_URLS", "0"))
SCIHUB_MIRROR_LIMIT = int(os.environ.get("PAPER_PIPELINE_SCIHUB_MIRROR_LIMIT", "0"))
SCIHUB_RETRY_BACKOFF = float(os.environ.get("PAPER_PIPELINE_SCIHUB_RETRY_BACKOFF", "2"))
SCIHUB_SWITCH_MIN_ATTEMPTS = int(os.environ.get("PAPER_PIPELINE_SCIHUB_SWITCH_MIN_ATTEMPTS", "3"))
MIN_VALID_PDF_PAGES = int(os.environ.get("PAPER_PIPELINE_MIN_VALID_PDF_PAGES", "3"))
OPENALEX_TIMEOUT = int(os.environ.get("PAPER_PIPELINE_OPENALEX_TIMEOUT", "20"))
OPENALEX_WORKERS = int(os.environ.get("PAPER_PIPELINE_OPENALEX_WORKERS", "16"))
LIBRARY_TIMEOUT = int(os.environ.get("PAPER_PIPELINE_LIBRARY_TIMEOUT", "45"))
LIBRARY_WORKERS = int(os.environ.get("PAPER_PIPELINE_LIBRARY_WORKERS", "1"))
CONTACT_EMAIL = os.environ.get("PAPER_PIPELINE_CONTACT_EMAIL", "paper-pipeline@example.local")
PLAYWRIGHT_HEADLESS = os.environ.get("PAPER_PIPELINE_PLAYWRIGHT_HEADLESS", "1").lower() not in {
    "0",
    "false",
    "no",
    "off",
}
PLAYWRIGHT_EXECUTABLE = os.environ.get("PAPER_PIPELINE_PLAYWRIGHT_EXECUTABLE", "")
PLAYWRIGHT_PROFILE_DIR = Path(
    os.environ.get("PAPER_PIPELINE_BROWSER_PROFILE_DIR", Path.cwd() / "data" / "browser_profile")
)
PLAYWRIGHT_STORAGE_STATE = Path(
    os.environ.get("PAPER_PIPELINE_PLAYWRIGHT_STORAGE_STATE", PLAYWRIGHT_PROFILE_DIR / "storage_state.json")
)
USE_PROXY = os.environ.get("PAPER_PIPELINE_USE_PROXY", "1").lower() not in {"0", "false", "no", "off"}
USE_SCIDOWNL_FALLBACK = os.environ.get("PAPER_PIPELINE_USE_SCIDOWNL_FALLBACK", "0").lower() in {
    "1",
    "true",
    "yes",
    "on",
}
USE_OPENALEX_FALLBACK = os.environ.get("PAPER_PIPELINE_USE_OPENALEX_FALLBACK", "1").lower() in {
    "1",
    "true",
    "yes",
    "on",
}
USE_LIBRARY_FALLBACK = os.environ.get("PAPER_PIPELINE_USE_LIBRARY_FALLBACK", "0").lower() in {
    "1",
    "true",
    "yes",
    "on",
}
SCIDOWNL_LOCK = threading.Lock()


def _normalize_scihub_url(url: str) -> str:
    url = url.strip()
    if not url:
        return ""
    if not re.match(r"^https?://", url, flags=re.IGNORECASE):
        url = f"https://{url}"
    return url.rstrip("/") + "/"


SCIHUB_URLS = [
    url.strip()
    for url in os.environ.get(
        "PAPER_PIPELINE_SCIHUB_URLS",
        ",".join(
            [
                "https://www.sci-hub.su/",
                "https://sci-hub.ru/",
                "https://sci-hub.st/",
                "https://sci-hub.se/",
                "https://sci-hub.wf/",
                "https://sci-hub.ee/",
                "https://sci-hub.shop/",
                "https://sci-hub.mksa.top/",
                "https://sci-hub.ren/",
                "https://sci-hub.red/",
                "https://sci-hub.box/",
                "https://sci-hub.sg/",
                "https://www.sci-hub.jp/",
                "https://www.sci-hub.st/",
                "https://www.sci-hub.ru/",
                "https://www.sci-hub.box/",
                "https://www.sci-hub.red/",
                "https://www.sci-hub.in/",
                "https://www.sci-hub.ren/",
                "https://www.sci-hub.ee/",
                "https://www.sci-hub.vg/",
                "https://www.sci-hub.al/",
                "https://www.pismin.com/",
                "https://www.tesble.com/",
                "https://www.wellesu.com/",
                "https://sci-hub.usualwant.com/",
                "https://sci-hub.sidesgame.com/",
            ]
        ),
    ).split(",")
    if url.strip()
]
if MAX_SCIHUB_URLS > 0:
    SCIHUB_URLS = SCIHUB_URLS[:MAX_SCIHUB_URLS]
SCIHUB_URLS = list(dict.fromkeys(_normalize_scihub_url(url) for url in SCIHUB_URLS))
PROXY_SERVICE_URL = os.environ.get(
    "IPIDEA_PROXY_URL",
    "http://api.proxy.ipidea.io/getProxyIp?num={num}&tag=static_balance&return_type=txt&lb=1&sb=0&flow=1&protocol=http",
)


class SciHubMirrorPool:
    def __init__(self, urls: Iterable[str], switch_min_attempts: int = 3):
        self.urls = [url for url in urls if url]
        self.switch_min_attempts = max(1, switch_min_attempts)
        self.active_index = 0
        self.stats = {url: {"attempts": 0, "success": 0} for url in self.urls}
        self._lock = threading.Lock()

    def urls_for_request(self) -> List[str]:
        with self._lock:
            if not self.urls:
                return []
            ordered = self.urls[self.active_index :] + self.urls[: self.active_index]
            if SCIHUB_MIRROR_LIMIT > 0:
                return ordered[:SCIHUB_MIRROR_LIMIT]
            return ordered

    def record_result(self, url: str, success: bool) -> None:
        with self._lock:
            if url not in self.stats:
                return
            self.stats[url]["attempts"] += 1
            if success:
                self.stats[url]["success"] += 1
                self.active_index = self.urls.index(url)
                return
            active_url = self.urls[self.active_index]
            active_stats = self.stats[active_url]
            if (
                url == active_url
                and active_stats["success"] == 0
                and active_stats["attempts"] >= self.switch_min_attempts
            ):
                self.active_index = (self.active_index + 1) % len(self.urls)

    def snapshot(self) -> List[Dict[str, object]]:
        with self._lock:
            return [
                {
                    "url": url,
                    "attempts": self.stats[url]["attempts"],
                    "success": self.stats[url]["success"],
                    "active": int(index == self.active_index),
                }
                for index, url in enumerate(self.urls)
            ]


SCIHUB_MIRROR_POOL = SciHubMirrorPool(SCIHUB_URLS, SCIHUB_SWITCH_MIN_ATTEMPTS)


@dataclass
class DownloadResult:
    status: str
    pdf_path: Optional[Path] = None
    error: str = ""
    source: str = ""


def doi_to_pdf_name(doi: str, sequence: int | None = None) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in doi)
    suffix = int(sequence) if sequence is not None else 0
    return f"{safe[:120]}_{suffix}.pdf"


def fetch_proxies(count: int) -> List[Dict[str, str]]:
    if not USE_PROXY:
        return []

    url = PROXY_SERVICE_URL.format(num=count)
    try:
        with urllib.request.urlopen(url, timeout=15) as response:
            text = response.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, ValueError):
        return []

    proxies = []
    for line in text.replace("\r\n", "\n").splitlines():
        proxy = line.strip()
        if proxy:
            proxies.append({"http": f"http://{proxy}", "https": f"http://{proxy}"})
    return proxies


def download_many(
    items: Iterable[Dict],
    output_dir: Path,
    on_start,
    on_done,
    max_workers: Optional[int] = DEFAULT_WORKERS,
    download_func=None,
    should_stop=None,
) -> None:
    items = list(items)
    if not items:
        return

    if download_func is None:
        download_func = download_one_scihub

    output_dir.mkdir(parents=True, exist_ok=True)
    if max_workers is None:
        max_workers = DEFAULT_WORKERS
    worker_count = max(1, min(max_workers, len(items)))
    proxies = fetch_proxies(worker_count)

    with concurrent.futures.ThreadPoolExecutor(max_workers=worker_count) as executor:
        item_iter = iter(enumerate(items))
        futures = set()

        for _ in range(worker_count):
            if should_stop and should_stop():
                break
            try:
                index, item = next(item_iter)
            except StopIteration:
                break
            proxy = proxies[index % len(proxies)] if proxies else None
            futures.add(executor.submit(_download_item, item, output_dir, proxy, on_start, on_done, download_func))

        while futures:
            done, futures = concurrent.futures.wait(
                futures,
                return_when=concurrent.futures.FIRST_COMPLETED,
            )
            for future in done:
                try:
                    future.result()
                except Exception as exc:
                    print(f"Download worker failed without stopping queue: {exc}", flush=True)
                if should_stop and should_stop():
                    continue
                try:
                    index, item = next(item_iter)
                except StopIteration:
                    continue
                proxy = proxies[index % len(proxies)] if proxies else None
                futures.add(executor.submit(_download_item, item, output_dir, proxy, on_start, on_done, download_func))


def _download_item(
    item: Dict,
    output_dir: Path,
    proxy: Optional[Dict[str, str]],
    on_start,
    on_done,
    download_func,
) -> DownloadResult:
    try:
        on_start(item)
    except Exception as exc:
        print(f"Failed to mark item {item.get('id')} as downloading: {exc}", flush=True)
    try:
        result = download_func(item["doi"], output_dir, proxy, item.get("sequence"))
    except Exception as exc:
        result = DownloadResult(status="failed", error=str(exc))
    try:
        on_done(item, result)
    except Exception as exc:
        print(f"Failed to save result for item {item.get('id')}: {exc}", flush=True)
    return result


def download_one_scihub(
    doi: str,
    output_dir: Path,
    proxy: Optional[Dict[str, str]],
    sequence: int | None = None,
) -> DownloadResult:
    output_path = output_dir / doi_to_pdf_name(doi, sequence)
    if output_path.exists() and is_valid_pdf(output_path):
        return DownloadResult(status="success", pdf_path=output_path)

    scidownl = find_scidownl() if USE_SCIDOWNL_FALLBACK else None

    last_error = ""
    last_broken_error = ""
    active_proxy = proxy
    saw_process_timeout = False
    attempted_urls = []
    scihub_urls = SCIHUB_MIRROR_POOL.urls_for_request()
    if not scihub_urls:
        return DownloadResult(status="failed", error="未配置 Sci-Hub 镜像网址")

    for scihub_url in scihub_urls:
        attempted_urls.append(scihub_url)
        direct_result = download_via_direct_get(doi, output_path, scihub_url)
        if direct_result.status == "success":
            SCIHUB_MIRROR_POOL.record_result(scihub_url, success=True)
            return direct_result
        SCIHUB_MIRROR_POOL.record_result(scihub_url, success=False)
        if direct_result.status == "broken":
            last_broken_error = direct_result.error
        last_error = direct_result.error

        if not USE_SCIDOWNL_FALLBACK:
            continue
        if not scidownl:
            last_error = "没有找到 scidownl 命令，无法执行 scidownl 兜底下载"
            continue

        command = [
            scidownl,
            "download",
            "--doi",
            doi,
            "--out",
            str(output_path),
            "--scihub-url",
            scihub_url,
        ]
        if active_proxy:
            command.extend(["--proxy", "https=" + active_proxy["https"]])

        try:
            with SCIDOWNL_LOCK:
                result = subprocess.run(
                    command,
                    check=False,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    timeout=DOWNLOAD_TIMEOUT,
                )
        except subprocess.TimeoutExpired:
            saw_process_timeout = True
            last_error = f"{scihub_url} 下载超过 {DOWNLOAD_TIMEOUT} 秒"
            continue

        stdout = result.stdout.strip()
        stderr = result.stderr.strip()
        last_error = stderr or stdout

        if _no_pdf_found(stderr):
            last_error = f"{scihub_url} 未找到 PDF 标签"
            continue

        if _looks_like_proxy_error(stderr):
            if USE_PROXY:
                new_proxies = fetch_proxies(1)
                active_proxy = new_proxies[0] if new_proxies else None
            last_error = f"{scihub_url} 返回代理/访问错误"
            continue

        if result.returncode == 0 and (stdout or output_path.exists()):
            if is_valid_pdf(output_path):
                SCIHUB_MIRROR_POOL.record_result(scihub_url, success=True)
                return DownloadResult(status="success", pdf_path=output_path)
            last_broken_error = "PDF 文件无法打开或内容不完整"
            continue

        if output_path.exists() and is_valid_pdf(output_path):
            SCIHUB_MIRROR_POOL.record_result(scihub_url, success=True)
            return DownloadResult(status="success", pdf_path=output_path)

    if last_broken_error:
        return DownloadResult(status="broken", pdf_path=output_path, error=last_broken_error)
    if saw_process_timeout and not last_error:
        return DownloadResult(status="timeout", error=f"所有 Sci-Hub 域名均超过 {DOWNLOAD_TIMEOUT} 秒")
    return DownloadResult(
        status="failed",
        error=f"未下载到 PDF；已尝试 {', '.join(attempted_urls)}；最后错误：{_compact_error(last_error)}",
    )


def download_one_openalex(
    doi: str,
    output_dir: Path,
    proxy: Optional[Dict[str, str]] = None,
    sequence: int | None = None,
) -> DownloadResult:
    del proxy
    output_path = output_dir / doi_to_pdf_name(doi, sequence)
    if output_path.exists() and is_valid_pdf(output_path):
        return DownloadResult(status="success", pdf_path=output_path)
    return download_via_openalex(doi, output_path)


def download_one_library(
    doi: str,
    output_dir: Path,
    proxy: Optional[Dict[str, str]] = None,
    sequence: int | None = None,
) -> DownloadResult:
    del proxy
    output_path = output_dir / doi_to_pdf_name(doi, sequence)
    if output_path.exists() and is_valid_pdf(output_path):
        return DownloadResult(status="success", pdf_path=output_path)
    return download_via_library_page(doi, output_path)


download_one = download_one_scihub


def download_via_direct_get(doi: str, output_path: Path, scihub_url: str) -> DownloadResult:
    target_url = urllib.parse.urljoin(scihub_url, doi)
    last_error = ""
    attempts = max(1, DIRECT_GET_ATTEMPTS)
    for attempt_index in range(attempts):
        try:
            html_bytes, final_url, content_type = _fetch_url(target_url, timeout=DOWNLOAD_TIMEOUT)
        except Exception as exc:
            last_error = f"{scihub_url} GET DOI 页面失败：{exc}"
            if not _is_retryable_request_error(exc) or attempt_index >= attempts - 1:
                break
            time.sleep(SCIHUB_RETRY_BACKOFF * (attempt_index + 1))
            continue

        if _looks_like_pdf_bytes(html_bytes, content_type):
            output_path.write_bytes(html_bytes)
            valid, error = validate_pdf(output_path)
            if valid:
                return DownloadResult(status="success", pdf_path=output_path)
            return DownloadResult(status="broken", pdf_path=output_path, error=error)

        html = html_bytes.decode("utf-8", errors="replace")
        pdf_url = _extract_pdf_url(html, final_url)
        if not pdf_url:
            last_error = f"{scihub_url} GET 页面未找到 PDF 链接"
            break

        try:
            pdf_bytes, _, pdf_content_type = _fetch_url(pdf_url, referer=final_url, timeout=DOWNLOAD_TIMEOUT)
        except Exception as exc:
            last_error = f"{scihub_url} PDF 链接下载失败：{exc}"
            if not _is_retryable_request_error(exc) or attempt_index >= attempts - 1:
                break
            time.sleep(SCIHUB_RETRY_BACKOFF * (attempt_index + 1))
            continue

        if not _looks_like_pdf_bytes(pdf_bytes, pdf_content_type):
            last_error = f"{scihub_url} PDF 链接返回的不是 PDF"
            break

        output_path.write_bytes(pdf_bytes)
        valid, error = validate_pdf(output_path)
        if valid:
            return DownloadResult(status="success", pdf_path=output_path)
        return DownloadResult(status="broken", pdf_path=output_path, error=error)

    return DownloadResult(status="failed", error=last_error or f"{scihub_url} GET 页面未找到 PDF 链接")


def _download_via_openalex_legacy(doi: str, output_path: Path) -> DownloadResult:
    candidates = []
    errors = []

    try:
        work = _get_openalex_work(doi)
    except Exception as exc:
        work = None
        errors.append(f"OpenAlex 查询失败：{exc}")

    if work:
        candidates.extend(_openalex_pdf_candidates(work))
    else:
        errors.append("OpenAlex 没有找到 DOI")

    for source_name, fetcher in (
        ("Unpaywall", _unpaywall_pdf_candidates),
        ("Crossref", _crossref_pdf_candidates),
        ("Semantic Scholar", _semantic_scholar_pdf_candidates),
    ):
        try:
            source_candidates = fetcher(doi)
            if source_candidates:
                candidates.extend(source_candidates)
            else:
                errors.append(f"{source_name} 没有提供 PDF 链接")
        except Exception as exc:
            errors.append(f"{source_name} 查询失败：{exc}")

    pmc_result = download_via_europe_pmc(doi, output_path)
    if pmc_result.status == "success":
        return pmc_result
    if pmc_result.error:
        errors.append(pmc_result.error)

    candidates = _dedupe_urls([*candidates, _doi_url(doi)])
    if not candidates:
        return DownloadResult(status="failed", error=_join_errors(errors) or "OA 数据源没有提供 PDF 链接")

    for pmcid in _pmcids_from_candidates(candidates):
        result = download_via_pmc_oa(pmcid, output_path)
        if result.status == "success":
            return result
        if result.error:
            errors.append(result.error)

    for candidate in _prioritize_pdf_candidates(candidates):
        result = download_via_candidate_url(candidate, output_path)
        if result.status == "success":
            result.source = "OpenAlex/OA legacy"
            return result
        if result.error:
            errors.append(result.error)
    return DownloadResult(status="failed", error=_join_errors(errors) or "OA PDF 下载失败")


def download_via_openalex(doi: str, output_path: Path) -> DownloadResult:
    """Run the non-Sci-Hub fallbacks in a strict, stop-on-success order."""
    errors: List[str] = []

    # 1. OpenAlex
    try:
        work = _get_openalex_work(doi)
    except Exception as exc:
        work = None
        errors.append(f"OpenAlex query failed: {exc}")
    if work:
        result = _download_candidates("OpenAlex", _openalex_pdf_candidates(work), output_path, errors)
        if result:
            return result
    else:
        errors.append("OpenAlex did not find this DOI")

    # 2. PubMed Central (PMC)
    pmc_result = download_via_pmc(doi, output_path)
    if pmc_result.status == "success":
        return pmc_result
    if pmc_result.error:
        errors.append(pmc_result.error)

    # 3. Europe PMC
    europe_pmc_result = download_via_europe_pmc(doi, output_path)
    if europe_pmc_result.status == "success":
        europe_pmc_result.source = "Europe PMC"
        return europe_pmc_result
    if europe_pmc_result.error:
        errors.append(europe_pmc_result.error)

    # 4-6. Crossref, Semantic Scholar and DOAJ
    for source_name, fetcher in (
        ("Crossref", _crossref_pdf_candidates),
        ("Semantic Scholar", _semantic_scholar_pdf_candidates),
        ("DOAJ", _doaj_pdf_candidates),
    ):
        try:
            candidates = fetcher(doi)
        except Exception as exc:
            errors.append(f"{source_name} query failed: {exc}")
            continue
        result = _download_candidates(source_name, candidates, output_path, errors)
        if result:
            return result

    # 7. DOI official resolver, then deterministic publisher addresses.
    result = _download_candidates(
        "DOI official page",
        [_doi_url(doi)],
        output_path,
        errors,
    )
    if result:
        return result
    result = _download_candidates(
        "publisher address",
        _direct_publisher_candidates(doi),
        output_path,
        errors,
    )
    if result:
        return result

    return DownloadResult(
        status="failed",
        error=_join_errors(errors) or "All configured sources failed to provide a valid PDF",
    )


def download_via_identity_repair(doi: str, output_path: Path) -> DownloadResult:
    """Download a replacement for an identity-mismatch PDF without Sci-Hub.

    The source order deliberately favours curated/official sources.  The caller
    must still verify that the resulting PDF belongs to ``doi`` before it is
    allowed back into the formal library.
    """
    errors: List[str] = []

    # Open repositories and official metadata sources are more appropriate for
    # repairing a wrong-document response than repeating the original mirror.
    for downloader in (download_via_pmc, download_via_europe_pmc):
        result = downloader(doi, output_path)
        if result.status == "success":
            return result
        if result.error:
            errors.append(result.error)

    for source_name, fetcher in (
        ("Crossref", _crossref_pdf_candidates),
        ("DOI official page", lambda value: [_doi_url(value)]),
        ("publisher address", _direct_publisher_candidates),
    ):
        try:
            candidates = fetcher(doi)
        except Exception as exc:
            errors.append(f"{source_name} query failed: {exc}")
            continue
        result = _download_candidates(source_name, candidates, output_path, errors)
        if result:
            return result

    # Retain the remaining OA index sources as a final fallback.  Sci-Hub is
    # intentionally excluded so the same wrong source is not retried.
    try:
        work = _get_openalex_work(doi)
    except Exception as exc:
        work = None
        errors.append(f"OpenAlex query failed: {exc}")
    if work:
        result = _download_candidates("OpenAlex", _openalex_pdf_candidates(work), output_path, errors)
        if result:
            return result
    else:
        errors.append("OpenAlex did not find this DOI")

    for source_name, fetcher in (
        ("Semantic Scholar", _semantic_scholar_pdf_candidates),
        ("DOAJ", _doaj_pdf_candidates),
    ):
        try:
            candidates = fetcher(doi)
        except Exception as exc:
            errors.append(f"{source_name} query failed: {exc}")
            continue
        result = _download_candidates(source_name, candidates, output_path, errors)
        if result:
            return result

    return DownloadResult(
        status="failed",
        error=_join_errors(errors) or "No verified replacement source returned a valid PDF",
    )


def _download_candidates(
    source_name: str,
    candidates: Iterable[str],
    output_path: Path,
    errors: List[str],
) -> Optional[DownloadResult]:
    urls = _prioritize_pdf_candidates(candidates)
    if not urls:
        errors.append(f"{source_name} returned no usable URL")
        return None
    for candidate in urls:
        result = download_via_candidate_url(candidate, output_path)
        if result.status == "success":
            result.source = source_name
            return result
        errors.append(f"{source_name}: {result.error or 'download failed'}")
    return None


def download_via_pmc(doi: str, output_path: Path) -> DownloadResult:
    try:
        response = requests.get(
            "https://www.ncbi.nlm.nih.gov/pmc/utils/idconv/v1.0/",
            params={"ids": doi, "format": "json"},
            headers={"User-Agent": f"PaperPipeline/0.1 (mailto:{CONTACT_EMAIL})"},
            timeout=OPENALEX_TIMEOUT,
        )
        response.raise_for_status()
        records = response.json().get("records") or []
    except Exception as exc:
        return DownloadResult(status="failed", error=f"PMC query failed: {exc}")

    pmcids = [str(record.get("pmcid") or "") for record in records]
    pmcids = [pmcid for pmcid in pmcids if pmcid.upper().startswith("PMC")]
    if not pmcids:
        return DownloadResult(status="failed", error="PMC did not find this DOI")
    errors: List[str] = []
    for pmcid in pmcids:
        result = download_via_pmc_oa(pmcid, output_path)
        if result.status == "success":
            result.source = "PMC"
            return result
        if result.error:
            errors.append(result.error)
    return DownloadResult(status="failed", error=_join_errors(errors) or "PMC returned no usable PDF")


def _get_openalex_work(doi: str) -> Optional[Dict]:
    normalized = _doi_url(doi)
    headers = {"User-Agent": f"PaperPipeline/0.1 (mailto:{CONTACT_EMAIL})"}
    for value in (normalized, doi):
        response = requests.get(
            "https://api.openalex.org/works",
            params={"filter": f"doi:{value}", "per-page": "1"},
            headers=headers,
            timeout=OPENALEX_TIMEOUT,
        )
        response.raise_for_status()
        results = response.json().get("results") or []
        if results:
            return results[0]
    return None


def _unpaywall_pdf_candidates(doi: str) -> List[str]:
    response = requests.get(
        f"https://api.unpaywall.org/v2/{urllib.parse.quote(doi, safe='')}",
        params={"email": CONTACT_EMAIL},
        headers={"User-Agent": f"PaperPipeline/0.1 (mailto:{CONTACT_EMAIL})"},
        timeout=OPENALEX_TIMEOUT,
    )
    response.raise_for_status()
    payload = response.json()
    locations = [payload.get("best_oa_location") or {}]
    locations.extend(payload.get("oa_locations") or [])
    candidates = []
    for location in locations:
        for key in ("url_for_pdf", "url"):
            url = location.get(key)
            if url:
                candidates.append(url)
    return candidates


def _crossref_pdf_candidates(doi: str) -> List[str]:
    response = requests.get(
        f"https://api.crossref.org/works/{urllib.parse.quote(doi, safe='')}",
        headers={"User-Agent": f"PaperPipeline/0.1 (mailto:{CONTACT_EMAIL})"},
        timeout=OPENALEX_TIMEOUT,
    )
    response.raise_for_status()
    message = response.json().get("message") or {}
    candidates = []
    for link in message.get("link") or []:
        url = link.get("URL")
        content_type = (link.get("content-type") or "").lower()
        if url and ("pdf" in content_type or _looks_like_pdf_link(url)):
            candidates.append(url)
    if message.get("URL"):
        candidates.append(message["URL"])
    return candidates


def _semantic_scholar_pdf_candidates(doi: str) -> List[str]:
    response = requests.get(
        f"https://api.semanticscholar.org/graph/v1/paper/DOI:{urllib.parse.quote(doi, safe='')}",
        params={"fields": "openAccessPdf,url,title"},
        headers={"User-Agent": f"PaperPipeline/0.1 (mailto:{CONTACT_EMAIL})"},
        timeout=OPENALEX_TIMEOUT,
    )
    if response.status_code == 404:
        return []
    response.raise_for_status()
    payload = response.json()
    candidates = []
    open_access_pdf = payload.get("openAccessPdf") or {}
    if open_access_pdf.get("url"):
        candidates.append(open_access_pdf["url"])
    if payload.get("url"):
        candidates.append(payload["url"])
    return candidates


def _doaj_pdf_candidates(doi: str) -> List[str]:
    response = requests.get(
        f"https://doaj.org/api/search/articles/doi:{urllib.parse.quote(doi, safe='')}",
        headers={"User-Agent": f"PaperPipeline/0.1 (mailto:{CONTACT_EMAIL})"},
        timeout=OPENALEX_TIMEOUT,
    )
    response.raise_for_status()
    candidates: List[str] = []
    for record in (response.json().get("results") or [])[:5]:
        bibjson = record.get("bibjson") or {}
        for link in bibjson.get("link") or []:
            url = str(link.get("url") or "").strip()
            link_type = str(link.get("type") or "").lower()
            if url and ("fulltext" in link_type or "pdf" in link_type or _looks_like_pdf_link(url)):
                candidates.append(url)
    return _dedupe_urls(candidates)


def _direct_publisher_candidates(doi: str) -> List[str]:
    clean_doi = _clean_doi(doi)
    lower = clean_doi.lower()
    quoted = urllib.parse.quote(clean_doi, safe="/")
    suffix = clean_doi.split("/")[-1]
    candidates: List[str] = []
    if lower.startswith(("10.1186/", "10.1007/")):
        candidates.append(f"https://link.springer.com/content/pdf/{quoted}.pdf")
    if lower.startswith("10.3389/"):
        candidates.append(f"https://www.frontiersin.org/articles/{quoted}/pdf")
    if lower.startswith("10.3390/"):
        candidates.append(f"https://www.mdpi.com/{quoted}/pdf")
    if lower.startswith("10.1371/"):
        candidates.append(f"https://journals.plos.org/plosone/article/file?id={clean_doi}&type=printable")
    if lower.startswith("10.1038/"):
        candidates.append(f"https://www.nature.com/articles/{suffix}.pdf")
    if lower.startswith("10.1111/"):
        candidates.append(f"https://onlinelibrary.wiley.com/doi/pdfdirect/{quoted}")
    if lower.startswith("10.1080/"):
        candidates.append(f"https://www.tandfonline.com/doi/pdf/{quoted}")
    if lower.startswith("10.1093/"):
        candidates.append(f"https://academic.oup.com/article-pdf/doi/{quoted}")
    if lower.startswith("10.1098/"):
        candidates.append(f"https://royalsocietypublishing.org/doi/pdf/{quoted}")
    if lower.startswith("10.7554/"):
        candidates.append(f"https://elifesciences.org/articles/{clean_doi.split('.')[-1]}.pdf")
    if lower.startswith("10.7717/"):
        candidates.append(f"https://peerj.com/articles/{clean_doi.split('.')[-1]}.pdf")
    return _dedupe_urls(candidates)


def download_via_europe_pmc(doi: str, output_path: Path) -> DownloadResult:
    try:
        response = requests.get(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            params={"query": f'DOI:"{doi}"', "format": "json", "pageSize": "1", "resultType": "core"},
            headers={"User-Agent": f"PaperPipeline/0.1 (mailto:{CONTACT_EMAIL})"},
            timeout=OPENALEX_TIMEOUT,
        )
        response.raise_for_status()
        result = ((response.json().get("resultList") or {}).get("result") or [None])[0]
    except Exception as exc:
        return DownloadResult(status="failed", error=f"Europe PMC 查询失败：{exc}")

    if not result:
        return DownloadResult(status="failed", error="Europe PMC 没有找到 DOI")

    candidates = []
    pmcid = result.get("pmcid")
    if pmcid:
        candidates.append(f"https://europepmc.org/backend/ptpmcrender.fcgi?accid={pmcid}&blobtype=pdf")
    for full_text_url in ((result.get("fullTextUrlList") or {}).get("fullTextUrl") or []):
        url = full_text_url.get("url")
        if url:
            candidates.append(url)

    last_error = ""
    for candidate in _prioritize_pdf_candidates(_dedupe_urls(candidates)):
        download_result = download_via_candidate_url(candidate, output_path)
        if download_result.status == "success":
            return download_result
        last_error = download_result.error
    return DownloadResult(status="failed", error=last_error or "Europe PMC 没有可用 PDF")


def download_via_pmc_oa(pmcid: str, output_path: Path) -> DownloadResult:
    try:
        response = requests.get(
            "https://www.ncbi.nlm.nih.gov/pmc/utils/oa/oa.fcgi",
            params={"id": pmcid},
            headers={"User-Agent": "PaperPipeline/0.1"},
            timeout=OPENALEX_TIMEOUT,
        )
        response.raise_for_status()
        root = ET.fromstring(response.content)
    except Exception as exc:
        return DownloadResult(status="failed", error=f"PMC OA 查询失败 {pmcid}：{exc}")

    links = [link.attrib for link in root.findall(".//link")]
    pdf_links = [link["href"] for link in links if link.get("format") == "pdf" and link.get("href")]
    tgz_links = [link["href"] for link in links if link.get("format") == "tgz" and link.get("href")]

    last_error = ""
    for url in pdf_links:
        result = download_via_candidate_url(url, output_path)
        if result.status == "success":
            return result
        last_error = result.error

    for url in tgz_links:
        result = download_pdf_from_tgz(url, output_path)
        if result.status == "success":
            return result
        last_error = result.error

    if not links:
        return DownloadResult(status="failed", error=f"PMC OA 没有返回开放文件链接：{pmcid}")
    return DownloadResult(status="failed", error=last_error or f"PMC OA 没有可用 PDF：{pmcid}")


def download_pdf_from_tgz(url: str, output_path: Path) -> DownloadResult:
    try:
        content = _fetch_binary_url(url, timeout=OPENALEX_TIMEOUT)
    except Exception as exc:
        return DownloadResult(status="failed", error=f"{url} 下载 tgz 失败：{exc}")

    try:
        with tarfile.open(fileobj=io.BytesIO(content), mode="r:gz") as archive:
            members = [
                member
                for member in archive.getmembers()
                if member.isfile() and member.name.lower().endswith(".pdf")
            ]
            if not members:
                return DownloadResult(status="failed", error=f"{url} tgz 中没有 PDF")
            members.sort(key=lambda member: member.size, reverse=True)
            extracted = archive.extractfile(members[0])
            if extracted is None:
                return DownloadResult(status="failed", error=f"{url} 无法读取 tgz 中的 PDF")
            output_path.write_bytes(extracted.read())
    except Exception as exc:
        return DownloadResult(status="failed", error=f"{url} 解析 tgz 失败：{exc}")

    valid, error = validate_pdf(output_path)
    if valid:
        return DownloadResult(status="success", pdf_path=output_path)
    return DownloadResult(status="broken", pdf_path=output_path, error=error)


def download_via_candidate_url(url: str, output_path: Path) -> DownloadResult:
    try:
        content, final_url, content_type = _fetch_url(url, timeout=OPENALEX_TIMEOUT)
    except requests.HTTPError as exc:
        response = exc.response
        if response is not None and _looks_like_challenge_page(response.content, response.status_code):
            return DownloadResult(status="failed", error=f"{url} 被人机验证或访问控制拦截")
        return DownloadResult(status="failed", error=f"{url} 下载失败：{exc}")
    except Exception as exc:
        return DownloadResult(status="failed", error=f"{url} 下载失败：{exc}")

    if _looks_like_pdf_bytes(content, content_type):
        output_path.write_bytes(content)
        valid, error = validate_pdf(output_path)
        if valid:
            return DownloadResult(status="success", pdf_path=output_path)
        return DownloadResult(status="broken", pdf_path=output_path, error=error)

    html = content.decode("utf-8", errors="replace")
    if _looks_like_challenge_page(content, 200):
        return DownloadResult(status="failed", error=f"{final_url} 被人机验证或访问控制拦截")
    pdf_url = _extract_pdf_url(html, final_url)
    if not pdf_url:
        return DownloadResult(status="failed", error=f"{url} 没有返回 PDF，也未找到 PDF 链接")

    try:
        pdf_bytes, _, pdf_content_type = _fetch_url(pdf_url, referer=final_url, timeout=OPENALEX_TIMEOUT)
    except Exception as exc:
        return DownloadResult(status="failed", error=f"{pdf_url} 下载失败：{exc}")

    if not _looks_like_pdf_bytes(pdf_bytes, pdf_content_type):
        return DownloadResult(status="failed", error=f"{pdf_url} 返回的不是 PDF")

    output_path.write_bytes(pdf_bytes)
    valid, error = validate_pdf(output_path)
    if valid:
        return DownloadResult(status="success", pdf_path=output_path)
    return DownloadResult(status="broken", pdf_path=output_path, error=error)


def download_via_library_page(doi: str, output_path: Path) -> DownloadResult:
    try:
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except Exception:
        return DownloadResult(
            status="failed",
            error="未安装 Playwright；请安装 playwright 并执行 playwright install chromium 后再启用渠道 3",
        )

    doi_url = _doi_url(doi)
    PLAYWRIGHT_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    launch_options = {
        "headless": PLAYWRIGHT_HEADLESS,
        "accept_downloads": True,
        "timeout": LIBRARY_TIMEOUT * 1000,
    }
    if PLAYWRIGHT_EXECUTABLE:
        launch_options["executable_path"] = PLAYWRIGHT_EXECUTABLE

    browser_context = None
    try:
        with sync_playwright() as playwright:
            browser_context = playwright.chromium.launch_persistent_context(
                str(PLAYWRIGHT_PROFILE_DIR),
                **launch_options,
            )
            _load_storage_state_cookies(browser_context)
            page = browser_context.new_page()
            page.goto(doi_url, wait_until="domcontentloaded", timeout=LIBRARY_TIMEOUT * 1000)
            try:
                page.wait_for_load_state("networkidle", timeout=min(15000, LIBRARY_TIMEOUT * 1000))
            except PlaywrightTimeoutError:
                pass

            if _playwright_page_looks_challenged(page):
                return DownloadResult(status="failed", error=f"{page.url} 出现人机验证或访问控制，需要人工认证")

            last_error = ""
            candidates = _publisher_pdf_candidates_from_url(page.url, doi)
            candidates.extend(_playwright_pdf_candidates(page))
            for candidate in _prioritize_pdf_candidates(candidates):
                result = _download_with_browser_context(browser_context, candidate, output_path, page.url)
                if result.status == "success":
                    return result
                last_error = result.error

            click_result = _click_playwright_download_controls(page, output_path)
            if click_result.status == "success":
                return click_result
            if click_result.error:
                last_error = click_result.error

            return DownloadResult(status="failed", error=last_error or f"{page.url} 未解析到可下载 PDF 入口")
    except Exception as exc:
        return DownloadResult(status="failed", error=f"渠道 3 浏览器下载失败：{exc}")
    finally:
        if browser_context is not None:
            try:
                browser_context.close()
            except Exception:
                pass


def _download_with_browser_context(context, url: str, output_path: Path, referer: str, depth: int = 0) -> DownloadResult:
    try:
        response = context.request.get(
            url,
            headers={"Referer": referer, "Accept": "application/pdf,text/html,*/*"},
            timeout=LIBRARY_TIMEOUT * 1000,
        )
        content = response.body()
        content_type = response.headers.get("content-type", "")
    except Exception as exc:
        return DownloadResult(status="failed", error=f"{url} 浏览器会话下载失败：{exc}")

    if _looks_like_challenge_page(content, response.status):
        return DownloadResult(status="failed", error=f"{url} 出现人机验证或访问控制")

    if _looks_like_pdf_bytes(content, content_type):
        output_path.write_bytes(content)
        valid, error = validate_pdf(output_path)
        if valid:
            return DownloadResult(status="success", pdf_path=output_path)
        return DownloadResult(status="broken", pdf_path=output_path, error=error)

    html = content.decode("utf-8", errors="replace")
    pdf_url = _extract_pdf_url(html, response.url)
    if not pdf_url:
        return DownloadResult(status="failed", error=f"{url} 浏览器会话未返回 PDF")
    if depth >= 2:
        return DownloadResult(status="failed", error=f"{pdf_url} 多次跳转后仍未返回 PDF")
    return _download_with_browser_context(context, pdf_url, output_path, response.url, depth + 1)


def _load_storage_state_cookies(context) -> None:
    if not PLAYWRIGHT_STORAGE_STATE.exists():
        return
    try:
        import json

        payload = json.loads(PLAYWRIGHT_STORAGE_STATE.read_text(encoding="utf-8"))
        cookies = payload.get("cookies") if isinstance(payload, dict) else payload
        if isinstance(cookies, list) and cookies:
            context.add_cookies([_normalize_playwright_cookie(cookie) for cookie in cookies])
    except Exception as exc:
        print(f"Failed to load Playwright storage cookies: {exc}", flush=True)


def _normalize_playwright_cookie(cookie: Dict) -> Dict:
    normalized = {
        "name": str(cookie.get("name", "")),
        "value": str(cookie.get("value", "")),
        "domain": str(cookie.get("domain", "")),
        "path": str(cookie.get("path") or "/"),
        "httpOnly": bool(cookie.get("httpOnly", cookie.get("http_only", False))),
        "secure": bool(cookie.get("secure", False)),
    }
    expires = cookie.get("expires", cookie.get("expirationDate", cookie.get("expiry")))
    if expires is not None:
        try:
            expires_value = float(expires)
            if expires_value > 0:
                normalized["expires"] = expires_value
        except (TypeError, ValueError):
            pass
    same_site = cookie.get("sameSite", cookie.get("same_site"))
    if isinstance(same_site, str):
        same_site = same_site.lower()
        if same_site == "strict":
            normalized["sameSite"] = "Strict"
        elif same_site == "lax":
            normalized["sameSite"] = "Lax"
        elif same_site in {"none", "no_restriction", "no restriction"}:
            normalized["sameSite"] = "None"
    return normalized


def _click_playwright_download_controls(page, output_path: Path) -> DownloadResult:
    selectors = [
        "a:has-text('PDF')",
        "a:has-text('Download')",
        "button:has-text('PDF')",
        "button:has-text('Download')",
        "[aria-label*='PDF' i]",
        "[aria-label*='download' i]",
    ]
    last_error = ""
    for selector in selectors:
        try:
            locator = page.locator(selector).first
            if locator.count() <= 0:
                continue
            with page.expect_download(timeout=8000) as download_info:
                locator.click(timeout=5000)
            download = download_info.value
            download.save_as(str(output_path))
        except Exception as exc:
            last_error = f"{selector} 未触发 PDF 下载：{exc}"
            continue

        valid, error = validate_pdf(output_path)
        if valid:
            return DownloadResult(status="success", pdf_path=output_path)
        return DownloadResult(status="broken", pdf_path=output_path, error=error)
    return DownloadResult(status="failed", error=last_error)


def _playwright_pdf_candidates(page) -> List[str]:
    values = page.evaluate(
        """
        () => Array.from(document.querySelectorAll('a[href], iframe[src], embed[src], object[data], meta[content]'))
          .map((el) => ({
            url: el.href || el.src || el.data || el.content || '',
            text: (el.innerText || el.textContent || el.getAttribute('aria-label') || '').trim()
          }))
          .filter((item) => item.url)
          .map((item) => item.text ? `${item.url}\\t${item.text}` : item.url)
          .filter(Boolean)
        """
    )
    candidates = []
    for value in values:
        url, _, text = value.partition("\t")
        if _looks_like_pdf_link(url) or re.search(r"\b(pdf|download)\b", text, flags=re.IGNORECASE):
            candidates.append(urllib.parse.urljoin(page.url, url))
    return _prioritize_pdf_candidates(_dedupe_urls(candidates))


def _playwright_page_looks_challenged(page) -> bool:
    try:
        title = page.title()
    except Exception:
        title = ""
    try:
        content = page.content().encode("utf-8", errors="ignore")
    except Exception:
        content = b""
    return _looks_like_challenge_page(f"{title}\n".encode("utf-8") + content, 200)


def _publisher_pdf_candidates_from_url(url: str, doi: str) -> List[str]:
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path
    candidates = []
    if "sciencedirect.com" in host:
        match = re.search(r"/pii/([A-Z0-9]+)", path, flags=re.IGNORECASE)
        if match:
            pii = match.group(1)
            candidates.extend(
                [
                    f"https://www.sciencedirect.com/science/article/pii/{pii}/pdfft?isDTMRedir=true&download=true",
                    f"https://www.sciencedirect.com/science/article/pii/{pii}/pdf",
                ]
            )
    if "journalofdairyscience.org" in host:
        match = re.search(r"/(?:retrieve/)?pii/([A-Z0-9]+)", path, flags=re.IGNORECASE)
        if match:
            pii = match.group(1)
            candidates.extend(
                [
                    f"https://www.journalofdairyscience.org/action/showPdf?pii={pii}",
                    f"https://www.journalofdairyscience.org/article/{pii}/pdf",
                ]
            )
    if "onlinelibrary.wiley.com" in host:
        clean_doi = _clean_doi(doi)
        candidates.extend(
            [
                f"https://onlinelibrary.wiley.com/doi/pdf/{urllib.parse.quote(clean_doi, safe='/')}",
                f"https://onlinelibrary.wiley.com/doi/epdf/{urllib.parse.quote(clean_doi, safe='/')}",
            ]
        )
    return _dedupe_urls(candidates)


def _openalex_pdf_candidates(work: Dict) -> List[str]:
    candidates = []
    locations = [work.get("best_oa_location") or {}, work.get("primary_location") or {}]
    locations.extend(work.get("locations") or [])
    open_access = work.get("open_access") or {}
    for url in [
        open_access.get("oa_url"),
        *[location.get("pdf_url") for location in locations],
        *[location.get("landing_page_url") for location in locations],
    ]:
        if url and url not in candidates:
            candidates.append(url)
    return candidates


def _pmcids_from_candidates(candidates: List[str]) -> List[str]:
    pmcids = []
    for candidate in candidates:
        for pattern in (r"PMC\d+", r"/pmc/articles/(\d+)"):
            for match in re_findall(pattern, candidate):
                pmcid = match if str(match).upper().startswith("PMC") else f"PMC{match}"
                if pmcid not in pmcids:
                    pmcids.append(pmcid)
    return pmcids


def re_findall(pattern: str, text: str) -> List[str]:
    return re.findall(pattern, text, flags=re.IGNORECASE)


def _doi_url(doi: str) -> str:
    doi = doi.strip()
    if doi.lower().startswith("http://doi.org/") or doi.lower().startswith("https://doi.org/"):
        return doi
    return f"https://doi.org/{_clean_doi(doi)}"


def _clean_doi(doi: str) -> str:
    return doi.strip().removeprefix("doi:").removeprefix("DOI:")


def _dedupe_urls(urls: Iterable[str]) -> List[str]:
    seen = set()
    deduped = []
    for url in urls:
        if not url:
            continue
        clean = str(url).strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        deduped.append(clean)
    return deduped


def _prioritize_pdf_candidates(urls: Iterable[str]) -> List[str]:
    return sorted(_dedupe_urls(urls), key=lambda url: 0 if _looks_like_pdf_link(url) else 1)


def _looks_like_pdf_link(url: str) -> bool:
    lower = url.lower()
    markers = (
        ".pdf",
        "/pdf",
        "pdfdownload",
        "article-pdf",
        "downloadpdf",
        "download/pdf",
        "blobtype=pdf",
        "pdfft",
        "viewpdf",
        "view-pdf",
        "type=pdf",
    )
    return any(marker in lower for marker in markers)


def _fetch_url(url: str, referer: Optional[str] = None, timeout: int = DOWNLOAD_TIMEOUT):
    if url.startswith("ftp://"):
        content = _fetch_binary_url(url, timeout=timeout)
        return content, url, "application/octet-stream"
    headers = {
        "User-Agent": "Mozilla/5.0",
    }
    if referer:
        headers["Referer"] = referer
    response = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
    response.raise_for_status()
    return response.content, response.url, response.headers.get("Content-Type", "")


def _fetch_binary_url(url: str, timeout: int = DOWNLOAD_TIMEOUT) -> bytes:
    if url.startswith("ftp://"):
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.read()
    response = requests.get(
        url,
        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/pdf,application/gzip,*/*"},
        timeout=timeout,
        allow_redirects=True,
    )
    response.raise_for_status()
    return response.content


def _extract_pdf_url(html: str, base_url: str) -> Optional[str]:
    parser = _PdfLinkParser()
    parser.feed(html)
    for candidate in parser.candidates:
        if not candidate:
            continue
        clean = candidate.split("#")[0]
        if _looks_like_pdf_link(clean) or "/downloads/" in clean.lower() or "/storage/" in clean.lower():
            return urllib.parse.urljoin(base_url, candidate)
    return None


def _looks_like_pdf_bytes(content: bytes, content_type: str = "") -> bool:
    return content.startswith(b"%PDF-") or "application/pdf" in content_type.lower()


def _looks_like_challenge_page(content: bytes, status_code: int) -> bool:
    text = content[:50000].decode("utf-8", errors="ignore").lower()
    markers = (
        "cloudflare",
        "cf-chl",
        "just a moment",
        "checking your browser",
        "recaptcha",
        "verify you are human",
        "access denied",
        "captcha",
    )
    return status_code in {200, 401, 403, 429, 503} and any(marker in text for marker in markers)


def is_valid_pdf(path: Path) -> bool:
    valid, _ = validate_pdf(path)
    return valid


def validate_pdf(path: Path) -> tuple[bool, str]:
    try:
        with path.open("rb") as handle:
            header = handle.read(5)
        if header != b"%PDF-":
            return False, "文件头不是有效 PDF"
        if path.stat().st_size < 1024:
            return False, "PDF 文件过小，可能下载不完整"
        if pymupdf is None:
            return True, ""
        with pymupdf.open(path) as document:
            if document.page_count <= 0:
                return False, "PDF 没有可读取页面"
            if document.page_count < MIN_VALID_PDF_PAGES:
                return False, f"PDF 只有 {document.page_count} 页，少于 {MIN_VALID_PDF_PAGES} 页，疑似下载错误"
            document.load_page(0)
        return True, ""
    except Exception as exc:
        return False, f"PDF 无法打开：{exc}"


def find_scidownl() -> Optional[str]:
    candidates = [
        Path(sys.executable).resolve().parent / "scidownl",
        Path.cwd() / ".venv" / "bin" / "scidownl",
    ]
    for candidate in candidates:
        if candidate.exists() and os.access(candidate, os.X_OK):
            return str(candidate)
    return shutil.which("scidownl")


def _looks_like_proxy_error(stderr: str) -> bool:
    markers = (
        "403",
        "504",
        "Unable to connect to proxy",
        "HTTPSConnectionPool",
        "ProxyError",
    )
    return any(marker in stderr for marker in markers)


def _no_pdf_found(stderr: str) -> bool:
    markers = (
        "No pdf tag",
        "No pdf tag was found",
        "extracting_failed",
    )
    return any(marker in stderr for marker in markers)


def _compact_error(error: str) -> str:
    if not error:
        return "未知错误"
    lines = [line.strip() for line in error.splitlines() if line.strip()]
    important = [
        line
        for line in lines
        if "final status" in line
        or "status_code=" in line
        or "No pdf tag" in line
        or "crawling_failed" in line
        or "403" in line
    ]
    text = " | ".join(important[-4:] or lines[-4:])
    return text[:500]


def _join_errors(errors: Iterable[str]) -> str:
    deduped = []
    seen = set()
    for error in errors:
        text = _compact_error(error)
        if text and text not in seen:
            deduped.append(text)
            seen.add(text)
    return "；".join(deduped[-8:])


class _PdfLinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.candidates = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        meta_name = (attrs.get("name") or attrs.get("property") or "").lower()
        if tag in {"iframe", "embed"}:
            self.candidates.append(attrs.get("src", ""))
        elif tag == "object":
            self.candidates.append(attrs.get("data", ""))
        elif tag == "a":
            self.candidates.append(attrs.get("href", ""))
        elif tag == "meta" and "pdf" in meta_name:
            self.candidates.append(attrs.get("content", ""))
        elif attrs.get("id") == "pdf":
            self.candidates.append(attrs.get("src", "") or attrs.get("data", ""))
        for attr in ("href", "src", "data", "content"):
            value = attrs.get(attr, "")
            if value and _looks_like_pdf_link(value):
                self.candidates.append(value)
