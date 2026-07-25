"""End-to-end orchestration tests for app/main.py, using the real matching
and header-validation pipeline against the fixture catalog/accounts, but
with extract_po() monkeypatched to return a canned extraction built from
the ground-truth fixtures - this avoids needing a live GEMINI_API_KEY
while still exercising the full upload -> validate -> resolve -> commit ->
audit flow end to end.
"""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.main as main_module
from app.db import seed_from_fixtures
from app.models import Base

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
GT_DIR = FIXTURES / "ground_truth"


def load_gt(doc_id: str) -> dict:
    with open(GT_DIR / f"{doc_id}.json", encoding="utf-8") as f:
        return json.load(f)


def extraction_from_ground_truth(gt: dict) -> dict:
    header = {
        "po_number": gt["po_number"],
        "buyer_name_printed": gt["buyer_name_printed"],
        "ship_to_printed": gt["header"]["ship_to_printed"],
        "requested_delivery_date": gt["header"]["requested_delivery_date"],
        "payment_terms": gt["header"]["payment_terms"],
        "stated_total": gt["header"]["stated_total"],
        "currency": gt["header"]["currency"],
    }
    lines = [
        {
            "raw_text": ln["raw_text"],
            "requested_sku_text": ln["requested_sku_text"],
            "requested_qty": ln["requested_qty"],
            "confidence": "high",
            "source_page": 1,
        }
        for ln in gt["lines"]
    ]
    return {"header": header, "lines": lines}


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    engine = create_engine(f"sqlite:///{db_path}")
    TestSessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(engine)
    with TestSessionLocal() as session:
        seed_from_fixtures(session, force=True)

    monkeypatch.setattr(main_module, "SessionLocal", TestSessionLocal)
    monkeypatch.setattr(main_module, "init_db", lambda: None)
    monkeypatch.setattr(main_module, "seed_from_fixtures", lambda *a, **k: None)

    with TestClient(main_module.app) as c:
        yield c


def upload(client, monkeypatch, doc_id, filename="test.pdf"):
    gt = load_gt(doc_id)
    extraction = extraction_from_ground_truth(gt)
    monkeypatch.setattr(main_module, "extract_po", lambda pdf_bytes: extraction)
    return client.post("/pos/upload", files={"file": (filename, b"%PDF-fake%", "application/pdf")})


def test_baseline_ready_to_commit_and_commit(client, monkeypatch):
    gt = load_gt("PO-1001")
    resp = upload(client, monkeypatch, "PO-1001")
    assert resp.status_code == 200
    order = resp.json()
    assert order["status"] == "ready_to_commit"
    assert order["account_id"] == "acct_001"
    assert order["computed_lines_total"] == gt["computed_lines_total"]
    assert all(l["status"] == "matched" for l in order["lines"])

    commit_resp = client.post(f"/pos/{order['id']}/commit")
    assert commit_resp.status_code == 200
    assert commit_resp.json()["committed"] is True

    # idempotent re-commit
    commit_resp2 = client.post(f"/pos/{order['id']}/commit")
    assert commit_resp2.status_code == 200
    assert commit_resp2.json()["id"] == order["id"]


def test_commit_blocked_when_not_ready(client, monkeypatch):
    resp = upload(client, monkeypatch, "PO-1003")
    order = resp.json()
    assert order["status"] == "needs_review"
    assert "escalated_lines" in order["review_reasons"]

    commit_resp = client.post(f"/pos/{order['id']}/commit")
    assert commit_resp.status_code == 409
    detail = commit_resp.json()["detail"]
    assert detail["status"] == "needs_review"
    assert "reviewer resolution" in detail["reason"] or detail["reason"]


def test_escalated_lines_resolve_clears_review_reason(client, monkeypatch):
    resp = upload(client, monkeypatch, "PO-1003")
    order = resp.json()
    assert all(l["status"] == "escalated" for l in order["lines"])

    for line in order["lines"]:
        candidate_sku = line["escalation_candidates"][0]["sku_code"]
        r = client.post(
            f"/pos/{order['id']}/lines/{line['id']}/resolve",
            json={"selected_sku": candidate_sku},
        )
        assert r.status_code == 200
        order = r.json()

    assert all(l["status"] == "resolved" for l in order["lines"])
    assert "escalated_lines" not in order["review_reasons"]


def test_header_defects_alias_variance_and_infeasible_date(client, monkeypatch):
    resp = upload(client, monkeypatch, "PO-1008")
    order = resp.json()
    assert order["account_id"] == "acct_008"  # resolved via alias
    assert order["status"] == "needs_review"
    assert "total_variance" in order["review_reasons"]
    assert "infeasible_delivery_dates" in order["review_reasons"]
    assert any(l["requested_delivery_feasible"] is False for l in order["lines"])


def test_duplicate_po_blocks_second_submission(client, monkeypatch):
    first = upload(client, monkeypatch, "PO-1001").json()
    client.post(f"/pos/{first['id']}/commit")

    second = upload(client, monkeypatch, "PO-1001").json()
    assert second["status"] == "blocked"
    assert second["block_reason"] == "duplicate_po"
    assert second["block_detail"]["existing_order_id"] == first["id"]


def test_audit_trail_has_expected_event_types(client, monkeypatch):
    order = upload(client, monkeypatch, "PO-1001").json()
    audit_resp = client.get(f"/pos/{order['id']}/audit")
    assert audit_resp.status_code == 200
    events = audit_resp.json()["events"]
    event_types = {e["event_type"] for e in events}
    assert {"extraction_completed", "account_resolution", "line_processed", "header_validation_completed"} <= event_types
    seqs = [e["seq"] for e in events]
    assert seqs == sorted(seqs)
