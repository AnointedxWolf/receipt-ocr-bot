"""
Vision Claude extraction layer.

This is the core new concept in project #8: a multimodal API call where the
user's `content` is a list of typed blocks — an image block followed by a text
block — rather than a plain string.

How `tool_choice` + multimodal input works together:
  1. We send an image (base64-encoded) + a text instruction.
  2. `tool_choice={"type":"tool","name":"extract_receipt"}` forces Claude to call
     exactly that tool and return its `input` as a validated JSON object.
  3. Because it's forced, the result is guaranteed to match the schema —
     no free-form text to parse, even though the input is an image.
  4. This is the same tool-use pattern as #4/#5/#6, now applied to vision input.

The `extract_receipt` schema returns:
  merchant       str        store / restaurant / vendor name
  date           str        ISO-8601 date if parseable, else raw string from receipt
  total          float      final charged amount
  subtotal       float|None pre-tax amount (null if not printed)
  tax            float|None tax amount (null if not printed)
  tip            float|None tip amount (null if not on receipt)
  payment_method str|None   e.g. "Visa ending 4242", "Cash", "Apple Pay"
  currency       str        three-letter ISO-4217 code, default "USD"
  category       str        auto-assigned: Groceries / Dining / Gas / Shopping /
                            Travel / Health / Entertainment / Utilities / Other
  line_items     list       [{description, quantity, unit_price, total_price}]
  confidence     str        "high" | "medium" | "low" — Claude's self-assessment
  notes          str|None   anything unusual (illegible section, partial receipt…)
"""

import os
from pathlib import Path

import truststore
truststore.inject_into_ssl()

from anthropic import Anthropic
from dotenv import load_dotenv

from backend.images import image_to_base64

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env", override=True)

API_KEY = os.getenv("ANTHROPIC_API_KEY")
if not API_KEY:
    raise RuntimeError("ANTHROPIC_API_KEY is not set.")

# claude-sonnet-4-6 for vision — meaningfully better than Haiku at reading
# real-world receipts with varied fonts, lighting, and layout.
MODEL  = "claude-sonnet-4-6"
client = Anthropic(api_key=API_KEY, max_retries=3)

# ── Tool schema ───────────────────────────────────────────────────────────────

EXTRACT_TOOL = {
    "name": "extract_receipt",
    "description": (
        "Extract all structured data from a receipt or invoice image. "
        "Read every visible field carefully. If a value is not present or "
        "illegible, use null rather than guessing."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "merchant": {
                "type": "string",
                "description": "Store, restaurant, or vendor name.",
            },
            "date": {
                "type": "string",
                "description": "Date of purchase. ISO-8601 preferred (YYYY-MM-DD); use raw string if format unclear.",
            },
            "total": {
                "type": "number",
                "description": "Final total charged (after tax and tip).",
            },
            "subtotal": {
                "type": ["number", "null"],
                "description": "Pre-tax subtotal, or null if not shown.",
            },
            "tax": {
                "type": ["number", "null"],
                "description": "Tax amount, or null if not shown.",
            },
            "tip": {
                "type": ["number", "null"],
                "description": "Tip / gratuity amount, or null if not on receipt.",
            },
            "payment_method": {
                "type": ["string", "null"],
                "description": "e.g. 'Visa ending 4242', 'Cash', 'Apple Pay'. Null if not shown.",
            },
            "currency": {
                "type": "string",
                "description": "ISO-4217 three-letter currency code, e.g. 'USD', 'EUR'. Default 'USD' if not shown.",
            },
            "category": {
                "type": "string",
                "enum": [
                    "Groceries", "Dining", "Gas", "Shopping",
                    "Travel", "Health", "Entertainment", "Utilities", "Other",
                ],
                "description": "Auto-assign the most fitting category based on the merchant and items.",
            },
            "line_items": {
                "type": "array",
                "description": "Individual line items from the receipt.",
                "items": {
                    "type": "object",
                    "properties": {
                        "description": {"type": "string"},
                        "quantity":    {"type": ["number", "null"]},
                        "unit_price":  {"type": ["number", "null"]},
                        "total_price": {"type": ["number", "null"]},
                    },
                    "required": ["description"],
                },
            },
            "fees": {
                "type": "array",
                "description": (
                    "Any charge between subtotal and total that is NOT tax or tip. "
                    "Examples: delivery fee, service charge, bag fee, surcharge, discount (use negative amount). "
                    "Use an empty array if none are present. Do NOT put tax or tip here."
                ),
                "items": {
                    "type": "object",
                    "properties": {
                        "label":  {"type": "string", "description": "Exact label as printed, e.g. 'Delivery fee', 'Bag fee', 'Loyalty discount'."},
                        "amount": {"type": "number", "description": "Amount. Negative for discounts/credits."},
                    },
                    "required": ["label", "amount"],
                },
            },
            "confidence": {
                "type": "string",
                "enum": ["high", "medium", "low"],
                "description": (
                    "Your confidence that the extraction is accurate. "
                    "'low' if the image is blurry, partially cropped, or key fields are illegible."
                ),
            },
            "notes": {
                "type": ["string", "null"],
                "description": "Any unusual observations: partial receipt, illegible section, ambiguous total, etc.",
            },
        },
        "required": [
            "merchant", "date", "total", "subtotal", "tax", "tip",
            "payment_method", "currency", "category", "line_items",
            "fees", "confidence",
        ],
    },
}


# ── Extraction function ───────────────────────────────────────────────────────

def extract_receipt(image_bytes: bytes, media_type: str) -> dict:
    """Send an image to Claude and return structured receipt data.

    The multimodal content block structure:
        messages = [{
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type":       "base64",
                        "media_type": "image/jpeg",   ← MIME type of the image
                        "data":       "<base64 str>",  ← the encoded bytes
                    },
                },
                {
                    "type": "text",
                    "text": "Extract all fields...",
                },
            ],
        }]

    This is the key difference from all previous projects: `content` is a list
    of typed blocks, not a plain string. Claude reads the image block first,
    then the text instruction, then calls the forced tool.

    Returns:
        dict — the validated `extract_receipt` tool input from Claude.
    Raises:
        ValueError — if Claude somehow doesn't return a tool_use block
                     (shouldn't happen with tool_choice forced, but defensive).
        RuntimeError — for Anthropic API errors (propagated up to FastAPI).
    """
    b64_data = image_to_base64(image_bytes, media_type)

    response = client.messages.create(
        model=MODEL,
        max_tokens=1024,
        tools=[EXTRACT_TOOL],
        tool_choice={"type": "tool", "name": "extract_receipt"},
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type":       "base64",
                            "media_type": media_type,
                            "data":       b64_data,
                        },
                    },
                    {
                        "type": "text",
                        "text": (
                            "Please extract all structured data from this receipt or invoice image. "
                            "Read every field carefully. Use null for any field that is not visible or legible. "
                            "For the fees array: include any charge between subtotal and total that is not tax or tip "
                            "(delivery fee, service charge, bag fee, surcharge, discount as a negative amount, etc.). "
                            "Do NOT put tax or tip in fees — those have their own fields. Use an empty array if none present."
                        ),
                    },
                ],
            }
        ],
    )

    tool_block = next(
        (b for b in response.content if b.type == "tool_use"),
        None,
    )
    if tool_block is None:
        raise ValueError(
            "Claude did not return a tool_use block. "
            f"Stop reason: {response.stop_reason}. "
            "This is unexpected with tool_choice forced."
        )

    return tool_block.input
