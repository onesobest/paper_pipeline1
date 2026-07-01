import argparse
import json
import os
import time
from collections import Counter
from pathlib import Path


DEFAULT_PROFILE_DIR = Path("data/browser_profile")
DEFAULT_STORAGE_STATE = DEFAULT_PROFILE_DIR / "storage_state.json"


def main() -> int:
    parser = argparse.ArgumentParser(description="Manage channel 3 authenticated browser cookies.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    import_parser = subparsers.add_parser("import-cookies", help="Import cookies into Playwright storage_state.json.")
    import_parser.add_argument("--input", required=True, type=Path)
    import_parser.add_argument("--output", type=Path, default=DEFAULT_STORAGE_STATE)

    status_parser = subparsers.add_parser("status", help="Show imported cookie domains.")
    status_parser.add_argument("--storage-state", type=Path, default=DEFAULT_STORAGE_STATE)

    open_parser = subparsers.add_parser("open", help="Open a headed persistent Chromium profile if a GUI is available.")
    open_parser.add_argument("--profile-dir", type=Path, default=DEFAULT_PROFILE_DIR)
    open_parser.add_argument("--url", default="https://doi.org/")

    args = parser.parse_args()
    if args.command == "import-cookies":
        cookies = load_cookies(args.input)
        write_storage_state(args.output, cookies)
        print_cookie_summary(cookies, f"imported {len(cookies)} cookies into {args.output}")
        return 0
    if args.command == "status":
        cookies = read_storage_state_cookies(args.storage_state)
        print_cookie_summary(cookies, f"{args.storage_state}")
        return 0
    if args.command == "open":
        return open_profile(args.profile_dir, args.url)
    return 1


def load_cookies(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    stripped = text.lstrip()
    if stripped.startswith("{") or stripped.startswith("["):
        return normalize_json_cookies(json.loads(text))
    return normalize_netscape_cookies(text)


def normalize_json_cookies(payload) -> list[dict]:
    if isinstance(payload, dict):
        cookies = payload.get("cookies")
        if cookies is None:
            cookies = payload.get("Cookie") or payload.get("cookie")
    else:
        cookies = payload
    if not isinstance(cookies, list):
        raise ValueError("JSON 中没有 cookies 数组")
    return [normalize_cookie(cookie) for cookie in cookies if cookie.get("name") and cookie.get("value") is not None]


def normalize_netscape_cookies(text: str) -> list[dict]:
    cookies = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) != 7:
            continue
        domain, _, path, secure, expires, name, value = parts
        http_only = False
        if domain.startswith("#HttpOnly_"):
            domain = domain.removeprefix("#HttpOnly_")
            http_only = True
        cookie = {
            "name": name,
            "value": value,
            "domain": domain,
            "path": path or "/",
            "secure": secure.upper() == "TRUE",
            "httpOnly": http_only,
        }
        try:
            cookie["expires"] = float(expires)
        except ValueError:
            pass
        cookies.append(normalize_cookie(cookie))
    return cookies


def normalize_cookie(cookie: dict) -> dict:
    normalized = {
        "name": str(cookie["name"]),
        "value": str(cookie.get("value", "")),
        "domain": str(cookie.get("domain") or host_from_url(cookie.get("url", ""))),
        "path": str(cookie.get("path") or "/"),
        "secure": bool(cookie.get("secure", False)),
        "httpOnly": bool(cookie.get("httpOnly", cookie.get("http_only", False))),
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
        value = same_site.lower()
        if value in {"strict, ", "strict"}:
            normalized["sameSite"] = "Strict"
        elif value in {"lax"}:
            normalized["sameSite"] = "Lax"
        elif value in {"none", "no_restriction", "no restriction"}:
            normalized["sameSite"] = "None"
    if not normalized["domain"]:
        raise ValueError(f"cookie {normalized['name']} 缺少 domain/url")
    return normalized


def host_from_url(url: str) -> str:
    if not url:
        return ""
    from urllib.parse import urlparse

    return urlparse(url).netloc


def write_storage_state(path: Path, cookies: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"cookies": cookies, "origins": []}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def read_storage_state_cookies(path: Path) -> list[dict]:
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload.get("cookies") or []


def print_cookie_summary(cookies: list[dict], title: str) -> None:
    print(title)
    print(f"cookies: {len(cookies)}")
    domain_counts = Counter(cookie.get("domain", "") for cookie in cookies)
    now = time.time()
    expired = sum(1 for cookie in cookies if cookie.get("expires", now + 1) < now)
    if expired:
        print(f"expired: {expired}")
    for domain, count in domain_counts.most_common(30):
        print(f"{count}\t{domain}")


def open_profile(profile_dir: Path, url: str) -> int:
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        print("当前环境没有 DISPLAY/WAYLAND_DISPLAY，无法打开可见 Chromium。")
        print("请在有 GUI 的环境运行，或用 import-cookies 导入已认证 cookies。")
        return 2
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        print(f"Playwright 未安装或不可用：{exc}")
        return 2
    profile_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            str(profile_dir),
            headless=False,
            accept_downloads=True,
        )
        page = context.new_page()
        page.goto(url, wait_until="domcontentloaded")
        print("浏览器已打开。完成登录/认证后，回到终端按 Ctrl+C 关闭。")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            context.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
