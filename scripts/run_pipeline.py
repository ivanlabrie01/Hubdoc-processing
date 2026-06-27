#!/usr/bin/env python3
"""End-to-end pipeline: extract text -> group suppliers -> parse -> aggregate.

Running this twice does zero re-work the second time: text caches, the supplier
map, and per-supplier JSON are all reused if present.

    uv run python scripts/run_pipeline.py
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import time
from pathlib import Path

# Make `import extractor` work whether or not the package is installed.
REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from dotenv import load_dotenv  # noqa: E402

from extractor.aggregate import aggregate  # noqa: E402
from extractor.cost_tracker import CostTracker  # noqa: E402
from extractor.extract_text import extract_all  # noqa: E402
from extractor.group_suppliers import (  # noqa: E402
    build_supplier_map,
    discover_pdfs,
    group_by_supplier,
)
from extractor.parse_invoices import parse_all_suppliers  # noqa: E402


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw-dir", default=str(REPO_ROOT / "data" / "raw"))
    p.add_argument("--text-dir", default=str(REPO_ROOT / "data" / "text"))
    p.add_argument("--extracted-dir", default=str(REPO_ROOT / "data" / "extracted"))
    p.add_argument("--out-dir", default=str(REPO_ROOT / "out"))
    p.add_argument(
        "--supplier-map", default=str(REPO_ROOT / "data" / "supplier_map.json")
    )
    p.add_argument("--parse-model", default="claude-sonnet-4-6")
    p.add_argument("--detect-model", default="claude-haiku-4-5")
    p.add_argument(
        "--drive-folder-id",
        default=None,
        help="Google Drive folder ID to sync first (default: GOOGLE_DRIVE_FOLDER_ID in .env).",
    )
    p.add_argument(
        "--google-credentials",
        default=str(REPO_ROOT / "credentials.json"),
        help="Path to the Google OAuth client (Desktop app) JSON.",
    )
    p.add_argument(
        "--google-token",
        default=str(REPO_ROOT / "data" / "google_token.json"),
        help="Where the cached Google OAuth token is stored.",
    )
    p.add_argument(
        "--concurrency", type=int, default=5, help="Parallel supplier Claude calls (live mode)."
    )
    p.add_argument(
        "--batch",
        action="store_true",
        help="Use the Batch API (50%% off, async ~1h). Also enabled by BATCH=1 in .env.",
    )
    p.add_argument(
        "--batch-state", default=str(REPO_ROOT / "data" / "batch_state.json")
    )
    p.add_argument(
        "--poll-interval", type=int, default=30, help="Seconds between batch status checks."
    )
    p.add_argument(
        "--max-workers",
        type=int,
        default=None,
        help="Processes for PDF text extraction (default: CPU count - 1).",
    )
    return p.parse_args()


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s  %(levelname)-7s %(message)s"
    )
    load_dotenv(REPO_ROOT / ".env")
    args = parse_args()

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print(
            "ERROR: ANTHROPIC_API_KEY is not set. Copy .env.example to .env and add "
            "your key.",
            file=sys.stderr,
        )
        return 1

    raw_dir = Path(args.raw_dir)
    text_dir = Path(args.text_dir)
    extracted_dir = Path(args.extracted_dir)
    out_dir = Path(args.out_dir)
    for d in (text_dir, extracted_dir, out_dir):
        d.mkdir(parents=True, exist_ok=True)

    start = time.monotonic()
    cost = CostTracker()

    # --- Stage 0 (optional): pull invoices from Google Drive ---------------
    drive_folder_id = args.drive_folder_id or os.environ.get("GOOGLE_DRIVE_FOLDER_ID")
    if drive_folder_id:
        from extractor.drive import sync_drive_folder

        print(f"Syncing Google Drive folder {drive_folder_id} -> {raw_dir}")
        try:
            sync_drive_folder(
                drive_folder_id,
                raw_dir,
                Path(args.google_credentials),
                Path(args.google_token),
            )
        except FileNotFoundError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    # --- Stage 1: discover + extract text (zero tokens) --------------------
    pdfs = discover_pdfs(raw_dir)
    if not pdfs:
        print(
            f"No PDFs found under {raw_dir}. Unzip your Google Drive export into "
            "that folder and re-run.",
            file=sys.stderr,
        )
        return 1
    print(f"Found {len(pdfs)} PDF(s) under {raw_dir}")
    pdf_to_text = extract_all(pdfs, raw_dir, text_dir, max_workers=args.max_workers)

    # --- Stage 2: group suppliers (LLM only for flat exports) --------------
    from anthropic import Anthropic

    client = Anthropic()
    supplier_map = build_supplier_map(
        pdf_to_text,
        raw_dir,
        text_dir,
        Path(args.supplier_map),
        client=client,
        cost=cost,
        detect_model=args.detect_model,
    )
    groups = group_by_supplier(supplier_map)

    # --- Stage 3: parse invoices (one Claude call per supplier) ------------
    use_batch = args.batch or os.environ.get("BATCH", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    if use_batch:
        from extractor.parse_invoices import parse_all_suppliers_batch

        print("Parsing in BATCH mode (50% off; this can take up to ~1 hour).")
        parse_all_suppliers_batch(
            groups,
            extracted_dir,
            cost,
            model=args.parse_model,
            poll_interval=args.poll_interval,
            state_path=Path(args.batch_state),
        )
    else:
        asyncio.run(
            parse_all_suppliers(
                groups,
                extracted_dir,
                cost,
                model=args.parse_model,
                concurrency=args.concurrency,
            )
        )

    # --- Stage 4: aggregate ------------------------------------------------
    n_items, n_skus = aggregate(extracted_dir, out_dir)

    elapsed = time.monotonic() - start

    # --- Final summary -----------------------------------------------------
    print("\n" + "=" * 52)
    print("PIPELINE COMPLETE")
    print("=" * 52)
    print(f"PDFs processed : {len(pdf_to_text)} / {len(pdfs)}")
    print(f"Suppliers      : {len(groups)}")
    print(f"AI mode        : {'batch (50% off)' if use_batch else 'live'}")
    print(f"Line items     : {n_items}")
    print(f"Unique SKUs    : {n_skus}")
    for line in cost.summary_lines():
        print(line)
    print(f"Elapsed        : {elapsed:,.1f}s")
    print("-" * 52)
    print(f"-> {out_dir / 'line_items.csv'}")
    print(f"-> {out_dir / 'latest_cost_per_sku.csv'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
