"""Hubdoc invoice -> cost-per-SKU extraction pipeline.

Stages (each cached / idempotent so re-runs redo zero work):
  1. extract_text   - PDF text layer via pdfplumber, OCR fallback, cached to data/text/
  2. group_suppliers - folder-based grouping, LLM fallback for flat exports
  3. parse_invoices - one Claude (Sonnet 4.6) call per supplier -> data/extracted/<supplier>.json
  4. aggregate       - pandas -> out/line_items.csv + out/latest_cost_per_sku.csv
"""

__version__ = "0.1.0"
