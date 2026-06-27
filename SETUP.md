# Setup (one-time, technical)

This is the install-and-configure job done **once**, by whoever is setting the
tool up (the consultant, or Claude Code working alongside the client). After
this, the client only ever double-clicks `run.command` — see
[README.md](README.md).

Everything below runs in the **Terminal** app (Cmd+Space → type "Terminal").

---

## 1. Install the tools (one-time)

```bash
# Homebrew (Mac package manager) — skip if already installed
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# uv runs the Python; tesseract + poppler let it read scanned (image-only) invoices
brew install uv tesseract poppler
```

Then, from inside the `hubdoc-cost-extractor` folder, install the project's
dependencies (creates a local `.venv`, takes a minute):

```bash
uv sync
```

## 2. Settings file and Anthropic key

```bash
cp .env.example .env
open -e .env
```

Fill in:

- `ANTHROPIC_API_KEY=` — from <https://console.anthropic.com/> (starts with `sk-ant-`).
- `GOOGLE_DRIVE_FOLDER_ID=` — optional; the client can paste this themselves
  later (README explains how). Leave blank to use the manual `data/raw` flow.
- `GOOGLE_SHEET_ID=` — optional; only for the Sheets push (section 5).

## 3. Connect Google Drive (so the client's part is just a paste)

The client should never have to touch Google Cloud. You create one OAuth client
and drop the file in; from then on the client just pastes a folder ID and clicks
"Allow" once.

1. Go to the [Google Cloud Console](https://console.cloud.google.com/) and create
   (or pick) a project.
2. **Enable the Google Drive API** for that project
   (APIs & Services → Library → "Google Drive API" → Enable).
3. APIs & Services → **Credentials** → Create Credentials → **OAuth client ID** →
   application type **Desktop app**. Download the JSON.
4. Save that file as **`credentials.json`** in the repo root (next to
   `run.command`).
5. On the OAuth consent screen, add the client's Google account as a **Test user**
   (or publish the app). Scope used is read-only (`drive.readonly`).

That's all on your side. The client then:
- pastes their Drive folder ID into `.env` (README walks them through it), and
- clicks **Allow** in the browser the first time they run it.

**Running against someone else's shared folder.** The tool authenticates as
whoever completes the browser login and accesses the folder by its ID — so it
works equally well when the folder is *shared with* the signed-in account, not
just owned by it. Common setup for a consulting run: the client shares the Drive
folder with your Google account, you put that folder's ID in `.env`, and you log
in as the account the folder was shared to. The folder shows up under "Shared
with me"; grab its ID from the URL the same way. Read-only access (`drive.readonly`)
is enough — the client's files can't be modified or deleted.

The login token is cached at `data/google_token.json`, so consent is a one-time
prompt. `credentials.json` and the token are git-ignored.

> Test the Drive connection on its own without running the whole pipeline:
> ```bash
> uv run python scripts/sync_drive.py
> ```

## 4. Run it

Double-click `run.command`, or from Terminal:

```bash
uv run python scripts/run_pipeline.py
```

Useful flags (`uv run python scripts/run_pipeline.py --help` for the full list):

| Flag | Default | What it does |
|------|---------|--------------|
| `--drive-folder-id` | `GOOGLE_DRIVE_FOLDER_ID` in `.env` | Drive folder to sync first |
| `--parse-model` | `claude-sonnet-4-6` | Model used to extract invoices |
| `--detect-model` | `claude-haiku-4-5` | Cheap model for supplier detection (flat exports only) |
| `--concurrency` | `5` | Parallel supplier extractions |
| `--max-workers` | CPU count − 1 | Processes used for local PDF text extraction |
| `--batch` | off | Use the Batch API for the AI step — see below |

### Batch mode (50% off — recommended for the big first run)

The AI step can run through the Anthropic **Message Batches API**, which is
**half price**. The trade-off is it's asynchronous: instead of results streaming
in live, the whole job is submitted at once and completes within ~an hour (the
script waits and polls). For a one-time run over thousands of invoices, this is
the cheapest option.

Turn it on either way:

```bash
uv run python scripts/run_pipeline.py --batch
# or set BATCH=1 in .env (then even the double-click launcher uses it)
```

It's crash-safe: the batch id is saved to `data/batch_state.json`, so if the
script is interrupted while waiting, re-running re-attaches to the same batch
instead of paying for a new one. Suppliers already written to
`data/extracted/` are skipped, exactly as in live mode.

**Cheaper still:** combine with the smaller model —
`--batch --parse-model claude-haiku-4-5` is roughly batch (½) × Haiku (~⅓) off
the Sonnet live price. Haiku is less accurate on messy invoices, so spot-check a
sample before trusting a full Haiku run.

---

## Re-running stages

The pipeline caches every stage, so re-running is always safe and does no
duplicate work. To force a stage to redo its work, delete its cache, then run
again:

```bash
rm -rf data/text          # re-read all PDFs (e.g. you replaced files)
rm -rf data/extracted     # re-run AI extraction for every supplier
rm data/extracted/Acme_Foods.json   # re-extract just one supplier
rm data/supplier_map.json # re-detect suppliers (only matters for flat exports)

# Start completely fresh:
rm -rf data/text data/extracted data/supplier_map.json out/*.csv
```

Re-pulling from Drive only downloads PDFs that aren't already local (matched by
file size), so it's cheap to repeat.

---

## 5. Optional: push results to Google Sheets

Not run automatically.

1. Create a Google **service account**, download its JSON key, save it here as
   `service_account.json`.
2. Enable the **Google Sheets API** for that project.
3. Share the target sheet (Editor) with the service account's email
   (`...@your-project.iam.gserviceaccount.com`, found inside the JSON).
4. Put the sheet ID in `.env` as `GOOGLE_SHEET_ID=` (the long code in the sheet
   URL between `/d/` and `/edit`).
5. Run:
   ```bash
   uv run python scripts/push_to_sheets.py
   ```
   Writes two tabs: `line_items` and `latest_cost_per_sku`.

---

## How it works

```
(optional) Google Drive folder
        │  0. drive.py   OAuth pull, mirrors subfolders -> data/raw/
        ▼
data/raw/<supplier>/*.pdf
        │  1. extract_text.py   pdfplumber text layer, OCR fallback (local, free)
        ▼
data/text/<supplier>/*.txt
        │  2. group_suppliers.py   folder name, or AI detection for flat exports
        ▼
data/supplier_map.json
        │  3. parse_invoices.py   one Claude (Sonnet 4.6) call per supplier
        ▼
data/extracted/<supplier>.json
        │  4. aggregate.py   pandas, no AI
        ▼
out/line_items.csv  +  out/latest_cost_per_sku.csv
```

It stays cheap because stages 0, 1, 2, and 4 use **zero AI tokens** — text comes
out of the PDFs locally, and only stage 3 calls the model, once per supplier
(splitting very large suppliers into chunks). Ballpark for a 1.3 GB / ~2,500-
invoice / ~30-supplier library: **US $15–30** at Sonnet 4.6 pricing ($3 / 1M
input tokens, $15 / 1M output tokens), driven by how much invoice text is sent,
not the number of files.

Design notes and the deliberate deviations from the original brief are in
[DECISIONS.md](DECISIONS.md).
