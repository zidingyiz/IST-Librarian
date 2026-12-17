"""Launch the Query Schema V2 app locally without deployment configuration."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


APP_ROOT = Path(__file__).resolve().parent
REPO_ROOT = APP_ROOT.parent


def _make_project_packages_available() -> None:
    """Allow the base Python interpreter to reuse this repo's virtualenv packages."""
    site_packages = REPO_ROOT / ".venv" / "Lib" / "site-packages"
    if site_packages.is_dir() and str(site_packages) not in sys.path:
        sys.path.insert(0, str(site_packages))


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the iST AI Librarian locally.")
    parser.add_argument("--port", type=int, default=8502)
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Start the local server without opening a browser automatically.",
    )
    args = parser.parse_args()

    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    env_path = APP_ROOT / ".env"
    if not env_path.is_file():
        print(f"Missing local API configuration: {env_path}", file=sys.stderr)
        print("Create it from .env.example and set DASHSCOPE_API_KEY.", file=sys.stderr)
        return 2

    _make_project_packages_available()
    try:
        from streamlit.web import cli as streamlit_cli
    except ImportError:
        print(
            "Streamlit is not installed. Run this file with the project's Python environment.",
            file=sys.stderr,
        )
        return 3

    os.chdir(APP_ROOT)
    local_url = f"http://127.0.0.1:{args.port}"
    print(f"Starting iST AI Librarian locally: {local_url}")
    print("Press Ctrl+C to stop.")
    sys.argv = [
        "streamlit",
        "run",
        str(APP_ROOT / "app_query_schema.py"),
        "--server.address",
        "127.0.0.1",
        "--server.port",
        str(args.port),
        "--server.headless",
        "true" if args.no_browser else "false",
    ]
    return int(streamlit_cli.main() or 0)


if __name__ == "__main__":
    raise SystemExit(main())
