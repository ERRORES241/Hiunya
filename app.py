"""Сайт: клиент вводит ID и видит всё, что может купить в магазине, с нашими ценами."""
import logging
import re
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

from cards import describe
from pricing import client_price
from shop import ShopError, player_offers

INDEX = Path(__file__).parent / "static" / "index.html"
PUBLIC = ("offer_id", "image", "left", "expires")
log = logging.getLogger("uvicorn.error")


def public_view(result):
    """Только то, что игрок может купить. Цену магазина не отдаём: по ней видно нашу наценку."""
    sections = []
    for section in result["sections"]:
        offers = []
        for offer in section["offers"]:
            if offer["available"]:
                title, details = describe(section["id"], offer)
                offers.append({key: offer[key] for key in PUBLIC} |
                              {"title": title, "details": details,
                               "price": client_price(offer["price"])})
        if offers:
            sections.append({"title": section["title"], "offers": offers})
    return result | {"sections": sections}


async def index(request):
    return FileResponse(INDEX)


async def offers(request):
    raw = re.sub(r"\s", "", request.query_params.get("id", ""))
    if not re.fullmatch(r"[0-9]{1,15}", raw) or int(raw) == 0:
        return JSONResponse({"error": "ID должен состоять только из цифр"}, 400)
    try:
        result = await run_in_threadpool(player_offers, int(raw))
    except ShopError as error:
        log.warning("ID %s: %s", raw, error)
        message = (str(error) if error.status < 500
                   else "Не получилось загрузить товары. Попробуйте ещё раз чуть позже")
        return JSONResponse({"error": message}, error.status)
    return JSONResponse(public_view(result), headers={"Cache-Control": "no-store"})


app = Starlette(routes=[Route("/", index), Route("/api/offers", offers)])

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8010)
