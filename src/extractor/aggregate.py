"""Stage 4: aggregate per-supplier JSON into two CSVs with pandas (no LLM).

  out/line_items.csv          - every line item across every invoice (full history)
  out/latest_cost_per_sku.csv - most recent cost per SKU
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

LINE_ITEM_COLUMNS = [
    "supplier",
    "invoice_date",
    "supplier_invoice_id",
    "currency",
    "sku",
    "description",
    "qty",
    "unit_cost_ex_gst",
    "unit_cost_inc_gst",
]


def load_line_items(extracted_dir: Path) -> pd.DataFrame:
    """Flatten every data/extracted/*.json into one tidy line-item DataFrame."""
    rows: list[dict] = []
    for jf in sorted(extracted_dir.glob("*.json")):
        data = json.loads(jf.read_text(encoding="utf-8"))
        for inv in data.get("invoices", []):
            base = {
                "supplier": inv.get("supplier", ""),
                "invoice_date": inv.get("invoice_date", ""),
                "supplier_invoice_id": inv.get("supplier_invoice_id", ""),
                "currency": inv.get("currency", ""),
            }
            for li in inv.get("line_items", []):
                rows.append(
                    {
                        **base,
                        "sku": li.get("sku", ""),
                        "description": li.get("description", ""),
                        "qty": li.get("qty", 0),
                        "unit_cost_ex_gst": li.get("unit_cost_ex_gst", 0),
                        "unit_cost_inc_gst": li.get("unit_cost_inc_gst", 0),
                    }
                )

    df = pd.DataFrame(rows, columns=LINE_ITEM_COLUMNS)
    # Parse dates for correct sorting; keep an ISO string column for output.
    df["invoice_date"] = pd.to_datetime(df["invoice_date"], errors="coerce")
    return df


def latest_cost_per_sku(df: pd.DataFrame) -> pd.DataFrame:
    """Most recent row per SKU, by invoice_date."""
    if df.empty:
        return df.copy()
    ranked = df.sort_values("invoice_date")
    # Drop rows with no usable SKU before grouping.
    ranked = ranked[ranked["sku"].astype(str).str.strip() != ""]
    return ranked.groupby("sku", as_index=False).last()


def _write_csv(df: pd.DataFrame, path: Path) -> None:
    out = df.copy()
    if "invoice_date" in out.columns:
        out["invoice_date"] = out["invoice_date"].dt.strftime("%Y-%m-%d").fillna("")
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(path, index=False)


def aggregate(extracted_dir: Path, out_dir: Path) -> tuple[int, int]:
    """Write both CSVs. Returns (n_line_items, n_skus)."""
    df = load_line_items(extracted_dir)

    line_items_path = out_dir / "line_items.csv"
    latest_path = out_dir / "latest_cost_per_sku.csv"

    _write_csv(df, line_items_path)
    latest = latest_cost_per_sku(df)
    _write_csv(latest, latest_path)

    log.info(
        "Wrote %d line items -> %s and %d unique SKUs -> %s",
        len(df),
        line_items_path,
        len(latest),
        latest_path,
    )
    return len(df), len(latest)
