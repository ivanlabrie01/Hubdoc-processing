"""Stage 3: turn each supplier's invoice text into structured JSON via Claude.

Two modes, same schema and output:

* **Live** (`parse_all_suppliers`) - one streamed Sonnet 4.6 call per supplier,
  run concurrently (asyncio.Semaphore). Results appear as each supplier finishes.
* **Batch** (`parse_all_suppliers_batch`) - all requests submitted to the
  Anthropic Message Batches API in one go, at **50% of the price**. Best for a
  big one-time run where you don't need results immediately; it completes within
  ~an hour. Survives a crash mid-poll (the batch id is persisted and re-attached).

Both force structured output via the tool-use pattern, split oversized suppliers
into chunks at invoice boundaries, write data/extracted/<slug>.json per supplier,
and skip suppliers already on disk (idempotent resume).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

from anthropic import Anthropic, AsyncAnthropic

from .cost_tracker import CostTracker

log = logging.getLogger(__name__)

PARSE_MODEL_DEFAULT = "claude-sonnet-4-6"
MAX_TOKENS_OUT = 16000
BATCH_DISCOUNT = 0.5  # Batch API is 50% off list price.

# Conservative chars-per-token so we under-estimate the budget rather than blow it.
CHARS_PER_TOKEN = 3
# Keep input chunks well under Sonnet's window so the JSON output also fits.
CHUNK_TOKEN_BUDGET = 100_000

_SYSTEM = (
    "You are a precise data-extraction engine for supplier invoices. You are "
    "given the raw text of one or more invoices from a single supplier, "
    "separated by markers. Extract every invoice and every line item exactly as "
    "printed. Use ISO dates (YYYY-MM-DD). If a value is genuinely absent, use an "
    "empty string for text fields and 0 for numeric fields. Do not invent data. "
    "Return your answer only through the `record_invoices` tool."
)

_PARSE_TOOL = {
    "name": "record_invoices",
    "description": "Record every invoice and its line items extracted from the supplied text.",
    "input_schema": {
        "type": "object",
        "properties": {
            "invoices": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "supplier": {"type": "string"},
                        "invoice_date": {
                            "type": "string",
                            "description": "Invoice date in YYYY-MM-DD format.",
                        },
                        "supplier_invoice_id": {
                            "type": "string",
                            "description": "The supplier's invoice number / reference.",
                        },
                        "currency": {
                            "type": "string",
                            "description": "ISO currency code, e.g. AUD, USD, NZD.",
                        },
                        "line_items": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "sku": {
                                        "type": "string",
                                        "description": "Product code / SKU. Use the "
                                        "description if no code is printed.",
                                    },
                                    "description": {"type": "string"},
                                    "qty": {"type": "number"},
                                    "unit_cost_ex_gst": {
                                        "type": "number",
                                        "description": "Unit cost excluding GST/tax.",
                                    },
                                    "unit_cost_inc_gst": {
                                        "type": "number",
                                        "description": "Unit cost including GST/tax.",
                                    },
                                },
                                "required": [
                                    "sku",
                                    "description",
                                    "qty",
                                    "unit_cost_ex_gst",
                                    "unit_cost_inc_gst",
                                ],
                            },
                        },
                    },
                    "required": [
                        "supplier",
                        "invoice_date",
                        "supplier_invoice_id",
                        "currency",
                        "line_items",
                    ],
                },
            }
        },
        "required": ["invoices"],
    },
}


# ---- shared helpers (used by both modes; pure, unit-testable) -------------

def _estimate_tokens(text: str) -> int:
    return len(text) // CHARS_PER_TOKEN


def _build_chunks(files: list[tuple[str, str]]) -> list[str]:
    """Group (name, text) pairs into chunks under CHUNK_TOKEN_BUDGET tokens each.

    Each file's text is wrapped with a boundary marker so the model can tell
    invoices apart. A single oversized file becomes its own (over-budget) chunk.
    """
    chunks: list[str] = []
    current: list[str] = []
    current_tokens = 0

    for name, text in files:
        block = f"\n\n===== INVOICE FILE: {name} =====\n\n{text}"
        block_tokens = _estimate_tokens(block)
        if current and current_tokens + block_tokens > CHUNK_TOKEN_BUDGET:
            chunks.append("".join(current))
            current, current_tokens = [], 0
        current.append(block)
        current_tokens += block_tokens

    if current:
        chunks.append("".join(current))
    return chunks


def _supplier_chunks(members: list[dict]) -> tuple[str, list[str]]:
    """Load a supplier's cached invoice texts and return (supplier_name, chunks)."""
    files: list[tuple[str, str]] = []
    for m in sorted(members, key=lambda x: x["rel"]):
        tp = Path(m["text_path"])
        if tp.exists():
            files.append((Path(m["rel"]).name, tp.read_text(encoding="utf-8")))
    supplier_name = members[0]["supplier"] if members else ""
    return supplier_name, _build_chunks(files)


def _invoices_from_message(message) -> list[dict]:
    """Pull the `invoices` list out of a tool_use response block."""
    for block in message.content:
        if block.type == "tool_use":
            return (block.input or {}).get("invoices", []) or []
    return []


def _write_supplier_json(
    extracted_dir: Path, slug: str, supplier_name: str, invoices: list[dict]
) -> None:
    for inv in invoices:
        if not inv.get("supplier"):
            inv["supplier"] = supplier_name
    payload = {"supplier": supplier_name, "supplier_slug": slug, "invoices": invoices}
    extracted_dir.mkdir(parents=True, exist_ok=True)
    (extracted_dir / f"{slug}.json").write_text(
        json.dumps(payload, indent=2), encoding="utf-8"
    )


def _prepare_requests(groups: dict[str, list[dict]], extracted_dir: Path) -> list[dict]:
    """Flatten suppliers (not already extracted) into per-chunk request descriptors."""
    requests: list[dict] = []
    for slug, members in groups.items():
        if (extracted_dir / f"{slug}.json").exists():
            continue
        supplier_name, chunks = _supplier_chunks(members)
        if len(chunks) > 1:
            log.warning(
                "Supplier '%s' exceeds the token budget; splitting into %d chunks.",
                slug,
                len(chunks),
            )
        for ci, chunk in enumerate(chunks):
            requests.append(
                {"slug": slug, "supplier": supplier_name, "chunk_index": ci, "text": chunk}
            )
    return requests


# ---- live mode (streamed, concurrent) ------------------------------------

async def _call_once(client: AsyncAnthropic, cost: CostTracker, model: str, content: str) -> list[dict]:
    async with client.messages.stream(
        model=model,
        max_tokens=MAX_TOKENS_OUT,
        system=_SYSTEM,
        tools=[_PARSE_TOOL],
        tool_choice={"type": "tool", "name": "record_invoices"},
        messages=[{"role": "user", "content": content}],
    ) as stream:
        final = await stream.get_final_message()

    cost.record(model, final.usage)
    if final.stop_reason == "max_tokens":
        log.warning(
            "A supplier chunk hit the output token cap (%d); some invoices may be "
            "missing. Consider lowering CHUNK_TOKEN_BUDGET.",
            MAX_TOKENS_OUT,
        )
    return _invoices_from_message(final)


async def _parse_supplier(
    client: AsyncAnthropic,
    cost: CostTracker,
    sem: asyncio.Semaphore,
    model: str,
    slug: str,
    members: list[dict],
    extracted_dir: Path,
) -> tuple[str, int]:
    out_path = extracted_dir / f"{slug}.json"
    if out_path.exists():
        existing = json.loads(out_path.read_text(encoding="utf-8"))
        return slug, len(existing.get("invoices", []))

    supplier_name, chunks = _supplier_chunks(members)
    if not chunks:
        return slug, 0

    invoices: list[dict] = []
    async with sem:
        for chunk in chunks:
            invoices.extend(await _call_once(client, cost, model, chunk))

    _write_supplier_json(extracted_dir, slug, supplier_name, invoices)
    return slug, len(invoices)


async def parse_all_suppliers(
    groups: dict[str, list[dict]],
    extracted_dir: Path,
    cost: CostTracker,
    model: str = PARSE_MODEL_DEFAULT,
    concurrency: int = 5,
    api_key: str | None = None,
) -> dict[str, int]:
    """Live mode: one streamed Claude call per supplier, semaphore-capped. Idempotent."""
    client = AsyncAnthropic(api_key=api_key) if api_key else AsyncAnthropic()
    sem = asyncio.Semaphore(concurrency)

    tasks = [
        _parse_supplier(client, cost, sem, model, slug, members, extracted_dir)
        for slug, members in groups.items()
    ]
    results: dict[str, int] = {}
    for coro in asyncio.as_completed(tasks):
        slug, n = await coro
        results[slug] = n
        log.info("Parsed supplier '%s': %d invoices", slug, n)

    await client.close()
    return results


# ---- batch mode (Message Batches API, 50% off) ---------------------------

def _collect_batch_results(
    client: Anthropic,
    cost: CostTracker,
    model: str,
    batch_id: str,
    meta: dict[str, dict],
    extracted_dir: Path,
) -> dict[str, int]:
    """Read a finished batch's results, merge chunks per supplier, write JSON."""
    per_slug: dict[str, dict] = {}
    for result in client.messages.batches.results(batch_id):
        r = meta.get(result.custom_id)
        if r is None:
            continue
        if result.result.type != "succeeded":
            log.error(
                "Batch request %s (supplier '%s') %s",
                result.custom_id,
                r["slug"],
                result.result.type,
            )
            continue
        msg = result.result.message
        cost.record(model, msg.usage, discount=BATCH_DISCOUNT)
        entry = per_slug.setdefault(r["slug"], {"supplier": r["supplier"], "chunks": {}})
        entry["chunks"][r["chunk_index"]] = _invoices_from_message(msg)

    results: dict[str, int] = {}
    for slug, entry in per_slug.items():
        invoices: list[dict] = []
        for ci in sorted(entry["chunks"]):
            invoices.extend(entry["chunks"][ci])
        _write_supplier_json(extracted_dir, slug, entry["supplier"], invoices)
        results[slug] = len(invoices)
        log.info("Parsed supplier '%s': %d invoices (batch)", slug, len(invoices))
    return results


def parse_all_suppliers_batch(
    groups: dict[str, list[dict]],
    extracted_dir: Path,
    cost: CostTracker,
    model: str = PARSE_MODEL_DEFAULT,
    poll_interval: int = 30,
    state_path: Path | None = None,
    api_key: str | None = None,
) -> dict[str, int]:
    """Batch mode: submit every supplier chunk to the Batches API (50% off). Idempotent."""
    client = Anthropic(api_key=api_key) if api_key else Anthropic()

    # Resume a batch left in flight by a previous (crashed) run.
    if state_path and state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        batch_id, meta = state["batch_id"], state["meta"]
        log.info("Re-attaching to in-flight batch %s", batch_id)
        _wait_for_batch(client, batch_id, poll_interval)
        results = _collect_batch_results(client, cost, model, batch_id, meta, extracted_dir)
        state_path.unlink(missing_ok=True)
        return results

    reqs = _prepare_requests(groups, extracted_dir)
    if not reqs:
        log.info("All suppliers already extracted; nothing to batch.")
        return {}

    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request

    meta: dict[str, dict] = {}
    batch_requests = []
    for i, r in enumerate(reqs):
        cid = f"req-{i}"
        meta[cid] = r
        batch_requests.append(
            Request(
                custom_id=cid,
                params=MessageCreateParamsNonStreaming(
                    model=model,
                    max_tokens=MAX_TOKENS_OUT,
                    system=_SYSTEM,
                    tools=[_PARSE_TOOL],
                    tool_choice={"type": "tool", "name": "record_invoices"},
                    messages=[{"role": "user", "content": r["text"]}],
                ),
            )
        )

    batch = client.messages.batches.create(requests=batch_requests)
    log.info(
        "Submitted batch %s: %d requests across %d suppliers (50%% off). Polling...",
        batch.id,
        len(batch_requests),
        len({r["slug"] for r in reqs}),
    )
    if state_path:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(
            json.dumps({"batch_id": batch.id, "meta": meta}, indent=2), encoding="utf-8"
        )

    _wait_for_batch(client, batch.id, poll_interval)
    results = _collect_batch_results(client, cost, model, batch.id, meta, extracted_dir)
    if state_path:
        state_path.unlink(missing_ok=True)
    return results


def _wait_for_batch(client: Anthropic, batch_id: str, poll_interval: int) -> None:
    while True:
        b = client.messages.batches.retrieve(batch_id)
        if b.processing_status == "ended":
            return
        counts = b.request_counts
        log.info(
            "Batch %s: %s (processing=%s succeeded=%s errored=%s)",
            batch_id,
            b.processing_status,
            counts.processing,
            counts.succeeded,
            counts.errored,
        )
        time.sleep(poll_interval)
