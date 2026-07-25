from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SKU(Base):
    __tablename__ = "skus"

    sku_code: Mapped[str] = mapped_column(primary_key=True)
    description: Mapped[str] = mapped_column(Text)
    product_type: Mapped[str]
    material: Mapped[str]
    thread_type: Mapped[Optional[str]]
    pressure_rating: Mapped[Optional[str]]
    size: Mapped[str]
    schedule: Mapped[Optional[str]]
    unit_of_measure: Mapped[str]
    moq: Mapped[int]
    list_price: Mapped[float]
    lead_time_days: Mapped[int]


class Account(Base):
    __tablename__ = "accounts"

    account_id: Mapped[str] = mapped_column(primary_key=True)
    canonical_name: Mapped[str]
    ship_to_address: Mapped[str]
    price_tier: Mapped[str]

    aliases: Mapped[list["AccountAlias"]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )


class AccountAlias(Base):
    __tablename__ = "account_aliases"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.account_id"))
    alias_text: Mapped[str]

    account: Mapped["Account"] = relationship(back_populates="aliases")


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("po_number", "account_id", name="uq_po_account"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    po_number: Mapped[Optional[str]]
    account_id: Mapped[Optional[str]] = mapped_column(ForeignKey("accounts.account_id"), nullable=True)
    source_filename: Mapped[Optional[str]]

    buyer_name_printed: Mapped[Optional[str]]
    ship_to_printed: Mapped[Optional[str]]
    requested_delivery_date: Mapped[Optional[str]]
    payment_terms: Mapped[Optional[str]]
    stated_total: Mapped[Optional[float]]
    currency: Mapped[Optional[str]]

    account_match_confidence: Mapped[Optional[float]]
    status: Mapped[str] = mapped_column(default="needs_review")
    block_reason: Mapped[Optional[str]]
    block_detail_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    review_reasons_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    computed_lines_total: Mapped[Optional[float]]
    total_variance_amount: Mapped[Optional[float]]
    total_variance_pct: Mapped[Optional[float]]

    duplicate_of_order_id: Mapped[Optional[int]]

    committed: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=_now)

    lines: Mapped[list["OrderLine"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderLine.line_no"
    )
    events: Mapped[list["AuditEvent"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="AuditEvent.seq"
    )


class OrderLine(Base):
    __tablename__ = "order_lines"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    line_no: Mapped[int]
    page_number: Mapped[Optional[int]]
    raw_text: Mapped[str] = mapped_column(Text)

    requested_sku_text: Mapped[Optional[str]]
    matched_sku: Mapped[Optional[str]] = mapped_column(ForeignKey("skus.sku_code"), nullable=True)
    match_confidence: Mapped[Optional[float]]
    reasoning: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(default="escalated")  # matched | escalated | resolved
    escalation_reason: Mapped[Optional[str]]
    escalation_candidates_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    requested_qty: Mapped[Optional[float]]
    adjusted_qty: Mapped[Optional[float]]
    unit_price: Mapped[Optional[float]]
    extended_price: Mapped[Optional[float]]

    requested_delivery_feasible: Mapped[Optional[bool]]
    earliest_feasible_date: Mapped[Optional[str]]

    original_agent_output_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reviewer_overridden: Mapped[bool] = mapped_column(default=False)

    order: Mapped["Order"] = relationship(back_populates="lines")


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    seq: Mapped[int]
    event_type: Mapped[str]
    payload_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(default=_now)

    order: Mapped["Order"] = relationship(back_populates="events")
