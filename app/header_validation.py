from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import ACCOUNT_MATCH_THRESHOLD, TOTAL_VARIANCE_TOLERANCE
from app.models import Account, AccountAlias, Order


@dataclass
class AccountResolution:
    account: Optional[Account]
    confidence: float
    candidates: list  # [{"account_id":..., "name":..., "confidence":...}]


def resolve_account(session: Session, buyer_name_printed: Optional[str]) -> AccountResolution:
    if not buyer_name_printed:
        return AccountResolution(account=None, confidence=0.0, candidates=[])

    printed_lower = buyer_name_printed.strip().lower()
    accounts = session.scalars(select(Account)).all()

    scored = []
    for account in accounts:
        names = [account.canonical_name] + [a.alias_text for a in account.aliases]
        best = max(fuzz.token_sort_ratio(printed_lower, n.lower()) / 100.0 for n in names)
        scored.append((account, best))

    scored.sort(key=lambda t: t[1], reverse=True)
    candidates = [
        {"account_id": a.account_id, "name": a.canonical_name, "confidence": round(c, 4)}
        for a, c in scored[:5]
    ]

    if not scored:
        return AccountResolution(account=None, confidence=0.0, candidates=[])

    best_account, best_confidence = scored[0]
    return AccountResolution(account=best_account, confidence=round(best_confidence, 4), candidates=candidates)


def check_duplicate_po(
    session: Session, po_number: Optional[str], account_id: Optional[str], exclude_order_id: Optional[int] = None
) -> Optional[Order]:
    if not po_number or not account_id:
        return None
    stmt = select(Order).where(Order.po_number == po_number, Order.account_id == account_id)
    if exclude_order_id is not None:
        stmt = stmt.where(Order.id != exclude_order_id)
    return session.scalars(stmt).first()


@dataclass
class TotalVarianceResult:
    computed_total: float
    stated_total: Optional[float]
    amount: Optional[float]
    pct: Optional[float]
    exceeds_tolerance: bool


def compute_total_variance(computed_lines_total: float, stated_total: Optional[float]) -> TotalVarianceResult:
    if stated_total is None or stated_total == 0:
        return TotalVarianceResult(computed_lines_total, stated_total, None, None, False)
    amount = round(computed_lines_total - stated_total, 2)
    pct = round(abs(amount) / stated_total, 4)
    return TotalVarianceResult(
        computed_total=computed_lines_total,
        stated_total=stated_total,
        amount=amount,
        pct=pct,
        exceeds_tolerance=pct > TOTAL_VARIANCE_TOLERANCE,
    )


@dataclass
class LeadTimeResult:
    feasible: bool
    earliest_feasible_date: Optional[str]


def check_lead_time(sku, requested_delivery_date: Optional[str], reference_date: Optional[date] = None) -> LeadTimeResult:
    if sku is None or not requested_delivery_date:
        return LeadTimeResult(feasible=True, earliest_feasible_date=None)
    reference_date = reference_date or date.today()
    try:
        requested = datetime.strptime(requested_delivery_date, "%Y-%m-%d").date()
    except ValueError:
        return LeadTimeResult(feasible=True, earliest_feasible_date=None)
    earliest = reference_date + timedelta(days=sku.lead_time_days)
    feasible = requested >= earliest
    return LeadTimeResult(feasible=feasible, earliest_feasible_date=earliest.isoformat())


def resolve_order_status(
    blocked_reason: Optional[str],
    variance_exceeds: bool,
    any_line_escalated: bool,
    any_infeasible_date: bool,
) -> str:
    """Status precedence: blocked > needs_review > ready_to_commit."""
    if blocked_reason:
        return "blocked"
    if variance_exceeds or any_line_escalated or any_infeasible_date:
        return "needs_review"
    return "ready_to_commit"


ACCOUNT_CONFIDENCE_THRESHOLD = ACCOUNT_MATCH_THRESHOLD
