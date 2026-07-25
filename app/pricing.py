from app.config import TIER_DISCOUNTS


def resolve_unit_price(sku, account) -> float:
    """Applies the tier resolved from the buyer account, not list price."""
    if account is None:
        return sku.list_price
    discount = TIER_DISCOUNTS.get(account.price_tier, 0.0)
    return round(sku.list_price * (1 - discount), 2)


def extended_price(unit_price: float, quantity: float) -> float:
    return round(unit_price * quantity, 2)
