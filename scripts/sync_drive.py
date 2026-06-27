#!/usr/bin/env python3
"""Optional: download a Google Drive folder of invoice PDFs into data/raw/.

The main pipeline does this automatically when GOOGLE_DRIVE_FOLDER_ID is set, so
you rarely need this directly — it's handy for testing the Drive connection on
its own:

    uv run python scripts/sync_drive.py
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

from extractor.drive import sync_drive_folder  # noqa: E402


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)-7s %(message)s")
    load_dotenv(REPO_ROOT / ".env")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--drive-folder-id",
        default=os.environ.get("GOOGLE_DRIVE_FOLDER_ID", ""),
        help="Drive folder ID (defaults to GOOGLE_DRIVE_FOLDER_ID in .env).",
    )
    p.add_argument("--raw-dir", default=str(REPO_ROOT / "data" / "raw"))
    p.add_argument("--google-credentials", default=str(REPO_ROOT / "credentials.json"))
    p.add_argument("--google-token", default=str(REPO_ROOT / "data" / "google_token.json"))
    args = p.parse_args()

    if not args.drive_folder_id:
        print(
            "ERROR: no Drive folder id. Set GOOGLE_DRIVE_FOLDER_ID in .env or pass "
            "--drive-folder-id.",
            file=sys.stderr,
        )
        return 1

    stats = sync_drive_folder(
        args.drive_folder_id,
        Path(args.raw_dir),
        Path(args.google_credentials),
        Path(args.google_token),
    )
    print(
        f"Done. {stats['downloaded']} downloaded, {stats['skipped']} already present, "
        f"{stats['total']} total PDFs in {args.raw_dir}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
