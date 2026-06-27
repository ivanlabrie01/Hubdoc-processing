"""Stage 1: PDF -> text, zero tokens.

Uses pdfplumber's text layer first (free, fast). If a PDF yields < MIN_CHARS
characters it is almost certainly a scan, so we fall back to OCR via
pdf2image + pytesseract. Extracted text is cached at a path that mirrors the
PDF's location under data/raw/ -> data/text/ (so folder-based exports land at
data/text/<supplier>/<filename>.txt). Re-runs skip any PDF whose .txt already
exists and is non-empty.

CPU-bound work runs in a ProcessPoolExecutor.
"""

from __future__ import annotations

import logging
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import pdfplumber
from tqdm import tqdm

log = logging.getLogger(__name__)

# Below this many extracted characters we assume the PDF is a scan and OCR it.
MIN_CHARS = 50

# Suppress pdfminer's very chatty per-page warnings on malformed PDFs.
logging.getLogger("pdfminer").setLevel(logging.ERROR)
logging.getLogger("pdfplumber").setLevel(logging.ERROR)


def text_cache_path(pdf_path: Path, raw_root: Path, text_root: Path) -> Path:
    """Mirror the PDF's location under raw_root into text_root, with a .txt suffix."""
    rel = pdf_path.resolve().relative_to(raw_root.resolve())
    return (text_root / rel).with_suffix(".txt")


def _extract_with_pdfplumber(pdf_path: Path) -> str:
    parts: list[str] = []
    with pdfplumber.open(str(pdf_path)) as pdf:
        for page in pdf.pages:
            parts.append(page.extract_text() or "")
    return "\n".join(parts).strip()


def _extract_with_ocr(pdf_path: Path) -> str:
    """OCR fallback. Imported lazily so the module loads without poppler/tesseract."""
    try:
        import pytesseract
        from pdf2image import convert_from_path
    except ImportError as exc:  # pragma: no cover - environment dependent
        raise RuntimeError(
            f"OCR is required for {pdf_path.name} but pdf2image/pytesseract are "
            "not importable. Install system deps: brew install tesseract poppler"
        ) from exc

    images = convert_from_path(str(pdf_path), dpi=300)
    return "\n".join(pytesseract.image_to_string(img) for img in images).strip()


def extract_text_from_pdf(pdf_path: Path) -> tuple[str, str]:
    """Return (text, method) where method is 'pdfplumber' or 'ocr'."""
    text = ""
    try:
        text = _extract_with_pdfplumber(pdf_path)
    except Exception as exc:  # corrupt PDF, encryption, etc. -> try OCR
        log.warning("pdfplumber failed on %s (%s); trying OCR", pdf_path.name, exc)

    if len(text) >= MIN_CHARS:
        return text, "pdfplumber"

    text = _extract_with_ocr(pdf_path)
    return text, "ocr"


# ---- ProcessPool worker --------------------------------------------------

def _extract_worker(job: tuple[str, str]) -> tuple[str, str, str]:
    """Top-level (picklable) worker: extract one PDF and write its cache file.

    Returns (cache_path, status, detail). status in {written, cached, error}.
    """
    pdf_str, cache_str = job
    pdf_path, cache_path = Path(pdf_str), Path(cache_str)

    if cache_path.exists() and cache_path.stat().st_size > 0:
        return cache_str, "cached", ""

    try:
        text, method = extract_text_from_pdf(pdf_path)
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(text, encoding="utf-8")
        return cache_str, "written", method
    except Exception as exc:  # noqa: BLE001 - report, don't crash the pool
        return cache_str, "error", str(exc)


def extract_all(
    pdf_paths: list[Path],
    raw_root: Path,
    text_root: Path,
    max_workers: int | None = None,
) -> dict[Path, Path]:
    """Extract text for every PDF (in parallel), caching each result.

    Returns {pdf_path: cache_path} for PDFs whose text is available (cached or
    freshly written). PDFs that errored are logged and omitted from the map.
    """
    if max_workers is None:
        max_workers = max(1, (os.cpu_count() or 2) - 1)

    jobs = [
        (str(p), str(text_cache_path(p, raw_root, text_root))) for p in pdf_paths
    ]
    by_cache = {str(text_cache_path(p, raw_root, text_root)): p for p in pdf_paths}

    result: dict[Path, Path] = {}
    written = cached = errored = 0

    with ProcessPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(_extract_worker, job) for job in jobs]
        for fut in tqdm(
            as_completed(futures), total=len(futures), desc="Extracting text", unit="pdf"
        ):
            cache_str, status, detail = fut.result()
            pdf_path = by_cache[cache_str]
            if status == "error":
                errored += 1
                log.error("Text extraction failed for %s: %s", pdf_path.name, detail)
                continue
            if status == "written":
                written += 1
            else:
                cached += 1
            result[pdf_path] = Path(cache_str)

    log.info(
        "Text extraction: %d written, %d already cached, %d errored",
        written,
        cached,
        errored,
    )
    return result
