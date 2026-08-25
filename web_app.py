import argparse
import os
from pathlib import Path


def load_local_env(path: Path) -> None:
    """Load the project's .env for direct VS Code/terminal launches."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


load_local_env(Path(__file__).resolve().with_name(".env"))

from paper_web.server import run_server  # noqa: E402 - environment must load first


def main():
    parser = argparse.ArgumentParser(description="Paper Pipeline Web")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    run_server(args.host, args.port)


if __name__ == "__main__":
    main()

