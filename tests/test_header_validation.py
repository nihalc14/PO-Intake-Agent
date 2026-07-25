from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.header_validation import (
    check_duplicate_po,
    check_lead_time,
    compute_total_variance,
    resolve_account,
    resolve_order_status,
)
from app.models import Account, AccountAlias, Base, Order, SKU


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    s = Session()
    acct = Account(account_id="acct_1", canonical_name="Riverside Mechanical Contractors LLC",
                    ship_to_address="addr", price_tier="standard")
    acct.aliases = [AccountAlias(alias_text="Riverside Mechanical")]
    s.add(acct)
    s.commit()
    yield s
    s.close()


def test_resolve_account_exact_canonical_name(session):
    result = resolve_account(session, "Riverside Mechanical Contractors LLC")
    assert result.account.account_id == "acct_1"
    assert result.confidence >= 0.95


def test_resolve_account_via_alias_spelling(session):
    result = resolve_account(session, "Riverside Mechanical")
    assert result.account.account_id == "acct_1"
    assert result.confidence >= 0.8


def test_resolve_account_unrecognizable_name_below_threshold(session):
    result = resolve_account(session, "Totally Unrelated Company Name Zzz")
    assert result.confidence < 0.8


def test_duplicate_po_detected(session):
    order = Order(po_number="PO-1001", account_id="acct_1", status="ready_to_commit")
    session.add(order)
    session.commit()

    dup = check_duplicate_po(session, "PO-1001", "acct_1")
    assert dup is not None
    assert dup.id == order.id

    none_dup = check_duplicate_po(session, "PO-1001", "acct_1", exclude_order_id=order.id)
    assert none_dup is None

    different_account = check_duplicate_po(session, "PO-1001", "acct_other")
    assert different_account is None


def test_total_variance_within_tolerance():
    result = compute_total_variance(computed_lines_total=1000.0, stated_total=1004.0)
    assert result.exceeds_tolerance is False


def test_total_variance_exceeds_tolerance():
    result = compute_total_variance(computed_lines_total=1000.0, stated_total=900.0)
    assert result.exceeds_tolerance is True
    assert result.pct > 0.005


def test_lead_time_infeasible():
    sku = SKU(sku_code="A", description="d", product_type="tee", material="brass",
              thread_type="npt", pressure_rating=None, size="2in", schedule=None,
              unit_of_measure="EA", moq=1, list_price=10.0, lead_time_days=10)
    result = check_lead_time(sku, "2026-01-05", reference_date=date(2026, 1, 1))
    assert result.feasible is False
    assert result.earliest_feasible_date == "2026-01-11"


def test_lead_time_feasible():
    sku = SKU(sku_code="A", description="d", product_type="tee", material="brass",
              thread_type="npt", pressure_rating=None, size="2in", schedule=None,
              unit_of_measure="EA", moq=1, list_price=10.0, lead_time_days=3)
    result = check_lead_time(sku, "2026-01-10", reference_date=date(2026, 1, 1))
    assert result.feasible is True


def test_status_precedence_blocked_wins():
    assert resolve_order_status("account_unresolved", True, True, True) == "blocked"


def test_status_precedence_needs_review_over_ready():
    assert resolve_order_status(None, True, False, False) == "needs_review"
    assert resolve_order_status(None, False, True, False) == "needs_review"
    assert resolve_order_status(None, False, False, True) == "needs_review"


def test_status_precedence_ready_to_commit():
    assert resolve_order_status(None, False, False, False) == "ready_to_commit"
