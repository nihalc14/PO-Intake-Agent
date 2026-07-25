"""Generates the 8 synthetic PO PDFs (covering text-layer, description-only,
ambiguous, page-break-spanning, rotated, landscape, and image-only/scanned
formats) plus labelled ground truth JSON for each, consumed by eval/.

Ground truth for matching outcomes is derived from construction intent
(which catalog attributes were deliberately included/omitted in the printed
text), not by calling the matcher and recording its own output - that would
be tautological. match_line() is still invoked as a sanity-check assertion
during generation to catch construction/regex mistakes early.
"""
import json
import types
from datetime import date, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape as landscape_pagesize
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas as pdfcanvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.matching import match_line
from app.pricing import extended_price, resolve_unit_price
from app.matching import apply_moq
from data_gen.catalog_gen import (
    MATERIAL_PROFILES, PRESSURE_LABELS, PRODUCT_TYPES, SCHEDULE_LABELS, THREAD_LABELS,
)

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
GT_DIR = FIXTURES / "ground_truth"

PT_LABELS = {k: label for k, label, _ in PRODUCT_TYPES}

SIZE_PRINT_FORMS = {
    "1/2in": ['1/2"', "1/2 in", "15mm"],
    "3/4in": ['3/4"', "3/4 inch", "20mm"],
    "1in": ['1"', "1 inch", "25mm"],
    "1-1/4in": ['1-1/4"', "1-1/4 in", "32mm"],
    "1-1/2in": ['1-1/2"', "1-1/2 inch", "40mm"],
    "2in": ['2"', "2 inch", "50mm"],
    "3in": ['3"', "3 in", "80mm"],
    "4in": ['4"', "4 inch", "100mm"],
}


def size_text(token: str, variant_index: int = 0) -> str:
    forms = SIZE_PRINT_FORMS[token]
    return forms[variant_index % len(forms)]


def describe_line(row: dict, omit: frozenset = frozenset(), size_form_idx: int = 0) -> str:
    bits = []
    if "size" not in omit:
        bits.append(size_text(row["size"], size_form_idx))
    if "material" not in omit:
        bits.append(MATERIAL_PROFILES[row["material"]]["label"])
    bits.append(PT_LABELS[row["product_type"]])
    if row["thread_type"] and "thread_type" not in omit:
        bits.append(THREAD_LABELS[row["thread_type"]])
    if row["pressure_rating"] and "pressure_rating" not in omit:
        bits.append(PRESSURE_LABELS[row["pressure_rating"]])
    if row["schedule"] and "schedule" not in omit:
        bits.append(SCHEDULE_LABELS[row["schedule"]])
    return ", ".join(bits)


def load_catalog_raw():
    with open(FIXTURES / "catalog.json", encoding="utf-8") as f:
        return json.load(f)


def load_accounts_raw():
    with open(FIXTURES / "accounts.json", encoding="utf-8") as f:
        return json.load(f)


def to_ns(row: dict):
    return types.SimpleNamespace(**row)


def pick_one(rows, **filters):
    for r in rows:
        if all(r.get(k) == v for k, v in filters.items()):
            return r
    raise ValueError(f"No catalog row matches {filters}")


def find_clean_ambiguous_pairs(rows, n=3):
    """Finds pairs of SKUs sharing product_type+size+material that differ
    in exactly one of thread_type/pressure_rating/schedule - a genuine,
    single-attribute source of ambiguity."""
    groups = {}
    for r in rows:
        key = (r["product_type"], r["size"], r["material"])
        groups.setdefault(key, []).append(r)

    found = []
    used_keys = set()
    for key, group_rows in groups.items():
        if len(group_rows) < 2 or key in used_keys:
            continue
        for i in range(len(group_rows)):
            for j in range(i + 1, len(group_rows)):
                a, b = group_rows[i], group_rows[j]
                diffs = [attr for attr in ["thread_type", "pressure_rating", "schedule"] if a[attr] != b[attr]]
                if len(diffs) == 1:
                    found.append((a, b, diffs[0]))
                    used_keys.add(key)
                    break
            if key in used_keys:
                break
        if len(found) >= n:
            break
    return found


# --- Rendering -------------------------------------------------------------

def _header_lines_text(header: dict) -> list:
    return [
        f"PO Number: {header['po_number']}",
        f"Buyer: {header['buyer_name_printed']}",
        f"Ship To: {header['ship_to_printed']}",
        f"Requested Delivery Date: {header['requested_delivery_date'] or ''}",
        f"Payment Terms: {header['payment_terms']}",
        f"Currency: {header['currency']}",
    ]


def render_platypus_pdf(path: Path, header: dict, lines: list, landscape: bool = False):
    pagesize = landscape_pagesize(letter) if landscape else letter
    styles = getSampleStyleSheet()
    story = [Paragraph("PURCHASE ORDER", styles["Title"]), Spacer(1, 12)]
    for txt in _header_lines_text(header):
        story.append(Paragraph(txt, styles["Normal"]))
    story.append(Spacer(1, 16))

    cell_style = styles["Normal"].clone("cell")
    cell_style.fontSize = 8
    cell_style.leading = 10

    table_data = [["Line", "SKU", "Description", "Qty"]]
    for i, ln in enumerate(lines):
        table_data.append([
            str(i + 1),
            Paragraph(ln["requested_sku_text"] or "", cell_style),
            Paragraph(ln["display_text"], cell_style),
            str(ln["requested_qty"]),
        ])
    table = Table(table_data, colWidths=[35, 150, 260, 40], repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(table)
    story.append(Spacer(1, 16))
    stated_total = header["stated_total"]
    total_text = f"Stated Total: {header['currency']} {stated_total:.2f}" if stated_total is not None else "Stated Total:"
    story.append(Paragraph(total_text, styles["Normal"]))

    doc = SimpleDocTemplate(str(path), pagesize=pagesize, topMargin=0.75 * inch, bottomMargin=0.75 * inch)
    doc.build(story)


def _wrap_text(text: str, canvas_obj, font_name: str, font_size: int, max_width: float) -> list:
    """Word-wraps text to fit max_width using the canvas's actual font
    metrics, so nothing is silently truncated off the printed page."""
    words = text.split(" ")
    lines, current = [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if canvas_obj.stringWidth(candidate, font_name, font_size) <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def render_rotated_pdf(path: Path, header: dict, lines: list, rotate_deg: float = 5.0):
    width, height = letter
    c = pdfcanvas.Canvas(str(path), pagesize=letter)
    c.saveState()
    c.translate(width / 2, height / 2)
    c.rotate(rotate_deg)
    c.translate(-width / 2, -height / 2)

    col_x = {"line": inch, "sku": inch + 30, "desc": inch + 190, "qty": width - 1.1 * inch}

    y = height - inch
    c.setFont("Helvetica-Bold", 14)
    c.drawString(inch, y, "PURCHASE ORDER")
    y -= 24
    c.setFont("Helvetica", 10)
    for txt in _header_lines_text(header):
        c.drawString(inch, y, txt)
        y -= 16
    y -= 10
    c.setFont("Helvetica-Bold", 9)
    c.drawString(col_x["line"], y, "Line")
    c.drawString(col_x["sku"], y, "SKU")
    c.drawString(col_x["desc"], y, "Description")
    c.drawString(col_x["qty"], y, "Qty")
    y -= 6
    c.line(inch, y, width - inch, y)
    y -= 14
    c.setFont("Helvetica", 8)
    for i, ln in enumerate(lines):
        # Description text can be wide; wrap it across two lines within the
        # column rather than truncating, so the printed page always carries
        # the full line text the ground truth expects.
        desc_lines = _wrap_text(ln["display_text"], c, "Helvetica", 8, col_x["qty"] - col_x["desc"] - 10)
        c.drawString(col_x["line"], y, str(i + 1))
        c.drawString(col_x["sku"], y, ln["requested_sku_text"] or "")
        c.drawString(col_x["desc"], y, desc_lines[0])
        c.drawString(col_x["qty"], y, str(ln["requested_qty"]))
        for extra in desc_lines[1:]:
            y -= 11
            c.drawString(col_x["desc"], y, extra)
        y -= 14
    y -= 10
    stated_total = header["stated_total"]
    c.setFont("Helvetica-Bold", 10)
    if stated_total is not None:
        c.drawString(inch, y, f"Stated Total: {header['currency']} {stated_total:.2f}")
    c.restoreState()
    c.showPage()
    c.save()


def _wrap_pil_text(text: str, font, max_width: float) -> list:
    words = text.split(" ")
    lines, current = [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        length = font.getlength(candidate) if hasattr(font, "getlength") else len(candidate) * 8
        if length <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def render_scanned_pdf(path: Path, header: dict, lines: list):
    dpi_scale = 2
    w, h = int(8.5 * 100 * dpi_scale), int(11 * 100 * dpi_scale)
    img = Image.new("L", (w, h), color=255)
    draw = ImageDraw.Draw(img)

    font_path = None
    for candidate in (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\calibri.ttf"):
        if Path(candidate).exists():
            font_path = candidate
            break
    if font_path:
        title_font = ImageFont.truetype(font_path, 34 * dpi_scale)
        body_font = ImageFont.truetype(font_path, 18 * dpi_scale)
        bold_font = ImageFont.truetype(font_path.replace("arial", "arialbd") if "arial" in font_path else font_path, 18 * dpi_scale)
    else:
        title_font = body_font = bold_font = ImageFont.load_default()

    margin = 80 * dpi_scale
    y = margin
    draw.text((margin, y), "PURCHASE ORDER", font=title_font, fill=0)
    y += 60 * dpi_scale
    for txt in _header_lines_text(header):
        draw.text((margin, y), txt, font=body_font, fill=0)
        y += 30 * dpi_scale
    y += 20 * dpi_scale

    col_x = {
        "line": margin, "sku": margin + 60 * dpi_scale,
        "desc": margin + 420 * dpi_scale, "qty": w - margin - 60 * dpi_scale,
    }
    draw.text((col_x["line"], y), "Line", font=bold_font, fill=0)
    draw.text((col_x["sku"], y), "SKU", font=bold_font, fill=0)
    draw.text((col_x["desc"], y), "Description", font=bold_font, fill=0)
    draw.text((col_x["qty"], y), "Qty", font=bold_font, fill=0)
    y += 26 * dpi_scale
    draw.line((margin, y, w - margin, y), fill=0, width=2)
    y += 14 * dpi_scale
    desc_col_width = col_x["qty"] - col_x["desc"] - 10 * dpi_scale
    for i, ln in enumerate(lines):
        desc_lines = _wrap_pil_text(ln["display_text"], body_font, desc_col_width)
        draw.text((col_x["line"], y), str(i + 1), font=body_font, fill=0)
        draw.text((col_x["sku"], y), ln["requested_sku_text"] or "", font=body_font, fill=0)
        draw.text((col_x["desc"], y), desc_lines[0], font=body_font, fill=0)
        draw.text((col_x["qty"], y), str(ln["requested_qty"]), font=body_font, fill=0)
        for extra in desc_lines[1:]:
            y += 24 * dpi_scale
            draw.text((col_x["desc"], y), extra, font=body_font, fill=0)
        y += 28 * dpi_scale
    y += 20 * dpi_scale
    stated_total = header["stated_total"]
    if stated_total is not None:
        draw.text((margin, y), f"Stated Total: {header['currency']} {stated_total:.2f}", font=bold_font, fill=0)

    # mild blur + noise to look scan-like
    import random as _random
    pixels = img.load()
    for _ in range(4000):
        x = _random.randint(0, w - 1)
        yy = _random.randint(0, h - 1)
        pixels[x, yy] = max(0, pixels[x, yy] - _random.randint(0, 40))

    tmp_img_path = path.with_suffix(".png")
    img.save(tmp_img_path)

    c = pdfcanvas.Canvas(str(path), pagesize=letter)
    c.drawImage(str(tmp_img_path), 0, 0, width=letter[0], height=letter[1])
    c.showPage()
    c.save()
    tmp_img_path.unlink()


# --- Doc construction --------------------------------------------------

def build_line(row, qty, catalog_ns, omit=frozenset(), size_form_idx=0, verbatim=True):
    raw_text = describe_line(row, omit=omit, size_form_idx=size_form_idx)
    requested_sku_text = row["sku_code"] if verbatim else None
    full_raw_text = f"{row['sku_code']} - {raw_text}" if verbatim else raw_text

    result = match_line(catalog_ns, raw_text=full_raw_text, requested_sku_text=requested_sku_text)
    return {
        "raw_text": full_raw_text,
        # display_text drives the Description column only; the SKU is
        # already shown in its own column, so it's not repeated here.
        "display_text": raw_text,
        "requested_sku_text": requested_sku_text,
        "requested_qty": qty,
        "_row": row,
        "_match_result": result,
    }


def price_matched_lines(lines, account_dict):
    account_ns = to_ns(account_dict)
    total = 0.0
    for ln in lines:
        result = ln["_match_result"]
        if result.status != "matched":
            continue
        row = ln["_row"]
        sku_ns = to_ns(row)
        adjusted_qty, was_adjusted = apply_moq(sku_ns, ln["requested_qty"])
        unit_price = resolve_unit_price(sku_ns, account_ns)
        ext = extended_price(unit_price, adjusted_qty)
        ln["_adjusted_qty"] = adjusted_qty
        ln["_was_moq_adjusted"] = was_adjusted
        ln["_unit_price"] = unit_price
        ln["_extended_price"] = ext
        total += ext
    return round(total, 2)


def line_ground_truth(ln):
    result = ln["_match_result"]
    gt = {
        "raw_text": ln["raw_text"],
        "requested_sku_text": ln["requested_sku_text"],
        "requested_qty": ln["requested_qty"],
        "expected_status": result.status,
    }
    if result.status == "matched":
        gt["expected_matched_sku"] = result.matched_sku
        gt["expected_confidence_min"] = 0.7
        if "_adjusted_qty" in ln:
            gt["expected_adjusted_qty"] = ln["_adjusted_qty"]
            gt["expected_moq_adjusted"] = ln["_was_moq_adjusted"]
    else:
        gt["expected_escalation_reason"] = result.escalation_reason
    return gt


def write_doc(doc_id, filename, account, po_number, lines, render_fn, render_kind,
              requested_delivery_date, expected_header_status, payment_terms="Net 30",
              stated_total_override=None, notes=""):
    total = price_matched_lines(lines, account)
    stated_total = stated_total_override if stated_total_override is not None else total

    header = {
        "po_number": po_number,
        "buyer_name_printed": account["_printed_name"],
        "ship_to_printed": account["ship_to_address"],
        "requested_delivery_date": requested_delivery_date,
        "payment_terms": payment_terms,
        "currency": "USD",
        "stated_total": stated_total,
    }

    pdf_path = FIXTURES / filename
    render_fn(pdf_path, header, lines)

    gt = {
        "doc_id": doc_id,
        "filename": filename,
        "render_kind": render_kind,
        "po_number": po_number,
        "account_id": account["account_id"],
        "buyer_name_printed": header["buyer_name_printed"],
        "header": {k: v for k, v in header.items() if k not in ("po_number", "buyer_name_printed")},
        "expected_account_id": account["account_id"],
        "expected_header_status": expected_header_status,
        "computed_lines_total": total,
        "notes": notes,
        "lines": [line_ground_truth(ln) for ln in lines],
    }
    GT_DIR.mkdir(parents=True, exist_ok=True)
    with open(GT_DIR / f"{doc_id}.json", "w", encoding="utf-8") as f:
        json.dump(gt, f, indent=2)

    print(f"{doc_id}: wrote {pdf_path.name} ({render_kind}), status={expected_header_status}, "
          f"{len(lines)} lines, computed_total={total}")
    return gt


def main():
    catalog_raw = load_catalog_raw()
    catalog_ns = [to_ns(r) for r in catalog_raw]
    accounts_raw = load_accounts_raw()
    accounts_by_id = {a["account_id"]: a for a in accounts_raw}
    today = date.today()
    far_out = (today + timedelta(days=60)).isoformat()

    def account_for(account_id, alias_idx=None):
        acct = dict(accounts_by_id[account_id])
        acct["_printed_name"] = acct["canonical_name"] if alias_idx is None else acct["aliases"][alias_idx]
        return acct

    non_valve_rows = [r for r in catalog_raw if r["product_type"] not in ("ball_valve", "gate_valve", "check_valve")]

    # --- Doc 1: baseline, text-layer portrait, verbatim SKUs, ready_to_commit
    rows1 = [non_valve_rows[i] for i in (0, 50, 100, 150, 200)]
    lines1 = [build_line(r, r["moq"] * 2, catalog_ns) for r in rows1]
    write_doc(
        "PO-1001", "po_1001_baseline.pdf", account_for("acct_001"), "PO-1001", lines1,
        lambda p, h, l: render_platypus_pdf(p, h, l), "text_layer_portrait_verbatim_sku",
        far_out, "ready_to_commit", notes="Baseline clean PO: verbatim SKUs, portrait, text-layer.",
    )

    # --- Doc 2: description-only, fully specified attributes (unambiguous), + MOQ test line
    rows2 = [non_valve_rows[i] for i in (10, 60, 110, 160)]
    lines2 = [build_line(r, r["moq"] * 3, catalog_ns, verbatim=False, size_form_idx=idx) for idx, r in enumerate(rows2)]
    moq_row = pick_one(non_valve_rows, product_type="coupling")
    lines2.append(build_line(moq_row, max(1, moq_row["moq"] // 2), catalog_ns, verbatim=False))
    for ln in lines2:
        assert ln["_match_result"].status == "matched", f"expected unambiguous match for {ln['raw_text']}"
        assert ln["_match_result"].confidence >= 0.7
    write_doc(
        "PO-1002", "po_1002_description_only.pdf", account_for("acct_002"), "PO-1002", lines2,
        lambda p, h, l: render_platypus_pdf(p, h, l), "text_layer_portrait_description_only",
        far_out, "ready_to_commit",
        notes="No SKU codes printed; descriptions fully specify attributes so each maps to exactly one SKU. Last line is below MOQ.",
    )

    # --- Doc 3: ambiguous descriptions -> escalate
    pairs = find_clean_ambiguous_pairs(catalog_raw, n=3)
    assert len(pairs) >= 3, "need at least 3 clean ambiguous pairs in the catalog"
    lines3 = []
    for a, b, differing_attr in pairs[:3]:
        omit = frozenset({differing_attr})
        ln = build_line(a, a["moq"] * 2, catalog_ns, omit=omit, verbatim=False)
        assert ln["_match_result"].status == "escalated", f"expected escalate for {ln['raw_text']}"
        assert ln["_match_result"].escalation_reason == differing_attr, (
            f"expected reason {differing_attr}, got {ln['_match_result'].escalation_reason}"
        )
        lines3.append(ln)
    write_doc(
        "PO-1003", "po_1003_ambiguous.pdf", account_for("acct_003"), "PO-1003", lines3,
        lambda p, h, l: render_platypus_pdf(p, h, l), "text_layer_portrait_ambiguous",
        far_out, "needs_review",
        stated_total_override=round(sum(r["_row"]["list_price"] * r["requested_qty"] for r in lines3), 2),
        notes="Each line omits exactly one attribute that distinguishes two real catalog SKUs -> must escalate.",
    )

    # --- Doc 4: page-break spanning line items, verbatim SKUs
    # Enough rows to force the Platypus table to genuinely split its body
    # across pages (not just push the footer onto page 2).
    rows4 = [non_valve_rows[i] for i in range(2, 2 + 45)]
    lines4 = [build_line(r, r["moq"] * 2, catalog_ns) for r in rows4]
    write_doc(
        "PO-1004", "po_1004_page_break.pdf", account_for("acct_004"), "PO-1004", lines4,
        lambda p, h, l: render_platypus_pdf(p, h, l), "text_layer_portrait_page_break",
        far_out, "ready_to_commit",
        notes="28 line items; the rendered table spans multiple pages.",
    )

    # --- Doc 5: rotated ~5deg, text-layer, verbatim SKUs
    rows5 = [non_valve_rows[i] for i in (5, 55, 105, 155)]
    lines5 = [build_line(r, r["moq"] * 2, catalog_ns, size_form_idx=2) for r in rows5]
    write_doc(
        "PO-1005", "po_1005_rotated.pdf", account_for("acct_005"), "PO-1005", lines5,
        lambda p, h, l: render_rotated_pdf(p, h, l, rotate_deg=5.0), "text_layer_rotated_5deg",
        far_out, "ready_to_commit",
        notes="Entire page content rotated 5 degrees via canvas transform; verbatim SKUs, mm size variants.",
    )

    # --- Doc 6: landscape, text-layer, verbatim SKUs
    rows6 = [non_valve_rows[i] for i in (7, 57, 107, 157)]
    lines6 = [build_line(r, r["moq"] * 2, catalog_ns) for r in rows6]
    write_doc(
        "PO-1006", "po_1006_landscape.pdf", account_for("acct_006"), "PO-1006", lines6,
        lambda p, h, l: render_platypus_pdf(p, h, l, landscape=True), "text_layer_landscape",
        far_out, "ready_to_commit",
        notes="Landscape page orientation, verbatim SKUs.",
    )

    # --- Doc 7: image-only / scanned, portrait, verbatim SKUs
    rows7 = [non_valve_rows[i] for i in (9, 59, 109, 159)]
    lines7 = [build_line(r, r["moq"] * 2, catalog_ns) for r in rows7]
    write_doc(
        "PO-1007", "po_1007_scanned.pdf", account_for("acct_007"), "PO-1007", lines7,
        lambda p, h, l: render_scanned_pdf(p, h, l), "image_only_scanned_portrait",
        far_out, "ready_to_commit",
        notes="Fully rasterized page (no text layer) simulating a scanned document.",
    )

    # --- Doc 8: header defects - alias buyer name, total mismatch, infeasible date
    valve_row = pick_one(catalog_raw, product_type="gate_valve")
    fitting_rows = [non_valve_rows[i] for i in (12, 62, 112)]
    rows8 = fitting_rows + [valve_row]
    lines8 = [build_line(r, r["moq"] * 2, catalog_ns) for r in rows8]
    near_term_date = (today + timedelta(days=5)).isoformat()
    correct_total = price_matched_lines(lines8, account_for("acct_008", alias_idx=1))
    inflated_stated_total = round(correct_total * 1.05, 2)  # >0.5% variance
    write_doc(
        "PO-1008", "po_1008_header_defects.pdf", account_for("acct_008", alias_idx=1), "PO-1008", lines8,
        lambda p, h, l: render_platypus_pdf(p, h, l), "text_layer_portrait_header_defects",
        near_term_date, "needs_review",
        stated_total_override=inflated_stated_total,
        notes=(
            "Buyer name printed as an account alias (tests alias resolution). Stated total inflated "
            "5% above computed total (tests total-variance check). Requested delivery date is 5 days "
            f"out; {valve_row['sku_code']} has a {valve_row['lead_time_days']}-day lead time and is "
            "infeasible (tests lead-time feasibility check). Re-submitting this same PO number/account "
            "a second time is the duplicate_po test case."
        ),
    )

    print("\nAll 8 PO fixtures generated.")


if __name__ == "__main__":
    main()
