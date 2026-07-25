"""PDF -> page images (PyMuPDF) -> Gemini structured extraction.

Requires a real GEMINI_API_KEY (see .env.example) - there is no offline
fallback for this module. Matching (app/matching.py) does NOT depend on
this module; it can be exercised and evaluated without any API key using
the ground-truth raw_text fixtures in fixtures/ground_truth/.
"""
import os
from pathlib import Path

import fitz

from app.config import GEMINI_API_KEY

EXTRACTION_MODEL = os.environ.get("GEMINI_EXTRACTION_MODEL", "gemini-flash-latest")

SYSTEM_PROMPT = """You are a precise document-extraction engine for B2B purchase orders. Extract ONLY what is printed on the document image(s) provided. Rules:

- Never infer, guess, or fill in a header field that is not printed on the document; return null for it instead. Do not use outside knowledge to complete a field.
- Every header field must carry a confidence label: "high", "medium", or "low", reflecting how legible/unambiguous the printed value is.
- A line's requested_sku_text must be copied verbatim, character for character, from a SKU or part number actually printed next to that line item. If no SKU/part number is printed for a line, requested_sku_text must be null - never invent, normalize, or guess one from the description.
- raw_text for each line must be the full printed text of that line item (SKU if present, description, and any other printed detail for that row), copied as printed.
- If the document spans multiple page images, treat all line items as a single continuous, ordered list across every page. A line item that visually continues onto the next page must appear exactly once in the combined list - never duplicated, never dropped.
- Some pages may be rotated a few degrees or be a scanned/rasterized image rather than crisp text - read them carefully regardless.
- requested_delivery_date must be normalized to ISO 8601 (YYYY-MM-DD) only if a date is printed and unambiguous; otherwise null.
- source_page is the 1-indexed page number (matching the "Page N of M" label given with each image) the line item appears on.

Return the complete result for the whole document as JSON matching the provided schema."""

_CONF_ENUM = {"type": "string", "enum": ["high", "medium", "low"]}

EXTRACTION_SCHEMA = {
    "type": "object",
    "properties": {
        "header": {
            "type": "object",
            "properties": {
                "po_number": {"type": "string", "nullable": True},
                "po_number_confidence": {**_CONF_ENUM, "nullable": True},
                "buyer_name_printed": {"type": "string", "nullable": True},
                "buyer_name_confidence": {**_CONF_ENUM, "nullable": True},
                "ship_to_printed": {"type": "string", "nullable": True},
                "ship_to_confidence": {**_CONF_ENUM, "nullable": True},
                "requested_delivery_date": {"type": "string", "nullable": True},
                "requested_delivery_date_confidence": {**_CONF_ENUM, "nullable": True},
                "payment_terms": {"type": "string", "nullable": True},
                "payment_terms_confidence": {**_CONF_ENUM, "nullable": True},
                "stated_total": {"type": "number", "nullable": True},
                "stated_total_confidence": {**_CONF_ENUM, "nullable": True},
                "currency": {"type": "string", "nullable": True},
                "currency_confidence": {**_CONF_ENUM, "nullable": True},
            },
            "required": [
                "po_number", "buyer_name_printed", "ship_to_printed", "requested_delivery_date",
                "payment_terms", "stated_total", "currency",
            ],
        },
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "raw_text": {"type": "string"},
                    "requested_sku_text": {"type": "string", "nullable": True},
                    "requested_qty": {"type": "number", "nullable": True},
                    "confidence": _CONF_ENUM,
                    "source_page": {"type": "integer"},
                },
                "required": ["raw_text", "requested_qty", "confidence", "source_page"],
            },
        },
    },
    "required": ["header", "lines"],
}


def rasterize_pdf(pdf_bytes: bytes, dpi: int = 200) -> list:
    """Returns a list of PNG bytes, one per page, in page order."""
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    zoom = dpi / 72
    matrix = fitz.Matrix(zoom, zoom)
    images = [page.get_pixmap(matrix=matrix).tobytes("png") for page in doc]
    doc.close()
    return images


def enforce_sku_guard(extraction: dict) -> dict:
    """Drops any requested_sku_text that doesn't literally appear in that
    line's raw_text - enforces 'extraction never returns a SKU value that
    does not appear as printed text on the document'."""
    for line in extraction.get("lines", []):
        sku = line.get("requested_sku_text")
        raw_text = line.get("raw_text") or ""
        if sku and sku.strip().lower() not in raw_text.lower():
            line["requested_sku_text"] = None
            line["sku_guard_dropped"] = True
    return extraction


_client = None


def _get_client():
    global _client
    if _client is None:
        if not GEMINI_API_KEY:
            raise RuntimeError(
                "GEMINI_API_KEY is not set. Extraction requires a real Gemini API key "
                "(add it to .env - see .env.example)."
            )
        from google import genai
        _client = genai.Client(api_key=GEMINI_API_KEY)
    return _client


def extract_po(pdf_bytes: bytes) -> dict:
    from google.genai import types

    client = _get_client()
    page_images = rasterize_pdf(pdf_bytes)
    if not page_images:
        return {"header": {}, "lines": []}

    contents = []
    for i, img_bytes in enumerate(page_images):
        contents.append(f"Page {i + 1} of {len(page_images)}:")
        contents.append(types.Part.from_bytes(data=img_bytes, mime_type="image/png"))
    contents.append("Extract this purchase order as JSON matching the schema.")

    response = client.models.generate_content(
        model=EXTRACTION_MODEL,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_schema=EXTRACTION_SCHEMA,
            max_output_tokens=32768,
        ),
    )

    import json
    extraction = json.loads(response.text)
    return enforce_sku_guard(extraction)


def extract_po_from_path(path: Path) -> dict:
    return extract_po(Path(path).read_bytes())
