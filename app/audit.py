import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditEvent


def append_event(session: Session, order_id: int, event_type: str, payload: dict) -> AuditEvent:
    next_seq = session.scalar(
        select(AuditEvent.seq).where(AuditEvent.order_id == order_id).order_by(AuditEvent.seq.desc())
    )
    seq = (next_seq or 0) + 1
    event = AuditEvent(
        order_id=order_id,
        seq=seq,
        event_type=event_type,
        payload_json=json.dumps(payload, default=str),
    )
    session.add(event)
    session.flush()
    return event


def get_event_sequence(session: Session, order_id: int) -> list[dict]:
    events = session.scalars(
        select(AuditEvent).where(AuditEvent.order_id == order_id).order_by(AuditEvent.seq)
    ).all()
    return [
        {
            "seq": e.seq,
            "event_type": e.event_type,
            "payload": json.loads(e.payload_json),
            "created_at": e.created_at.isoformat(),
        }
        for e in events
    ]
