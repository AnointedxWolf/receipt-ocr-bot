"""
SQLite schema and query helpers for the receipt ledger.

Schema decision — why a single JSON column for line_items:
  A fully normalised design would use a separate `line_items` table with a
  foreign key back to `receipts`. That's the right choice for a production app
  where you need to query individual items (e.g. "how much did I spend on eggs
  across all receipts?"). For this portfolio demo, storing line_items as a JSON
  column in the same row keeps the code simple and the SQLite file self-contained.
  We can always migrate later.

receipts table:
  id              auto-incrementing primary key
  filename        original upload filename (display only)
  merchant        extracted merchant name
  date            date string from receipt (may be ISO-8601 or raw)
  total           final charged amount
  subtotal        pre-tax amount (nullable)
  tax             tax amount (nullable)
  tip             tip (nullable)
  payment_method  card / cash description (nullable)
  currency        ISO-4217 code, default USD
  category        auto-assigned category string
  line_items      JSON array of {description, quantity, unit_price, total_price}
  confidence      "high" | "medium" | "low"
  notes           extraction notes (nullable)
  created_at      ISO-8601 UTC timestamp of upload
"""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "receipts.db"


def _connect() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row   # rows behave like dicts
    return con


def init_db() -> None:
    """Create the receipts table if it doesn't exist, and apply any pending migrations.

    Migration strategy: ALTER TABLE ADD COLUMN is idempotent when wrapped in a
    try/except — SQLite raises OperationalError if the column already exists,
    so we can safely run this on every startup without a version-tracking table.
    Old rows get NULL for the new column; no backfill needed.
    """
    con = _connect()
    con.execute("""
        CREATE TABLE IF NOT EXISTS receipts (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            filename       TEXT    NOT NULL,
            merchant       TEXT    NOT NULL,
            date           TEXT    NOT NULL,
            total          REAL    NOT NULL,
            subtotal       REAL,
            tax            REAL,
            tip            REAL,
            payment_method TEXT,
            currency       TEXT    NOT NULL DEFAULT 'USD',
            category       TEXT    NOT NULL,
            line_items     TEXT    NOT NULL DEFAULT '[]',
            confidence     TEXT    NOT NULL DEFAULT 'high',
            notes          TEXT,
            created_at     TEXT    NOT NULL
        )
    """)
    # Migration: add fees column (JSON array) — no-op if already present.
    try:
        con.execute("ALTER TABLE receipts ADD COLUMN fees TEXT")
    except Exception:
        pass  # column already exists
    con.commit()
    con.close()


def insert_receipt(filename: str, extracted: dict) -> int:
    """Insert one extracted receipt and return its new row id."""
    con = _connect()
    cur = con.execute(
        """
        INSERT INTO receipts
            (filename, merchant, date, total, subtotal, tax, tip,
             payment_method, currency, category, line_items, fees, confidence, notes, created_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            filename,
            extracted.get("merchant", "Unknown"),
            extracted.get("date", ""),
            extracted.get("total", 0.0),
            extracted.get("subtotal"),
            extracted.get("tax"),
            extracted.get("tip"),
            extracted.get("payment_method"),
            extracted.get("currency", "USD"),
            extracted.get("category", "Other"),
            json.dumps(extracted.get("line_items", [])),
            json.dumps(extracted.get("fees", [])),
            extracted.get("confidence", "high"),
            extracted.get("notes"),
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    con.commit()
    row_id = cur.lastrowid
    con.close()
    return row_id


def list_receipts(limit: int = 50, offset: int = 0) -> list[dict]:
    """Return receipts newest-first, with line_items parsed back to a list."""
    con = _connect()
    rows = con.execute(
        "SELECT * FROM receipts ORDER BY id DESC LIMIT ? OFFSET ?",
        (limit, offset),
    ).fetchall()
    con.close()
    result = []
    for row in rows:
        r = dict(row)
        r["line_items"] = json.loads(r["line_items"])
        r["fees"] = json.loads(r["fees"]) if r.get("fees") else []
        result.append(r)
    return result


def get_stats() -> dict:
    """Aggregate totals and per-category breakdown across all receipts."""
    con = _connect()
    rows = con.execute(
        "SELECT category, SUM(total) AS cat_total, COUNT(*) AS count FROM receipts GROUP BY category"
    ).fetchall()
    total_row = con.execute("SELECT SUM(total), COUNT(*) FROM receipts").fetchone()
    con.close()

    by_category = [
        {"category": r["category"], "total": round(r["cat_total"], 2), "count": r["count"]}
        for r in rows
    ]
    by_category.sort(key=lambda x: x["total"], reverse=True)

    return {
        "grand_total":   round(total_row[0] or 0.0, 2),
        "receipt_count": total_row[1] or 0,
        "by_category":   by_category,
    }


def get_all_for_export() -> list[dict]:
    """Return all receipts as flat dicts suitable for CSV export.

    Line items are serialized to a pipe-separated string so the CSV stays flat.
    """
    con = _connect()
    rows = con.execute("SELECT * FROM receipts ORDER BY id ASC").fetchall()
    con.close()
    flat = []
    for row in rows:
        r = dict(row)
        items = json.loads(r["line_items"])
        r["line_items"] = " | ".join(
            i.get("description", "") + (f' ${i["total_price"]:.2f}' if i.get("total_price") else "")
            for i in items
        )
        fees = json.loads(r["fees"]) if r.get("fees") else []
        r["fees"] = " | ".join(
            f'{f["label"]} ${f["amount"]:.2f}' for f in fees
        )
        flat.append(r)
    return flat
