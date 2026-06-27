# What you get out of it

You don't tell the tool anything or write any prompt. It already knows exactly
what to pull from every invoice, and it pulls the same fields every time. Here's
the full list.

## Two spreadsheets

After a run, the `out` folder has:

- **`line_items.csv`** — every line from every invoice (your full cost history)
- **`latest_cost_per_sku.csv`** — one row per product, showing your most recent cost

Both have the same columns.

## The columns

For each invoice:

| Column | What it is |
|---|---|
| `supplier` | The supplier/vendor who issued the invoice |
| `invoice_date` | Invoice date (YYYY-MM-DD) |
| `supplier_invoice_id` | The supplier's invoice number / reference |
| `currency` | Currency on the invoice (e.g. AUD) |

For each product line on that invoice:

| Column | What it is |
|---|---|
| `sku` | Product code / SKU (the line description is used if no code is printed) |
| `description` | What the line says the product is |
| `qty` | Quantity on that line |
| `unit_cost_ex_gst` | Cost per unit, excluding GST/tax |
| `unit_cost_inc_gst` | Cost per unit, including GST/tax |

`latest_cost_per_sku.csv` is the same table reduced to one row per SKU — the most
recent invoice that SKU appeared on. Put it next to your sell prices and you have
true margin on every product.

## What it does *not* do

- It doesn't guess or estimate costs — it reads what's printed on the invoice.
- It doesn't change anything in Google Drive (read-only).
- It doesn't need you to label or sort the invoices. If they're in supplier
  subfolders it uses those; if they're in one flat pile it works out the supplier
  from the invoice text.

If an invoice is missing a field (say, no GST line), that field comes through
blank or 0 rather than being made up.
