"""
Generates a fake receipt as a PNG and a single-page PDF in tests/.
Both assets use PyMuPDF (fitz) for rendering — the same vector font path
used in production for PDF-to-PNG conversion. This guarantees legible
text that Claude reads accurately, eliminating the trailing-digit
ambiguity that the old hand-coded bitmap font produced.

Run once to produce the test assets:
  venv\Scripts\python.exe tests\make_test_receipt.py
"""

from pathlib import Path
import fitz  # PyMuPDF

OUT_DIR = Path(__file__).parent

# ── Receipt content ───────────────────────────────────────────────────────────
RECEIPT_LINES = [
    "WHOLE FOODS MARKET",
    "123 MAIN ST, AUSTIN TX",
    "DATE: 2026-05-24",
    "--------------------------------",
    "ORGANIC BANANAS      $1.49",
    "ALMOND MILK          $4.99",
    "SOURDOUGH BREAD      $6.49",
    "FREE RANGE EGGS      $7.99",
    "KOMBUCHA 4PK         $11.99",
    "--------------------------------",
    "SUBTOTAL             $32.95",
    "TAX 8.25%             $2.72",
    "--------------------------------",
    "TOTAL                $35.67",
    "VISA ENDING 4242",
    "THANK YOU",
]

PAGE_W, PAGE_H = 240, 300
FONTSIZE       = 9
LINE_HEIGHT    = 14
MARGIN_X       = 20
MARGIN_Y       = 20


def _make_receipt_pdf_bytes() -> bytes:
    """Render the receipt as a PDF using PyMuPDF's vector font renderer."""
    doc  = fitz.open()
    page = doc.new_page(width=PAGE_W, height=PAGE_H)
    y    = MARGIN_Y
    for line in RECEIPT_LINES:
        page.insert_text((MARGIN_X, y), line, fontsize=FONTSIZE, color=(0, 0, 0))
        y += LINE_HEIGHT
    return doc.tobytes()


def _pdf_bytes_to_png_bytes(pdf_bytes: bytes, dpi: int = 150) -> bytes:
    """Rasterise the first page of a PDF to PNG bytes.

    This is the same function used in production (backend/images.py),
    so the test PNG goes through an identical code path to a real
    PDF upload — no special test-only rendering.
    """
    doc   = fitz.open(stream=pdf_bytes, filetype="pdf")
    page  = doc[0]
    scale = dpi / 72.0
    mat   = fitz.Matrix(scale, scale)
    pix   = page.get_pixmap(matrix=mat)
    return pix.tobytes("png")


# ── Generate both assets ──────────────────────────────────────────────────────
pdf_bytes = _make_receipt_pdf_bytes()
png_bytes = _pdf_bytes_to_png_bytes(pdf_bytes)

pdf_path = OUT_DIR / "test_receipt.pdf"
png_path = OUT_DIR / "test_receipt.png"

pdf_path.write_bytes(pdf_bytes)
print(f"PDF written: {pdf_path}  ({len(pdf_bytes):,} bytes)")

png_path.write_bytes(png_bytes)
print(f"PNG written: {png_path}  ({len(png_bytes):,} bytes)")
