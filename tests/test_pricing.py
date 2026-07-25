from app.models import SKU, Account
from app.pricing import extended_price, resolve_unit_price


def test_no_account_uses_list_price():
    sku = SKU(sku_code="A", description="d", product_type="tee", material="brass",
              thread_type="npt", pressure_rating=None, size="2in", schedule=None,
              unit_of_measure="EA", moq=1, list_price=100.0, lead_time_days=1)
    assert resolve_unit_price(sku, None) == 100.0


def test_preferred_tier_applies_discount_not_list_price():
    sku = SKU(sku_code="A", description="d", product_type="tee", material="brass",
              thread_type="npt", pressure_rating=None, size="2in", schedule=None,
              unit_of_measure="EA", moq=1, list_price=100.0, lead_time_days=1)
    account = Account(account_id="acct_1", canonical_name="X", ship_to_address="Y", price_tier="preferred")
    assert resolve_unit_price(sku, account) == 95.0


def test_premium_tier_discount():
    sku = SKU(sku_code="A", description="d", product_type="tee", material="brass",
              thread_type="npt", pressure_rating=None, size="2in", schedule=None,
              unit_of_measure="EA", moq=1, list_price=100.0, lead_time_days=1)
    account = Account(account_id="acct_1", canonical_name="X", ship_to_address="Y", price_tier="premium")
    assert resolve_unit_price(sku, account) == 90.0


def test_extended_price():
    assert extended_price(12.5, 4) == 50.0
