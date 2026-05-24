"""
Generates a fake receipt as a PNG and a single-page PDF in tests/.
Run once to produce the test assets:
  venv\Scripts\python.exe tests\make_test_receipt.py
"""

import struct
import zlib
from pathlib import Path

import fitz  # PyMuPDF

OUT_DIR = Path(__file__).parent


def _make_png_bytes(width: int, height: int, lines: list[str]) -> bytes:
    """Build a minimal white-background PNG with black text using only stdlib.

    PNG structure (Portable Network Graphics — a lossless image format):
      8-byte signature
      IHDR chunk  (image header: width, height, bit depth, colour type)
      IDAT chunk  (compressed pixel rows)
      IEND chunk  (end marker)

    Each row is a raw-byte stream: 1 filter byte (0x00 = None) + RGB triples.
    We don't embed a real font — instead we stamp each character using a 5×7
    bitmap font encoded below. Good enough for a test receipt.
    """
    # ── Tiny 5×7 bitmap font (uppercase + digits + symbols) ─────────────────
    # Each char is 5 columns × 7 rows, packed as 7 ints (one per row, 5 bits wide).
    GLYPHS: dict[str, list[int]] = {
        " ": [0,0,0,0,0,0,0],
        "A": [0b01110,0b10001,0b10001,0b11111,0b10001,0b10001,0b10001],
        "B": [0b11110,0b10001,0b10001,0b11110,0b10001,0b10001,0b11110],
        "C": [0b01110,0b10001,0b10000,0b10000,0b10000,0b10001,0b01110],
        "D": [0b11110,0b10001,0b10001,0b10001,0b10001,0b10001,0b11110],
        "E": [0b11111,0b10000,0b10000,0b11110,0b10000,0b10000,0b11111],
        "F": [0b11111,0b10000,0b10000,0b11110,0b10000,0b10000,0b10000],
        "G": [0b01110,0b10001,0b10000,0b10111,0b10001,0b10001,0b01111],
        "H": [0b10001,0b10001,0b10001,0b11111,0b10001,0b10001,0b10001],
        "I": [0b11111,0b00100,0b00100,0b00100,0b00100,0b00100,0b11111],
        "J": [0b11111,0b00010,0b00010,0b00010,0b00010,0b10010,0b01100],
        "K": [0b10001,0b10010,0b10100,0b11000,0b10100,0b10010,0b10001],
        "L": [0b10000,0b10000,0b10000,0b10000,0b10000,0b10000,0b11111],
        "M": [0b10001,0b11011,0b10101,0b10001,0b10001,0b10001,0b10001],
        "N": [0b10001,0b11001,0b10101,0b10011,0b10001,0b10001,0b10001],
        "O": [0b01110,0b10001,0b10001,0b10001,0b10001,0b10001,0b01110],
        "P": [0b11110,0b10001,0b10001,0b11110,0b10000,0b10000,0b10000],
        "Q": [0b01110,0b10001,0b10001,0b10001,0b10101,0b10010,0b01101],
        "R": [0b11110,0b10001,0b10001,0b11110,0b10100,0b10010,0b10001],
        "S": [0b01111,0b10000,0b10000,0b01110,0b00001,0b00001,0b11110],
        "T": [0b11111,0b00100,0b00100,0b00100,0b00100,0b00100,0b00100],
        "U": [0b10001,0b10001,0b10001,0b10001,0b10001,0b10001,0b01110],
        "V": [0b10001,0b10001,0b10001,0b10001,0b10001,0b01010,0b00100],
        "W": [0b10001,0b10001,0b10001,0b10101,0b10101,0b11011,0b10001],
        "X": [0b10001,0b01010,0b00100,0b00100,0b00100,0b01010,0b10001],
        "Y": [0b10001,0b10001,0b01010,0b00100,0b00100,0b00100,0b00100],
        "Z": [0b11111,0b00001,0b00010,0b00100,0b01000,0b10000,0b11111],
        "0": [0b01110,0b10001,0b10011,0b10101,0b11001,0b10001,0b01110],
        "1": [0b00100,0b01100,0b00100,0b00100,0b00100,0b00100,0b01110],
        "2": [0b01110,0b10001,0b00001,0b00110,0b01000,0b10000,0b11111],
        "3": [0b11111,0b00010,0b00100,0b00010,0b00001,0b10001,0b01110],
        "4": [0b00010,0b00110,0b01010,0b10010,0b11111,0b00010,0b00010],
        "5": [0b11111,0b10000,0b11110,0b00001,0b00001,0b10001,0b01110],
        "6": [0b00110,0b01000,0b10000,0b11110,0b10001,0b10001,0b01110],
        "7": [0b11111,0b00001,0b00010,0b00100,0b01000,0b01000,0b01000],
        "8": [0b01110,0b10001,0b10001,0b01110,0b10001,0b10001,0b01110],
        "9": [0b01110,0b10001,0b10001,0b01111,0b00001,0b00010,0b01100],
        ".": [0,0,0,0,0,0b00100,0b00100],
        ",": [0,0,0,0,0,0b00100,0b01000],
        ":": [0,0b00100,0,0,0,0b00100,0],
        "-": [0,0,0,0b11111,0,0,0],
        "/": [0b00001,0b00010,0b00100,0b01000,0b10000,0,0],
        "$": [0b00100,0b01111,0b10100,0b01110,0b00101,0b11110,0b00100],
        "%": [0b11000,0b11001,0b00010,0b00100,0b01000,0b10011,0b00011],
        "#": [0b01010,0b01010,0b11111,0b01010,0b11111,0b01010,0b01010],
        "*": [0,0b10101,0b01110,0b11111,0b01110,0b10101,0],
        "=": [0,0,0b11111,0,0b11111,0,0],
    }
    FALLBACK = [0b11111,0b10001,0b10001,0b10001,0b10001,0b10001,0b11111]
    SCALE = 2   # pixel scale factor — each bitmap pixel → 2×2 screen pixels

    def render_char(char: str, pixels: list[list[list[int]]], x: int, y: int):
        glyph = GLYPHS.get(char.upper(), FALLBACK)
        for row_i, row_bits in enumerate(glyph):
            for col_i in range(5):
                on = bool(row_bits & (1 << (4 - col_i)))
                color = [0, 0, 0] if on else [255, 255, 255]
                for dy in range(SCALE):
                    for dx in range(SCALE):
                        py, px = y + row_i * SCALE + dy, x + col_i * SCALE + dx
                        if 0 <= py < height and 0 <= px < width:
                            pixels[py][px] = color

    # White canvas
    pixels = [[[255, 255, 255] for _ in range(width)] for _ in range(height)]
    CHAR_W = (5 + 1) * SCALE   # 5 cols + 1 gap, scaled
    CHAR_H = (7 + 2) * SCALE   # 7 rows + 2 gap, scaled
    MARGIN = 10

    for line_i, line in enumerate(lines):
        y = MARGIN + line_i * CHAR_H
        for col_i, ch in enumerate(line):
            x = MARGIN + col_i * CHAR_W
            render_char(ch, pixels, x, y)

    # ── Encode as PNG ──────────────────────────────────────────────────────
    def chunk(name: bytes, data: bytes) -> bytes:
        c = name + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    raw_rows = b""
    for row in pixels:
        raw_rows += b"\x00"  # filter type None
        for px in row:
            raw_rows += bytes(px)
    compressed = zlib.compress(raw_rows, 9)

    png  = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", compressed)
    png += chunk(b"IEND", b"")
    return png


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

WIDTH  = 320
HEIGHT = 20 * len(RECEIPT_LINES) + 20   # approx height

png_bytes = _make_png_bytes(WIDTH, HEIGHT, RECEIPT_LINES)
png_path  = OUT_DIR / "test_receipt.png"
png_path.write_bytes(png_bytes)
print(f"PNG written: {png_path}  ({len(png_bytes):,} bytes)")

# ── Also make a single-page PDF version ──────────────────────────────────────
pdf_doc = fitz.open()
page = pdf_doc.new_page(width=240, height=300)
y = 20
for line in RECEIPT_LINES:
    page.insert_text((20, y), line, fontsize=9, color=(0, 0, 0))
    y += 14
pdf_bytes = pdf_doc.tobytes()
pdf_path  = OUT_DIR / "test_receipt.pdf"
pdf_path.write_bytes(pdf_bytes)
print(f"PDF written: {pdf_path}  ({len(pdf_bytes):,} bytes)")
