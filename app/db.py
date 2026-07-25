import json
import os
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Account, AccountAlias, Base, SKU

ROOT_DIR = Path(__file__).resolve().parent.parent
FIXTURES_DIR = ROOT_DIR / "fixtures"

DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{(FIXTURES_DIR / 'app.db').as_posix()}")

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if "sqlite" in DATABASE_URL else {})
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db() -> None:
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)


def get_session() -> Session:
    return SessionLocal()


def seed_from_fixtures(session: Session, force: bool = False) -> None:
    """Loads fixtures/catalog.json and fixtures/accounts.json into the DB
    if the tables are empty (or always, if force=True). Idempotent."""
    sku_count = session.scalar(select(SKU).limit(1))
    if force or sku_count is None:
        session.query(SKU).delete()
        catalog_path = FIXTURES_DIR / "catalog.json"
        with open(catalog_path, encoding="utf-8") as f:
            catalog = json.load(f)
        for item in catalog:
            session.add(SKU(**item))

    account_count = session.scalar(select(Account).limit(1))
    if force or account_count is None:
        session.query(AccountAlias).delete()
        session.query(Account).delete()
        accounts_path = FIXTURES_DIR / "accounts.json"
        with open(accounts_path, encoding="utf-8") as f:
            accounts = json.load(f)
        for acct in accounts:
            aliases = acct.pop("aliases", [])
            account = Account(**acct)
            account.aliases = [AccountAlias(alias_text=a) for a in aliases]
            session.add(account)

    session.commit()


if __name__ == "__main__":
    init_db()
    with SessionLocal() as session:
        seed_from_fixtures(session, force=True)
    print(f"Initialized DB at {DATABASE_URL} and seeded from fixtures.")
