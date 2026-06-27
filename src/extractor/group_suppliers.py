"""Stage 2: decide which supplier each PDF belongs to.

Default grouping is the immediate parent folder name of each PDF inside
data/raw/. If a PDF sits directly in data/raw/ (a "flat" export with no folder
structure), we detect the supplier from the first 30 lines of its extracted
text via a single cheap Claude call, cached per filename.

The mapping is persisted to data/supplier_map.json so re-runs do zero extra LLM
work. Map shape:
    { "<relative/pdf/path>": {"supplier": str, "text_path": str, "source": str} }
where source is "folder" or "llm".
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from anthropic import Anthropic

from .cost_tracker import CostTracker
from .extract_text import text_cache_path

log = logging.getLogger(__name__)

DETECT_MODEL_DEFAULT = "claude-haiku-4-5"

_DETECT_TOOL = {
    "name": "record_supplier",
    "description": "Record the supplier/vendor company that issued this invoice.",
    "input_schema": {
        "type": "object",
        "properties": {
            "supplier": {
                "type": "string",
                "description": (
                    "The supplier/vendor company name exactly as printed on the "
                    "invoice (the business that SENT the invoice, not the recipient). "
                    "Use a short canonical form, e.g. 'Acme Foods' not "
                    "'ACME FOODS PTY LTD - TAX INVOICE'."
                ),
            }
        },
        "required": ["supplier"],
    },
}


def discover_pdfs(raw_root: Path) -> list[Path]:
    """All *.pdf files anywhere under raw_root (recursive, case-insensitive)."""
    return sorted(
        p for p in raw_root.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf"
    )


def _slugify(name: str) -> str:
    """Filesystem-safe supplier slug for use as a JSON filename."""
    slug = re.sub(r"[^\w\-]+", "_", name.strip()).strip("_")
    return slug or "unknown"


def folder_supplier(pdf_path: Path, raw_root: Path) -> str | None:
    """Parent folder name relative to raw_root, or None if the PDF is flat in raw_root."""
    rel = pdf_path.resolve().relative_to(raw_root.resolve())
    if len(rel.parts) == 1:
        return None  # flat: lives directly in data/raw/
    return rel.parts[-2]


def detect_supplier_llm(
    text: str,
    client: Anthropic,
    cost: CostTracker,
    model: str = DETECT_MODEL_DEFAULT,
) -> str:
    """One-shot Claude call: read the first 30 lines, return the supplier name."""
    head = "\n".join(text.splitlines()[:30]).strip()
    if not head:
        return "unknown"

    resp = client.messages.create(
        model=model,
        max_tokens=200,
        tools=[_DETECT_TOOL],
        tool_choice={"type": "tool", "name": "record_supplier"},
        messages=[
            {
                "role": "user",
                "content": (
                    "Identify the supplier company that issued this invoice. "
                    "Here are the first lines of the invoice text:\n\n" + head
                ),
            }
        ],
    )
    cost.record(model, resp.usage)

    for block in resp.content:
        if block.type == "tool_use":
            supplier = (block.input or {}).get("supplier", "").strip()
            return supplier or "unknown"
    return "unknown"


def build_supplier_map(
    pdf_to_text: dict[Path, Path],
    raw_root: Path,
    text_root: Path,
    map_path: Path,
    client: Anthropic | None = None,
    cost: CostTracker | None = None,
    detect_model: str = DETECT_MODEL_DEFAULT,
) -> dict[str, dict]:
    """Build (or extend) the supplier map. Idempotent: existing entries are kept.

    `pdf_to_text` maps each PDF to its cached .txt path (output of extract_all).
    """
    raw_root = raw_root.resolve()
    existing: dict[str, dict] = {}
    if map_path.exists():
        existing = json.loads(map_path.read_text(encoding="utf-8"))

    supplier_map = dict(existing)
    detected = 0

    for pdf_path, cache_path in sorted(pdf_to_text.items()):
        rel = str(pdf_path.resolve().relative_to(raw_root))
        if rel in supplier_map:
            continue  # already mapped on a previous run

        supplier = folder_supplier(pdf_path, raw_root)
        source = "folder"

        if supplier is None:
            # Flat export -> detect from text via a cheap LLM call.
            if client is None or cost is None:
                supplier, source = "unknown", "flat-no-llm"
            else:
                text = cache_path.read_text(encoding="utf-8") if cache_path.exists() else ""
                supplier = detect_supplier_llm(text, client, cost, detect_model)
                source = "llm"
                detected += 1

        supplier_map[rel] = {
            "supplier": supplier,
            "supplier_slug": _slugify(supplier),
            "text_path": str(cache_path),
            "source": source,
        }

    map_path.parent.mkdir(parents=True, exist_ok=True)
    map_path.write_text(json.dumps(supplier_map, indent=2), encoding="utf-8")

    n_suppliers = len({v["supplier"] for v in supplier_map.values()})
    log.info(
        "Supplier map: %d PDFs across %d suppliers (%d detected via LLM this run)",
        len(supplier_map),
        n_suppliers,
        detected,
    )
    return supplier_map


def group_by_supplier(supplier_map: dict[str, dict]) -> dict[str, list[dict]]:
    """Group map entries by supplier slug -> list of {rel, supplier, text_path} dicts."""
    groups: dict[str, list[dict]] = {}
    for rel, entry in supplier_map.items():
        groups.setdefault(entry["supplier_slug"], []).append({"rel": rel, **entry})
    return groups
