import re

from core.models import GameDeal

_NOISE_CHARS = "™®©:;,.'\"!?()[]-"
_NOISE_RE = re.compile(f"[{re.escape(_NOISE_CHARS)}]")
_SPACE_RE = re.compile(r"\s+")
_SUFFIXES = (
    " standard edition",
    " definitive edition",
    " complete edition",
    " game of the year edition",
    " goty edition",
    " enhanced edition",
    " director's cut",
    " directors cut",
    " pc edition",
    " edition",
)


def normalize_title(title: str) -> str:
    text = title.lower().strip()
    text = _NOISE_RE.sub(" ", text)
    text = _SPACE_RE.sub(" ", text).strip()
    for suffix in _SUFFIXES:
        if text.endswith(suffix) and len(text) > len(suffix) + 3:
            text = text[: -len(suffix)].strip()
    return text


def build_cross_store_map(deals: list[GameDeal]) -> dict[str, list[GameDeal]]:
    grouped: dict[str, list[GameDeal]] = {}
    for d in deals:
        norm = normalize_title(d.title)
        if norm:
            grouped.setdefault(norm, []).append(d)
    return grouped


def find_cheaper_counterpart(
    deal: GameDeal,
    grouped: dict[str, list[GameDeal]],
) -> tuple[str, float] | None:
    if deal.price_try is None or deal.price_try <= 0:
        return None
    norm = normalize_title(deal.title)
    best_store: str | None = None
    best_price: float | None = None
    for peer in grouped.get(norm, []):
        if peer.store == deal.store or peer.price_try is None:
            continue
        if peer.price_try < deal.price_try - 5.0 and (
            best_price is None or peer.price_try < best_price
        ):
            best_price = peer.price_try
            best_store = peer.store.value
    if best_store is not None and best_price is not None:
        return best_store, best_price
    return None
