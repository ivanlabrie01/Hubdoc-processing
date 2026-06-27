#!/bin/bash
# Double-clickable launcher for non-technical users (macOS).
# Finder runs this from "/", so cd into the script's own folder first.
cd "$(dirname "$0")" || exit 1

# Homebrew + uv install locations (Apple Silicon, Intel, user-local).
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"

echo "============================================="
echo "  Hubdoc Cost Extractor"
echo "============================================="
echo

# 1. uv must be installed (one-time: brew install uv tesseract poppler).
if ! command -v uv >/dev/null 2>&1; then
  echo "❌ 'uv' is not installed yet."
  echo "   Open Terminal and run:  brew install uv tesseract poppler"
  echo
  read -r -p "Press Enter to close..."
  exit 1
fi

# 2. First-run: make sure the settings file exists and has a key.
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created your settings file (.env) — opening it now."
  echo
  echo "Fill in TWO lines, save, then double-click me again:"
  echo "  1) ANTHROPIC_API_KEY=    your Anthropic key (starts with sk-ant-)"
  echo "  2) GOOGLE_DRIVE_FOLDER_ID=   your Drive invoice folder ID"
  echo "     (the part after /folders/ in the Drive web address)"
  echo "  Tip: leave line 2 blank if you'd rather drop PDFs into data/raw yourself."
  open -e .env 2>/dev/null || true
  read -r -p "Press Enter to close..."
  exit 0
fi

if grep -q "sk-ant-xxxx" .env 2>/dev/null; then
  echo "⚠️  Your API key still looks like the placeholder."
  echo "   Open .env and paste your real key (starts with sk-ant-)."
  open -e .env 2>/dev/null || true
  read -r -p "Press Enter to close..."
  exit 1
fi

# 3. Have any invoices been added? (Skipped if Drive sync is configured — the
#    pipeline will pull them from Google Drive itself.)
drive_configured=no
if grep -Eq '^GOOGLE_DRIVE_FOLDER_ID=.+' .env 2>/dev/null; then
  drive_configured=yes
fi
if [ "$drive_configured" = "no" ] && \
   [ -z "$(find data/raw -type f -iname '*.pdf' 2>/dev/null | head -1)" ]; then
  echo "⚠️  No PDFs found in data/raw/"
  echo "   Either set GOOGLE_DRIVE_FOLDER_ID in .env to pull from Google Drive,"
  echo "   or download your invoice folder from Drive, unzip it, and drop the"
  echo "   files (or supplier subfolders) into:"
  echo "      $(pwd)/data/raw"
  open data/raw 2>/dev/null || true
  read -r -p "Press Enter to close..."
  exit 1
fi

# 4. Install dependencies (fast no-op after the first time) and run.
echo "Installing/updating tools (first run takes a minute)..."
uv sync || { echo "❌ uv sync failed."; read -r -p "Press Enter to close..."; exit 1; }
echo
echo "Running the pipeline..."
echo
uv run python scripts/run_pipeline.py
status=$?

echo
if [ $status -eq 0 ]; then
  echo "✅ Done. Opening your results folder..."
  open out 2>/dev/null || true
else
  echo "❌ The run stopped with an error (see the messages above)."
fi
read -r -p "Press Enter to close..."
exit $status
