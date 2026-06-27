"""Optional: push the two CSVs into a Google Sheet as tabs, via gspread.

Not run by default. Requires a Google service-account JSON and the target sheet
shared with the service account's email. See README for setup.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)


def push_csvs_to_sheet(
    sheet_id: str,
    csv_paths: dict[str, Path],
    service_account_path: Path,
) -> None:
    """Upload each CSV as its own worksheet (tab) into the sheet.

    csv_paths maps tab name -> CSV path, e.g. {"line_items": Path(...)}.
    """
    import gspread  # imported lazily so the core pipeline never needs gspread

    gc = gspread.service_account(filename=str(service_account_path))
    spreadsheet = gc.open_by_key(sheet_id)

    for tab_name, csv_path in csv_paths.items():
        df = pd.read_csv(csv_path).fillna("")
        try:
            ws = spreadsheet.worksheet(tab_name)
            ws.clear()
        except gspread.WorksheetNotFound:
            ws = spreadsheet.add_worksheet(
                title=tab_name, rows=max(len(df) + 10, 100), cols=max(len(df.columns) + 2, 10)
            )

        values = [df.columns.tolist()] + df.astype(str).values.tolist()
        ws.update(range_name="A1", values=values)
        log.info("Pushed %d rows to tab '%s'", len(df), tab_name)
