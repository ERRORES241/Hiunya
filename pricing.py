"""Цена для клиента из цены магазина (ЮMoney, рубли)."""
from decimal import ROUND_CEILING, Decimal

COST_SHARE = Decimal("0.5")    # товар обходится нам в половину цены магазина
MARGIN_SHARE = Decimal("0.5")  # сверху добавляем половину себестоимости
EXTRA_PERCENT = Decimal("2")   # и ещё пару процентов


def client_price(shop_price) -> int:
    """1600 в магазине -> 800 себестоимость -> 1200 -> 1224 клиенту."""
    cost = Decimal(str(shop_price)) * COST_SHARE
    price = cost * (1 + MARGIN_SHARE) * (1 + EXTRA_PERCENT / 100)
    return int(price.to_integral_value(ROUND_CEILING))
