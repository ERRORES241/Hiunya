"""Название и описание товара для клиента."""
import re

BADGE = re.compile(r"\+\s?\d+%|Выгодно!?|Лучший выбор|Только на сайте|Доступно: \d+")
NUMBER = re.compile(r"[\d ]+")
UNITS = {"Гемы": "алмазов", "Золото": "золота"}


def _format(number):
    return f"{number:,}".replace(",", "\u00a0")


def describe(section_id, offer):
    """Возвращает (название, строки описания)."""
    texts = [t for t in offer["texts"] if not BADGE.fullmatch(t)]
    numbers = [int(t.replace(" ", "")) for t in texts if NUMBER.fullmatch(t)]
    words = [t for t in texts if not NUMBER.fullmatch(t)]
    # мужской и женский костюмы, оружие и его улучшение называются одинаково
    names = list(dict.fromkeys(r["name"] for r in offer["rewards"]))

    if section_id == "premium" and words:
        days = next((t for t in words if re.fullmatch(r"\d+ (день|дня|дней)", t)), None)
        if days:
            return f"Премиум на {days}", [f"В подарок: {name}" for name in names]
    if names:
        return " + ".join(names), [f"{r['name']}: {_format(r['amount'])}"
                                   for r in offer["rewards"] if r["amount"] > 1]
    if numbers and offer["kind"] in UNITS:
        # при бонусе x2/x3 магазин пишет два числа: обычное и то, что игрок получит
        usual, amount = min(numbers), max(numbers)
        title = " ".join([_format(amount), UNITS[offer["kind"]], *words])
        return title, [f"С бонусом, обычно {_format(usual)}"] if amount > usual else []
    if texts:
        return texts[0], texts[1:]
    return offer["offer_id"], []
