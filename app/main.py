import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.db import SessionLocal, init_db, seed_from_fixtures
from app.extraction import extract_po
from app.header_validation import (
    check_duplicate_po,
    check_lead_time,
    compute_total_variance,
    resolve_account,
    resolve_order_status,
)
from app.matching import apply_moq, match_line
from app.models import SKU, Account, Order, OrderLine
from app.pricing import extended_price, resolve_unit_price
from app.schemas import ResolveLineRequest

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with SessionLocal() as session:
        seed_from_fixtures(session)
    yield


app = FastAPI(title="PO-to-Order Autonomous Intake Agent", lifespan=lifespan)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# --- Serialization -----------------------------------------------------

def serialize_line(line: OrderLine) -> dict:
    return {
        "id": line.id,
        "line_no": line.line_no,
        "page_number": line.page_number,
        "raw_text": line.raw_text,
        "requested_sku_text": line.requested_sku_text,
        "matched_sku": line.matched_sku,
        "confidence": line.match_confidence,
        "reasoning": line.reasoning,
        "status": line.status,
        "escalation_reason": line.escalation_reason,
        "escalation_candidates": json.loads(line.escalation_candidates_json) if line.escalation_candidates_json else None,
        "requested_qty": line.requested_qty,
        "adjusted_qty": line.adjusted_qty,
        "unit_price": line.unit_price,
        "extended_price": line.extended_price,
        "requested_delivery_feasible": line.requested_delivery_feasible,
        "earliest_feasible_date": line.earliest_feasible_date,
        "reviewer_overridden": line.reviewer_overridden,
    }


def serialize_order(order: Order) -> dict:
    return {
        "id": order.id,
        "po_number": order.po_number,
        "account_id": order.account_id,
        "source_filename": order.source_filename,
        "buyer_name_printed": order.buyer_name_printed,
        "ship_to_printed": order.ship_to_printed,
        "requested_delivery_date": order.requested_delivery_date,
        "payment_terms": order.payment_terms,
        "stated_total": order.stated_total,
        "currency": order.currency,
        "account_match_confidence": order.account_match_confidence,
        "status": order.status,
        "block_reason": order.block_reason,
        "block_detail": json.loads(order.block_detail_json) if order.block_detail_json else None,
        "review_reasons": json.loads(order.review_reasons_json) if order.review_reasons_json else [],
        "computed_lines_total": order.computed_lines_total,
        "total_variance_amount": order.total_variance_amount,
        "total_variance_pct": order.total_variance_pct,
        "duplicate_of_order_id": order.duplicate_of_order_id,
        "committed": order.committed,
        "lines": [serialize_line(l) for l in order.lines],
    }


def _blocking_reason_text(order: Order) -> str:
    if order.status == "blocked":
        if order.block_reason == "account_unresolved":
            return "Buyer account could not be resolved with sufficient confidence."
        if order.block_reason == "duplicate_po":
            detail = json.loads(order.block_detail_json) if order.block_detail_json else {}
            return f"Duplicate PO: this PO number already exists as order #{detail.get('existing_order_id')}."
        return order.block_reason or "Blocked."
    if order.status == "needs_review":
        reasons = json.loads(order.review_reasons_json) if order.review_reasons_json else []
        labels = {
            "total_variance": "computed line total does not match the stated total",
            "escalated_lines": "one or more lines require reviewer resolution",
            "infeasible_delivery_dates": "requested delivery date is not achievable for one or more lines",
        }
        return "Needs review: " + "; ".join(labels.get(r, r) for r in reasons)
    return ""


# --- Routes --------------------------------------------------------------

@app.post("/pos/upload")
def upload_po(file: UploadFile = File(...), db: Session = Depends(get_db)):
    pdf_bytes = file.file.read()
    try:
        extraction = extract_po(pdf_bytes)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e))

    header = extraction.get("header", {})
    order = Order(
        po_number=header.get("po_number"),
        source_filename=file.filename,
        buyer_name_printed=header.get("buyer_name_printed"),
        ship_to_printed=header.get("ship_to_printed"),
        requested_delivery_date=header.get("requested_delivery_date"),
        payment_terms=header.get("payment_terms"),
        stated_total=header.get("stated_total"),
        currency=header.get("currency"),
        status="needs_review",
    )
    db.add(order)
    db.flush()  # assign order.id

    audit.append_event(db, order.id, "extraction_completed", {"header": header, "line_count": len(extraction.get("lines", []))})

    # 1. Account resolution (always runs first; no lines processed if it fails)
    account_resolution = resolve_account(db, order.buyer_name_printed)
    order.account_match_confidence = account_resolution.confidence
    audit.append_event(db, order.id, "account_resolution", {
        "buyer_name_printed": order.buyer_name_printed,
        "confidence": account_resolution.confidence,
        "candidates": account_resolution.candidates,
    })

    from app.header_validation import ACCOUNT_CONFIDENCE_THRESHOLD

    if account_resolution.account is None or account_resolution.confidence < ACCOUNT_CONFIDENCE_THRESHOLD:
        order.status = "blocked"
        order.block_reason = "account_unresolved"
        order.block_detail_json = json.dumps({"candidates": account_resolution.candidates})
        audit.append_event(db, order.id, "blocked", {"reason": "account_unresolved"})
        db.commit()
        db.refresh(order)
        return serialize_order(order)

    resolved_account_id = account_resolution.account.account_id

    # 2. Duplicate PO check (also blocks before any line processing).
    # Deliberately checked using the resolved account id as a plain value,
    # BEFORE assigning it to order.account_id: assigning it first would let
    # SQLAlchemy's autoflush push that pending change to the DB as part of
    # the SELECT below, which would raise an IntegrityError against the
    # unique (po_number, account_id) constraint on the very row we're
    # trying to detect as a duplicate - autoflush would fail before our
    # own duplicate-check logic ever got a chance to handle it gracefully.
    dup = check_duplicate_po(db, order.po_number, resolved_account_id, exclude_order_id=order.id)
    if dup is not None:
        order.status = "blocked"
        order.block_reason = "duplicate_po"
        # account_id itself is intentionally left unset here (see note
        # above), so the resolved account is surfaced via block_detail
        # instead for audit/UI visibility.
        order.block_detail_json = json.dumps({"existing_order_id": dup.id, "resolved_account_id": resolved_account_id})
        audit.append_event(db, order.id, "blocked", {
            "reason": "duplicate_po", "existing_order_id": dup.id, "resolved_account_id": resolved_account_id,
        })
        db.commit()
        db.refresh(order)
        return serialize_order(order)

    order.account_id = resolved_account_id

    # 3. Line processing
    all_skus = db.scalars(select(SKU)).all()
    computed_total = 0.0
    any_escalated = False
    any_infeasible = False

    for i, line in enumerate(extraction.get("lines", []), start=1):
        result = match_line(all_skus, raw_text=line.get("raw_text", ""), requested_sku_text=line.get("requested_sku_text"))
        order_line = OrderLine(
            order_id=order.id,
            line_no=i,
            page_number=line.get("source_page"),
            raw_text=line.get("raw_text", ""),
            requested_sku_text=line.get("requested_sku_text"),
            requested_qty=line.get("requested_qty"),
            original_agent_output_json=json.dumps({
                "extracted_line": line,
                "match_status": result.status,
                "matched_sku": result.matched_sku,
                "confidence": result.confidence,
                "escalation_reason": result.escalation_reason,
                "candidates": result.candidates,
            }),
        )

        if result.status == "matched":
            sku = next((s for s in all_skus if s.sku_code == result.matched_sku), None)
            adjusted_qty, was_adjusted = apply_moq(sku, line.get("requested_qty") or 0)
            unit_price = resolve_unit_price(sku, account_resolution.account)
            ext = extended_price(unit_price, adjusted_qty)
            lead = check_lead_time(sku, order.requested_delivery_date)

            reasoning = result.reasoning
            if was_adjusted:
                reasoning += f" Quantity adjusted from {line.get('requested_qty')} to MOQ {adjusted_qty}."
            if not lead.feasible:
                reasoning += f" Requested delivery date is infeasible; earliest feasible date is {lead.earliest_feasible_date}."
                any_infeasible = True

            order_line.matched_sku = result.matched_sku
            order_line.match_confidence = result.confidence
            order_line.reasoning = reasoning
            order_line.status = "matched"
            order_line.adjusted_qty = adjusted_qty
            order_line.unit_price = unit_price
            order_line.extended_price = ext
            order_line.requested_delivery_feasible = lead.feasible
            order_line.earliest_feasible_date = lead.earliest_feasible_date
            computed_total += ext
        else:
            any_escalated = True
            order_line.status = "escalated"
            order_line.escalation_reason = result.escalation_reason
            order_line.escalation_candidates_json = json.dumps(result.candidates)
            order_line.reasoning = result.reasoning

        db.add(order_line)
        db.flush()
        audit.append_event(db, order.id, "line_processed", {
            "line_no": i, "status": order_line.status, "matched_sku": order_line.matched_sku,
            "confidence": order_line.match_confidence, "escalation_reason": order_line.escalation_reason,
        })

    # 4. Header validation that depends on line results
    variance = compute_total_variance(computed_total, order.stated_total)
    order.computed_lines_total = round(computed_total, 2)
    order.total_variance_amount = variance.amount
    order.total_variance_pct = variance.pct

    review_reasons = []
    if variance.exceeds_tolerance:
        review_reasons.append("total_variance")
    if any_escalated:
        review_reasons.append("escalated_lines")
    if any_infeasible:
        review_reasons.append("infeasible_delivery_dates")
    order.review_reasons_json = json.dumps(review_reasons)

    order.status = resolve_order_status(None, variance.exceeds_tolerance, any_escalated, any_infeasible)

    audit.append_event(db, order.id, "header_validation_completed", {
        "computed_lines_total": order.computed_lines_total,
        "variance_amount": variance.amount,
        "variance_pct": variance.pct,
        "exceeds_tolerance": variance.exceeds_tolerance,
        "any_escalated": any_escalated,
        "any_infeasible": any_infeasible,
        "final_status": order.status,
    })

    db.commit()
    db.refresh(order)
    return serialize_order(order)


@app.post("/pos/{order_id}/lines/{line_id}/resolve")
def resolve_line(order_id: int, line_id: int, body: ResolveLineRequest, db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    line = db.get(OrderLine, line_id)
    if line is None or line.order_id != order_id:
        raise HTTPException(status_code=404, detail="Line not found")
    if line.status != "escalated":
        raise HTTPException(status_code=409, detail=f"Line is not escalated (status={line.status})")

    sku = db.get(SKU, body.selected_sku)
    if sku is None:
        raise HTTPException(status_code=400, detail=f"Unknown SKU: {body.selected_sku}")

    account = db.get(Account, order.account_id) if order.account_id else None
    adjusted_qty, was_adjusted = apply_moq(sku, line.requested_qty or 0)
    unit_price = resolve_unit_price(sku, account)
    ext = extended_price(unit_price, adjusted_qty)
    lead = check_lead_time(sku, order.requested_delivery_date)

    reasoning = f"Reviewer selected {sku.sku_code} from escalation candidates."
    if was_adjusted:
        reasoning += f" Quantity adjusted from {line.requested_qty} to MOQ {adjusted_qty}."
    if not lead.feasible:
        reasoning += f" Requested delivery date is infeasible; earliest feasible date is {lead.earliest_feasible_date}."

    previous_state = {"status": line.status, "matched_sku": line.matched_sku, "escalation_reason": line.escalation_reason}

    line.matched_sku = sku.sku_code
    line.match_confidence = None
    line.status = "resolved"
    line.adjusted_qty = adjusted_qty
    line.unit_price = unit_price
    line.extended_price = ext
    line.requested_delivery_feasible = lead.feasible
    line.earliest_feasible_date = lead.earliest_feasible_date
    line.reasoning = reasoning
    line.reviewer_overridden = True
    db.flush()

    audit.append_event(db, order.id, "line_resolved", {
        "line_id": line.id, "previous": previous_state, "selected_sku": sku.sku_code,
    })

    # Recompute order-level status
    all_lines = db.scalars(select(OrderLine).where(OrderLine.order_id == order.id)).all()
    computed_total = sum(l.extended_price for l in all_lines if l.extended_price is not None)
    any_escalated = any(l.status == "escalated" for l in all_lines)
    any_infeasible = any(l.requested_delivery_feasible is False for l in all_lines)
    variance = compute_total_variance(computed_total, order.stated_total)

    order.computed_lines_total = round(computed_total, 2)
    order.total_variance_amount = variance.amount
    order.total_variance_pct = variance.pct

    review_reasons = []
    if variance.exceeds_tolerance:
        review_reasons.append("total_variance")
    if any_escalated:
        review_reasons.append("escalated_lines")
    if any_infeasible:
        review_reasons.append("infeasible_delivery_dates")
    order.review_reasons_json = json.dumps(review_reasons)

    if order.status != "blocked":
        order.status = resolve_order_status(None, variance.exceeds_tolerance, any_escalated, any_infeasible)

    audit.append_event(db, order.id, "header_validation_completed", {
        "computed_lines_total": order.computed_lines_total,
        "variance_amount": variance.amount,
        "variance_pct": variance.pct,
        "final_status": order.status,
    })

    db.commit()
    db.refresh(order)
    return serialize_order(order)


@app.post("/pos/{order_id}/commit")
def commit_order(order_id: int, db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")

    if order.committed:
        return serialize_order(order)

    if order.status != "ready_to_commit":
        raise HTTPException(status_code=409, detail={
            "error": "not_ready_to_commit",
            "status": order.status,
            "reason": _blocking_reason_text(order),
        })

    order.committed = True
    db.flush()
    audit.append_event(db, order.id, "committed", {"po_number": order.po_number, "account_id": order.account_id})
    db.commit()
    db.refresh(order)
    return serialize_order(order)


@app.get("/pos/{order_id}/audit")
def get_audit(order_id: int, db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return {
        "order": serialize_order(order),
        "events": audit.get_event_sequence(db, order_id),
    }


@app.get("/pos/{order_id}")
def get_order(order_id: int, db: Session = Depends(get_db)):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return serialize_order(order)


@app.get("/pos")
def list_orders(db: Session = Depends(get_db)):
    orders = db.scalars(select(Order).order_by(Order.id.desc())).all()
    return [serialize_order(o) for o in orders]


if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
