"""
Receipt & Invoice OCR Bot — FastAPI backend (portfolio #8)

Endpoints:
  POST /api/extract         multipart upload → Claude vision → JSON + saves to SQLite
  GET  /api/receipts        paginated ledger, newest first
  GET  /api/stats           grand total + per-category breakdown
  GET  /api/export.csv      full ledger as a flat CSV download
"""

import csv
import io
import os
from pathlib import Path

import truststore
truststore.inject_into_ssl()

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from backend.database import get_all_for_export, get_stats, init_db, insert_receipt, list_receipts
from backend.extractor import extract_receipt
from backend.images import prepare_image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=True)

app = FastAPI(title="Receipt & Invoice OCR Bot")
FRONTEND = PROJECT_ROOT / "frontend"

init_db()


# ── POST /api/extract ─────────────────────────────────────────────────────────

@app.post("/api/extract")
async def api_extract(file: UploadFile = File(...)):
    """Accept a receipt image or PDF, extract structured data, save to SQLite.

    UploadFile gives us:
      file.filename    — original filename (for display)
      file.content_type — MIME type the browser reported
      await file.read() — raw bytes

    We pass the raw bytes + content_type to prepare_image(), which handles
    validation, size checks, and PDF-to-PNG conversion. The resulting image
    bytes go straight to Claude — no temp files written to disk.
    """
    raw = await file.read()
    filename = file.filename or "receipt"

    # ── Validation + format normalisation ────────────────────────────────────
    try:
        image_bytes, media_type = prepare_image(raw, file.content_type or "")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    # ── Vision Claude extraction ──────────────────────────────────────────────
    try:
        extracted = extract_receipt(image_bytes, media_type)
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=f"Extraction error: {exc}")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Claude API error: {exc}")

    # ── Persist to SQLite ─────────────────────────────────────────────────────
    receipt_id = insert_receipt(filename, extracted)

    return JSONResponse({"id": receipt_id, **extracted})


# ── GET /api/receipts ─────────────────────────────────────────────────────────

@app.get("/api/receipts")
async def api_receipts(limit: int = 50, offset: int = 0):
    """Return receipts from SQLite, newest first.

    `limit` and `offset` are query parameters for pagination:
      GET /api/receipts?limit=20&offset=40
    Defaults: limit=50, offset=0 (first 50 receipts).
    """
    rows = list_receipts(limit=min(limit, 200), offset=offset)
    return JSONResponse(rows)


# ── GET /api/stats ────────────────────────────────────────────────────────────

@app.get("/api/stats")
async def api_stats():
    """Return grand total spend and per-category breakdown."""
    return JSONResponse(get_stats())


# ── GET /api/export.csv ───────────────────────────────────────────────────────

@app.get("/api/export.csv")
async def api_export():
    """Stream the full ledger as a CSV download.

    StreamingResponse with media_type="text/csv" and a Content-Disposition
    header tells the browser to download the file rather than display it.
    We build the CSV in memory using csv.DictWriter — no temp file needed.
    """
    rows = get_all_for_export()
    if not rows:
        raise HTTPException(status_code=404, detail="No receipts to export.")

    buf = io.StringIO()
    fields = [
        "id", "filename", "merchant", "date", "total", "subtotal", "tax",
        "tip", "fees", "payment_method", "currency", "category", "line_items",
        "confidence", "notes", "created_at",
    ]
    writer = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    buf.seek(0)

    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=receipts.csv"},
    )


app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
