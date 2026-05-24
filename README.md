# Receipt & Invoice OCR Bot

Portfolio project #8 — drag-and-drop receipt scanner that uses Claude's vision to extract structured data from photos, scans, and PDF invoices in a single API call.

## Features

- Drag-and-drop or click-to-upload: JPEG, PNG, WEBP, or PDF (first page)
- Claude vision reads the image and extracts: merchant, date, total, subtotal, tax, tip, payment method, line items, auto-assigned category, confidence level
- Running expense ledger stored in SQLite — click any row to expand line items
- Summary panel: total spend + per-category bar chart
- One-click CSV export of the full ledger
- PDF invoices are rendered to PNG by PyMuPDF before being sent to Claude — no external tools needed

## Stack

| Layer     | Technology |
|-----------|------------|
| Backend   | Python · FastAPI · Anthropic SDK |
| Vision AI | `claude-sonnet-4-6` multimodal |
| PDF       | `PyMuPDF` (fitz) — page → PNG bytes |
| Storage   | SQLite (`sqlite3` stdlib) |
| Frontend  | Vanilla JS · drag-and-drop |

## Setup

```bash
python -m venv venv
venv\Scripts\activate        # Windows
pip install -r requirements.txt
cp .env.example .env         # add your ANTHROPIC_API_KEY
uvicorn backend.main:app --port 8006
```

Open http://localhost:8006

---

## The Core New Concept: Multimodal Claude Calls

Every previous project in this portfolio sent Claude plain text. Project #8 introduces **multimodal** input — the same API call carries both an image and a text instruction.

### What changes in the API call

In projects #4–6, the `messages` content was a simple string:

```python
messages=[{"role": "user", "content": "Current prices:\n\nBitcoin: $67,000..."}]
```

In project #8, `content` becomes a **list of typed blocks**:

```python
messages=[{
    "role": "user",
    "content": [
        {
            "type": "image",
            "source": {
                "type":       "base64",       # ← encoding format
                "media_type": "image/jpeg",   # ← MIME type of the image
                "data":       b64_string,     # ← the image bytes, base64-encoded
            },
        },
        {
            "type": "text",
            "text": "Extract all receipt fields.",
        },
    ],
}]
```

Claude reads the image block first, then the text instruction, then responds. The model "sees" the image the same way a human would — it reads text printed on receipts, understands layout (columns, totals at the bottom), and handles varied fonts and orientations.

### Why base64?

**base64** (a binary-to-text encoding scheme that represents arbitrary bytes using only 64 printable ASCII characters) is needed because JSON is a text format — you can't embed raw binary bytes in it without corrupting the payload. `base64.b64encode(image_bytes).decode()` converts the raw image data to a safe string that survives JSON serialization.

```python
import base64

raw_bytes = open("receipt.jpg", "rb").read()
b64_string = base64.b64encode(raw_bytes).decode("utf-8")
# b64_string is now a plain str like "iVBORw0KGgoAAAANSUhEUg..."
```

### Structured extraction from images via tool use

The real power comes from combining multimodal input with `tool_choice`:

```python
response = client.messages.create(
    model="claude-sonnet-4-6",
    tools=[EXTRACT_TOOL],
    tool_choice={"type": "tool", "name": "extract_receipt"},  # ← forced
    messages=[{"role": "user", "content": [image_block, text_block]}],
)
result = next(b for b in response.content if b.type == "tool_use").input
# result is already a validated Python dict — no parsing needed
```

`tool_choice` forces Claude to call the specific tool and return its input as a validated JSON object matching the schema — exactly the same guarantee as projects #4–6, now applied to image input. The result includes merchant, date, total, line items array, auto-assigned category, confidence level, and notes — all from a single call.

### PDF rendering (PyMuPDF)

PDF invoices can't be sent directly to the vision API. PyMuPDF renders the first page to PNG bytes in memory — no temp files, no external tools:

```python
import fitz  # PyMuPDF's legacy internal name

doc  = fitz.open(stream=pdf_bytes, filetype="pdf")  # open from bytes in memory
page = doc[0]                                         # first page
mat  = fitz.Matrix(150/72, 150/72)                   # 150 DPI scale (PDF = 72 pt/in)
pix  = page.get_pixmap(matrix=mat)                   # rasterise to pixel grid
png  = pix.tobytes("png")                            # compress to PNG bytes
# png is now ready to base64-encode and send to Claude
```

150 DPI (dots per inch — a measure of image resolution; higher = more detail) is enough for Claude to read all printed text without making the image so large it drives up token usage.

### Why Sonnet instead of Haiku?

This project uses `claude-sonnet-4-6` rather than the Haiku model used in earlier projects. Vision accuracy on real-world receipts — which may have unusual fonts, shadows, thermal print fading, or odd orientations — is meaningfully better on Sonnet. For a portfolio demo where extraction quality matters more than per-call cost, the trade-off is worth it.

## How it works (step by step)

1. User drops a file on the upload zone
2. Browser POSTs it as `multipart/form-data` to `POST /api/extract`
3. FastAPI reads the raw bytes and content type
4. `prepare_image()` validates size (max 10 MB), rejects unsupported formats, and converts PDF → PNG if needed
5. `extract_receipt()` base64-encodes the image and sends it to Claude Sonnet with `tool_choice` forced to `extract_receipt`
6. Claude returns a validated JSON object — merchant, date, total, line items, category, confidence
7. The result is saved to SQLite and returned to the browser
8. The frontend renders the extracted card, refreshes the ledger and stats panel

## Project structure

```
receipt-ocr-bot/
├── backend/
│   ├── __init__.py
│   ├── images.py      # base64 encoding, PDF→PNG via PyMuPDF, validation
│   ├── extractor.py   # vision Claude call, EXTRACT_TOOL schema
│   ├── database.py    # SQLite schema, insert, list, stats, export
│   └── main.py        # FastAPI routes
├── frontend/
│   └── index.html     # drop zone, extracted card, ledger, stats, CSV export
├── tests/
│   ├── make_test_receipt.py   # generates test_receipt.png + test_receipt.pdf
│   ├── test_receipt.png
│   └── test_receipt.pdf
├── requirements.txt
└── .env.example
```
