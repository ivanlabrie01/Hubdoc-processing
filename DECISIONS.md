# Decisions

Choices made where the brief left a genuine ambiguity. The conservative option
was taken in each case.

1. **Text cache mirrors the `data/raw/` layout.** Extracted text is written to
   `data/text/<same relative path>.txt`. For the common folder-based export this
   is exactly `data/text/<supplier>/<filename>.txt` as specified. For a *flat*
   export (PDFs directly in `data/raw/`) the cache is `data/text/<filename>.txt`,
   and the detected supplier lives in `data/supplier_map.json`. This keeps the
   expensive, zero-token text-extraction stage completely independent of the LLM
   supplier-detection step, so neither stage can invalidate the other's cache.

2. **Supplier detection defaults to Haiku 4.5, not Sonnet 4.6.** Detecting a
   vendor from the first 30 lines is a trivial classification, and it only runs
   for flat exports. Sonnet 4.6 is still used for the actual invoice parsing as
   specified. Override with `--detect-model`.

3. **Chunk budget is 100k input tokens with a conservative `chars/3` token
   estimate.** The brief says chunk at ~150k; we under-shoot deliberately so the
   structured JSON *output* also fits inside one 16k-token response. Suppliers
   over budget are split at invoice boundaries with a logged warning, and the
   results are merged.

4. **Tool schema is not `strict`.** Real invoices have missing/odd fields; a
   strict schema would force the model to fabricate. Instead the schema requires
   the fields and the system prompt instructs the model to use `""` / `0` when a
   value is genuinely absent, then aggregation handles blanks.

5. **`latest_cost_per_sku.csv` drops rows with a blank SKU** before the
   `groupby('sku').last()`, since a blank SKU is not a real product key. When an
   invoice line has no printed product code, the model is told to use the line
   description as the SKU so the line still survives.

6. **Extended thinking is off.** Structured extraction does not benefit from it,
   and leaving it off is cheaper — consistent with the low-token-cost goal.

7. **Output is capped at 16k tokens per call and streamed.** Streaming avoids
   HTTP timeouts on large responses; if a response still hits the cap we log a
   warning rather than silently truncating.

8. **Google Drive sync added (client-requested deviation).** The original brief
   said *not* to integrate the Drive API and to use Drive's manual "Download"
   button instead. The client subsequently asked for live Drive sync, so it was
   added as an optional Stage 0 (`src/extractor/drive.py`), off unless
   `GOOGLE_DRIVE_FOLDER_ID` is set. It uses OAuth (read-only, browser consent,
   cached token) rather than a service account, because the invoices live in the
   client's own personal Drive. The manual download path still works unchanged
   when Drive sync is not configured.
