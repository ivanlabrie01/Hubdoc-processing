# Hubdoc Cost Extractor

This tool turns your Hubdoc supplier invoices into two plain spreadsheets:

- **`latest_cost_per_sku.csv`** — your current cost for each product (SKU)
- **`line_items.csv`** — every line from every invoice (full history)

You don't need to know any code to use it. If you can double-click a file, you
can run it.

> **First-time setup** (installing the tool, your key, and the Google connection)
> is a one-time job in **[SETUP.md](SETUP.md)** — your consultant or Claude Code
> does it with you in a few minutes. Once that's done, the steps below are all
> you ever touch.

---

## Run it (the only step you do regularly)

1. **Double-click `run.command`** in this folder.
2. A black Terminal window opens and does the work — you'll see progress scroll by.
3. When it finishes, your results folder opens by itself. Open
   `latest_cost_per_sku.csv`.

That's the whole thing. Run it again whenever you want fresh numbers; it only
processes what's new, so repeat runs are fast and cheap.

> The very first time, macOS may warn "unidentified developer." Right-click
> `run.command` → **Open** → **Open**. You only do that once.

---

## Connect your Google Drive (one time, about 2 minutes)

This lets the tool pull invoices straight from Drive so you never download or
unzip anything.

1. Open your invoice folder in Google Drive.
2. Look at the web address. Copy the code after `/folders/`:

   `https://drive.google.com/drive/folders/`**`1AbCdEfGhIjK...`**  ← copy the bold part

3. Open the **`.env`** file in this folder (double-click it). Paste the code after
   `GOOGLE_DRIVE_FOLDER_ID=` so the line reads:

   `GOOGLE_DRIVE_FOLDER_ID=1AbCdEfGhIjK...`

4. Save the file and close it.

Now double-click `run.command`. **The first time only**, a browser window asks
you to sign in to Google and click **Allow** — this is read-only, so the tool can
read your invoice files but can't change or delete anything. After that it
remembers you, and every run just grabs the latest invoices on its own.

> Don't want to use Drive? Skip this section. Instead, drop your invoice PDFs
> (keeping each supplier's subfolder if you have them) into the **`data/raw`**
> folder, then double-click `run.command`.

---

## Your results

After a run, open the **`out`** folder:

- **`latest_cost_per_sku.csv`** — current cost per product. Put it beside your
  sell prices to see real margin on everything you stock.
- **`line_items.csv`** — the full history: every line of every invoice, searchable.

Both open in Numbers or Excel. The exact columns and what each one means are
listed in **[WHAT_YOU_GET.md](WHAT_YOU_GET.md)** — short, no code.

---

## What it costs to run

Reading your PDFs is **free** — that all happens on your own Mac. You only pay
for the AI step, which makes **one pass per supplier**. A full run of your invoice
library is roughly **US $15–30** in Anthropic credits. The exact figure prints at
the bottom of every run.

---

## If something looks off

**Just run it again.** It's always safe — it skips finished work and continues
where it left off. If a few invoices won't read, the run keeps going and tells
you which ones.

If you ever need it to redo a stage from scratch (for example after replacing
some invoices), that's in **[SETUP.md](SETUP.md) → "Re-running stages"** — or ask
your consultant / Claude Code to do it.
