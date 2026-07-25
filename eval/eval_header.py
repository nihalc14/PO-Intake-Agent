"""Evaluates header validation recall against the 3 header defects seeded
in the PO-1008 fixture (total mismatch, infeasible delivery date,
duplicate PO) plus the alias-resolution positive case. Per PRD Story 3,
recall on the seeded defects must be 100%.
"""
import json
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import seed_from_fixtures
from app.header_validation import (
    ACCOUNT_CONFIDENCE_THRESHOLD,
    check_duplicate_po,
    check_lead_time,
    compute_total_variance,
    resolve_account,
)
from app.models import SKU, Base, Order

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
GT_DIR = FIXTURES / "ground_truth"


def load_gt(doc_id: str) -> dict:
    with open(GT_DIR / f"{doc_id}.json", encoding="utf-8") as f:
        return json.load(f)


def make_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    seed_from_fixtures(session, force=True)
    return session


def check_alias_resolution(session) -> dict:
    gt = load_gt("PO-1008")
    result = resolve_account(session, gt["buyer_name_printed"])
    passed = (
        result.account is not None
        and result.account.account_id == gt["account_id"]
        and result.confidence >= ACCOUNT_CONFIDENCE_THRESHOLD
    )
    return {
        "check": "alias_resolution", "passed": passed,
        "buyer_name_printed": gt["buyer_name_printed"],
        "resolved_account_id": result.account.account_id if result.account else None,
        "confidence": result.confidence,
    }


def check_total_mismatch(gt: dict) -> dict:
    variance = compute_total_variance(gt["computed_lines_total"], gt["header"]["stated_total"])
    return {
        "check": "total_mismatch", "passed": variance.exceeds_tolerance,
        "computed_lines_total": gt["computed_lines_total"], "stated_total": gt["header"]["stated_total"],
        "variance_pct": variance.pct,
    }


def check_infeasible_date(session, gt: dict) -> dict:
    any_infeasible = False
    details = []
    for ln in gt["lines"]:
        sku_code = ln.get("expected_matched_sku")
        if not sku_code:
            continue
        sku = session.get(SKU, sku_code)
        lead = check_lead_time(sku, gt["header"]["requested_delivery_date"])
        details.append({"sku": sku_code, "feasible": lead.feasible, "earliest_feasible_date": lead.earliest_feasible_date})
        if not lead.feasible:
            any_infeasible = True
    return {"check": "infeasible_date", "passed": any_infeasible, "requested_delivery_date": gt["header"]["requested_delivery_date"], "lines": details}


def check_duplicate_po_detection(session) -> dict:
    gt = load_gt("PO-1001")
    existing = Order(po_number=gt["po_number"], account_id=gt["account_id"], status="ready_to_commit")
    session.add(existing)
    session.commit()

    dup = check_duplicate_po(session, gt["po_number"], gt["account_id"])
    passed = dup is not None and dup.id == existing.id
    return {"check": "duplicate_po", "passed": passed, "po_number": gt["po_number"], "account_id": gt["account_id"]}


def run() -> dict:
    session = make_session()
    gt_1008 = load_gt("PO-1008")

    checks = [
        check_alias_resolution(session),
        check_total_mismatch(gt_1008),
        check_infeasible_date(session, gt_1008),
        check_duplicate_po_detection(session),
    ]
    session.close()

    seeded_defect_checks = [c for c in checks if c["check"] in ("total_mismatch", "infeasible_date", "duplicate_po")]
    recall = sum(1 for c in seeded_defect_checks if c["passed"]) / len(seeded_defect_checks)

    return {"checks": checks, "seeded_defect_recall": recall, "recall_100_pct": recall == 1.0}


if __name__ == "__main__":
    result = run()
    for c in result["checks"]:
        print(f"[{'PASS' if c['passed'] else 'FAIL'}] {c['check']}")
    print(f"\nSeeded header-defect recall: {result['seeded_defect_recall']:.0%} "
          f"({'PASS' if result['recall_100_pct'] else 'FAIL'} - target 100%)")
