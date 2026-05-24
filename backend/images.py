"""
Image ingestion helpers.

Two jobs:
  1. image_to_base64(data, media_type)
       Converts raw image bytes to a base64-encoded string.
       base64 (a binary-to-text encoding scheme that represents any sequence of
       bytes using only 64 printable ASCII characters) is the wire format the
       Anthropic API expects for inline image data. You can't embed raw binary
       in a JSON payload — base64 solves that.

  2. pdf_to_png_bytes(data)
       Renders the first page of a PDF to PNG bytes using PyMuPDF.
       PyMuPDF (also imported as `fitz`) can open a PDF from bytes in memory,
       rasterize any page to a pixel grid, and export it as PNG — no external
       tools (like Ghostscript or poppler) required on Windows.

Supported upload formats → what gets sent to Claude:
  JPEG / JPG  →  image/jpeg, raw bytes
  PNG         →  image/png, raw bytes
  WEBP        →  image/webp, raw bytes
  PDF         →  image/png, bytes from page 1 render
"""

import base64
import io

import fitz  # PyMuPDF — `fitz` is the legacy internal name kept for compatibility

# Accepted MIME types (Multipurpose Internet Mail Extensions — a standard label
# that tells software what kind of data a file contains, e.g. "image/jpeg")
ACCEPTED_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}
MAX_BYTES = 10 * 1024 * 1024  # 10 MB — large enough for any real receipt photo


def image_to_base64(data: bytes, media_type: str) -> str:
    """Encode raw image bytes as a base64 string.

    base64.b64encode() returns bytes (e.g. b'SGVsbG8='), so we .decode() to
    get a plain Python str that can be embedded in JSON.
    """
    return base64.b64encode(data).decode("utf-8")


def pdf_first_page_to_png(data: bytes, dpi: int = 150) -> bytes:
    """Render the first page of a PDF to PNG bytes.

    How it works:
      1. fitz.open() with stream= accepts bytes in memory — no temp file needed.
      2. doc[0] is the first page (0-indexed).
      3. get_pixmap(matrix=mat) rasterizes the page at the given DPI.
         mat = fitz.Matrix(scale, scale) where scale = dpi / 72
         (PDFs are defined at 72 points-per-inch, so scale=2 → 144 DPI).
      4. tobytes("png") compresses the raw pixel grid to a PNG byte stream.

    150 DPI is enough for Claude to read text clearly without making the
    image so large it eats into the token budget.
    """
    doc = fitz.open(stream=data, filetype="pdf")
    if len(doc) == 0:
        raise ValueError("PDF has no pages.")
    page = doc[0]
    scale = dpi / 72.0
    mat = fitz.Matrix(scale, scale)
    pix = page.get_pixmap(matrix=mat)
    return pix.tobytes("png")


def prepare_image(data: bytes, content_type: str) -> tuple[bytes, str]:
    """Normalise any accepted upload to (image_bytes, media_type) for Claude.

    Returns:
        (bytes, media_type_str) — ready to base64-encode and send.
    Raises:
        ValueError — for unsupported types or oversized files.
    """
    if len(data) > MAX_BYTES:
        mb = len(data) / (1024 * 1024)
        raise ValueError(f"File is {mb:.1f} MB — maximum allowed is 10 MB.")

    ct = content_type.lower().split(";")[0].strip()  # strip charset params

    if ct not in ACCEPTED_TYPES:
        raise ValueError(
            f"Unsupported file type: {ct!r}. "
            "Accepted: JPEG, PNG, WEBP, or PDF."
        )

    if ct == "application/pdf":
        png_bytes = pdf_first_page_to_png(data)
        return png_bytes, "image/png"

    return data, ct
