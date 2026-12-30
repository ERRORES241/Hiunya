"""Клиент магазина MadOut2: вход по ID и список товаров конкретного игрока.

Только чтение: оплату и получение подарков клиент не трогает.
"""
import json
import logging
import re
import time
from urllib.parse import quote

import requests

from flight import Tree

API = "https://api-webshop.madout.games"
HUB = "https://hub.madout.games"
TIMEOUT = 20
# Цены ЮMoney (в рублях). Без USER_COUNTRY магазин считает визит первым и сбрасывает
# способ оплаты на xsolla, а это другие цены и другая валюта.
PAYMENT_COOKIES = "USER_COUNTRY=UA; PAYMENT_TYPE=yoomoney"
CURRENCY = "RUB"

# id блока на странице -> название раздела
SECTIONS = {
    "exclusive-offer": "Эксклюзивный оффер",
    "bundles": "Наборы",
    "promo-offers": "Специальные предложения",
    "daily-income": "Ежедневный доход",
    "currency-offers": "Припасы",
    "clan-packs": "Клановые наборы",
    "events": "События",
    "battle-passes": "Баттл пасс",
    "game-currency": "Валюта",
    "premium": "Премиум",
}
OTHER = "Другие предложения"
SKIP = {"free-gifts"}  # бесплатные подарки игрок забирает сам
NOT_OFFERS = {"scroll-content", "svg-sprite-inline", "google-analytics", "premium-subscription"}
LEFT = re.compile(r"Осталось:? (\d+)\s*/\s*(\d+)")
LEFT_ONLY = re.compile(r"Доступно: (\d+)")  # у валюты с бонусом: сколько осталось, без лимита
log = logging.getLogger("uvicorn.error")


class ShopError(Exception):
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def _request(method, url, **kwargs):
    try:
        response = requests.request(method, url, timeout=TIMEOUT, **kwargs)
    except requests.RequestException as error:
        raise ShopError("Магазин MadOut2 не отвечает") from error
    if response.status_code == 429:
        raise ShopError("Слишком много запросов, попробуйте через минуту", 429)
    return response


def login(user_id: int) -> dict:
    response = _request("POST", f"{API}/login", json={"user_id": user_id},
                        headers={"Accept": "application/json", "Origin": HUB})
    if response.status_code == 500:  # так магазин отвечает на неверный ID
        raise ShopError("Игрок с таким ID не найден. Проверьте ID, а если он верный, "
                        "попробуйте позже", 404)
    if not response.ok:  # магазин лежит или не пускает наш сервер, ID тут ни при чём
        raise ShopError(f"Магазин не дал войти ({response.status_code})")
    try:
        data = response.json()
        return {"id": data["user_id"], "nickname": data["nickname"],
                "configsVersion": data.get("configs_version") or None}
    except (ValueError, KeyError, TypeError) as error:
        raise ShopError("Магазин изменил формат входа, нужно обновить клиент") from error


def fetch_page(user: dict) -> bytes:
    value = {k: v for k, v in user.items() if v is not None}
    user_data = quote(json.dumps(value, ensure_ascii=False, separators=(",", ":")), safe="")
    response = _request("GET", f"{HUB}/ru", headers={
        "RSC": "1",
        "Cookie": f"{PAYMENT_COOKIES}; NEXT_LOCALE=ru; USER_DATA={user_data}",
    })
    if not response.ok:
        raise ShopError(f"Не удалось открыть магазин ({response.status_code})")
    return response.content


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _image(tree, props):
    src = tree.deref(props.get("src"))
    if isinstance(src, dict):
        src = src.get("src")
    if not isinstance(src, str) or src.startswith("$"):
        return None
    return HUB + src if src.startswith("/") else src


def _text(tree, props):
    """Текст элемента <p>/<h4>, склеенный из соседних кусков."""
    children = tree.deref(props.get("children"))
    parts = children if isinstance(children, list) and children[:1] != ["$"] else [children]
    parts = [tree.deref(p) for p in parts]
    if not all(isinstance(p, (str, int, float)) or p is None for p in parts):
        return None
    text = "".join(str(p) for p in parts
                   if p is not None and not isinstance(p, bool) and not str(p).startswith("$"))
    return re.sub(r"\s+", " ", text).strip() or None


def _offer_ids(tree, node):
    found = {}
    for props, chain in tree.walk(node):
        ids = tree.deref(props.get("productIds"))
        if isinstance(ids, dict) and ids.get("offer_id"):
            found.setdefault(ids["offer_id"], (props, chain))
    return found


def _read_card(tree, offer_id, button, card, now):
    rewards, texts, images = [], [], []
    price = currency = expires = None
    # цена лежит внутри кнопки покупки, поэтому соседний товар сюда попасть не может
    for props, _ in tree.walk(button.get("children")):
        if "currentPrice" in props:
            price, currency = _number(props["currentPrice"]), props.get("currency")
            break
    for props, _ in tree.walk(card):
        listed = tree.deref(props.get("rewards"))
        items = listed if isinstance(listed, list) else [props] if "rarity" in props else []
        for item in items:
            item = tree.deref(item)
            if isinstance(item, dict) and item.get("item"):
                reward = {"id": item["item"], "name": item.get("name") or item["item"],
                          "amount": _number(item.get("amount")) or 1}
                if reward not in rewards:
                    rewards.append(reward)
        if _number(props.get("timestamp")):
            expires = int(props["timestamp"])
        if props.get("aria-label") == "text-field":
            text = _text(tree, props)
            if text and text not in texts:
                texts.append(text)
        image = _image(tree, props)
        if image and image not in images:
            images.append(image)

    left = next((LEFT.search(t) for t in texts if LEFT.search(t)), None)
    left = {"remaining": int(left[1]), "limit": int(left[2])} if left else None
    if left is None:
        only = next((m for m in map(LEFT_ONLY.fullmatch, texts) if m), None)
        left = {"remaining": int(only[1]), "limit": None} if only else None
    reason = None
    if tree.deref(button.get("disabled")) is True or (left and left["remaining"] == 0):
        reason = "лимит покупок исчерпан"
    elif expires and expires <= now:
        reason = "время акции вышло"
    elif not price or price < 0:
        reason = "магазин не отдал цену"
        log.warning("Товар %s можно купить, но цены нет: он скрыт", offer_id)

    joined = " ".join(images)
    kind = ("Гемы" if re.search(r"gem|in_app_hard", joined)
            else "Золото" if re.search(r"gold|coin|in_app_soft", joined) else None)
    main = next((i for i in images if "/cdn/" in i), None)
    main = main or next((i for i in images if not re.search(
        r"offer-default|new-year|background|pattern|descr-|-badge|-light\.", i)), None)
    return {
        "offer_id": offer_id, "available": reason is None, "reason": reason,
        "price": price, "currency": currency, "expires": expires, "left": left,
        "rewards": rewards, "image": main, "kind": kind,
        "texts": [t for t in texts if not LEFT.search(t)],
    }


def parse_offers(data: bytes, now: float | None = None) -> list[dict]:
    now = now or time.time()
    tree = Tree(data)
    blocks = {}
    for props, _ in tree.walk(tree.rows.get("0")):
        block = props.get("id")
        if isinstance(block, str) and block not in NOT_OFFERS and "children" in props:
            blocks.setdefault(block, props)

    sections, seen = [], set()
    for block, props in blocks.items():
        if block in SKIP:
            continue
        offers = []
        for offer_id, (button, chain) in _offer_ids(tree, props["children"]).items():
            if offer_id in seen:
                continue
            seen.add(offer_id)
            # карточка — самый внешний элемент, внутри которого только эта акция
            card = next((p for p in chain if len(_offer_ids(tree, p.get("children"))) == 1),
                        None)
            card = card["children"] if card else button.get("children")
            offers.append(_read_card(tree, offer_id, button, card, now))
        if offers:
            if block not in SECTIONS:  # лучше показать новый раздел без названия, чем потерять
                log.warning("Новый раздел в магазине: %s, добавь его в SECTIONS", block)
            sections.append({"id": block, "title": SECTIONS.get(block, OTHER),
                             "offers": offers})
    # валюта есть у каждого игрока, поэтому совсем без цен страница не бывает
    if not any(o["price"] for s in sections for o in s["offers"]):
        raise ShopError("Магазин изменил разметку, нужно обновить разбор страницы")
    return sections


def player_offers(user_id: int) -> dict:
    user = login(user_id)
    data = fetch_page(user)
    # без этой проверки можно незаметно показать гостевые товары вместо личных
    if not re.search(rb'"(?:userId|id)":"?%s\b' % str(user["id"]).encode(), data):
        raise ShopError("Магазин не принял вход, показаны были бы чужие товары")
    sections = parse_offers(data)
    # цена в другой валюте означает, что магазин отдал не ЮMoney: считать по ней нельзя
    wrong = {o["currency"] for s in sections for o in s["offers"]
             if o["available"] and o["currency"] != CURRENCY}
    if wrong:
        raise ShopError(f"Магазин отдал цены не ЮMoney, валюта: {wrong}")
    return {"player": {"id": user["id"], "nickname": user["nickname"]},
            "checked_at": int(time.time()), "sections": sections}
