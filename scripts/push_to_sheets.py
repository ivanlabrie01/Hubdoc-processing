#!/usr/bin/env python3
"""Optional: push out/*.csv into a Google Sheet as two tabs. Not run by default.

    uv run python scripts/push_to_sheets.py --service-account service_account.json

Requires GOOGLE_SHEET_ID in .env (or --sheet-id) and a service-account JSON whose
client_email has been given edit access to the target sheet. See README.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

from extractor.sheets import push_csvs_to_sheet  # noqa: E402


def main() -> int:
    load_dotenv(REPO_ROOT / ".env")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--sheet-id",
        default=os.environ.get("GOOGLE_SHEET_ID", ""),
        help="Target Google Sheet ID (defaults to GOOGLE_SHEET_ID in .env).",
    )
    p.add_argument(
        "--service-account",
        default=str(REPO_ROOT / "service_account.json"),
        help="Path to the Google service-account JSON key file.",
    )
    p.add_argument("--out-dir", default=str(REPO_ROOT / "out"))
    args = p.parse_args()

    if not args.sheet_id:
        print(
            "ERROR: no sheet id. Set GOOGLE_SHEET_ID in .env or pass --sheet-id.",
            file=sys.stderr,
        )
        return 1

    sa_path = Path(args.service_account)
    if not sa_path.exists():
        print(f"ERROR: service-account file not found: {sa_path}", file=sys.stderr)
        return 1

    out_dir = Path(args.out_dir)
    csv_paths = {
        "line_items": out_dir / "line_items.csv",
        "latest_cost_per_sku": out_dir / "latest_cost_per_sku.csv",
    }
    for path in csv_paths.values():
        if not path.exists():
            print(
                f"ERROR: {path} not found. Run scripts/run_pipeline.py first.",
                file=sys.stderr,
            )
            return 1

    push_csvs_to_sheet(args.sheet_id, csv_paths, sa_path)
    print(f"Done. Pushed line_items + latest_cost_per_sku to sheet {args.sheet_id}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
