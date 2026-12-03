import asyncio
from datetime import UTC, datetime

import httpx

from core.models import GameDeal, ScanResult, StoreType
from services.epic_scraper import EpicScraper
from services.fx_service import FXService
from services.steam_scraper import SteamScraper


class MobileScanner:
    """Steam, Epic ve Takip Listesi icin asenkron mobil tarayici."""

    def __init__(self) -> None:
        self.steam = SteamScraper()
        self.epic = EpicScraper()

    async def scan_all(self, watched: list[GameDeal] | None = None) -> ScanResult:
        errors: list[str] = []
        deals: list[GameDeal] = []

        async with httpx.AsyncClient(follow_redirects=True) as client:
            results = await asyncio.gather(
                FXService.get_usd_try_rate(client),
                self.steam.fetch_specials(client),
                self.epic.fetch_free_games(client),
                self.epic.fetch_discounts(client, count=30),
                return_exceptions=True,
            )

            usd_try = results[0] if isinstance(results[0], float) else 50.0
            seen_keys: set[str] = set()

            for res in results[1:]:
                if isinstance(res, Exception):
                    errors.append(str(res))
                    continue
                for deal in res:
                    if deal.unique_key in seen_keys:
                        continue
                    seen_keys.add(deal.unique_key)
                    self._enrich_try(deal, usd_try)
                    deals.append(deal)

            if watched:
                for w in watched:
                    if w.unique_key in seen_keys:
                        continue
                    try:
                        fresh: GameDeal | None = None
                        if w.store == StoreType.STEAM:
                            fresh = await self.steam.fetch_app_price(client, w.store_app_id)
                        else:
                            matches = await self.epic.search_games(client, w.title, count=4)
                            for m in matches:
                                if m.unique_key == w.unique_key:
                                    fresh = m
                                    break
                        if fresh is not None:
                            fresh.target_price_try = w.target_price_try
                            self._enrich_try(fresh, usd_try)
                            deals.append(fresh)
                    except Exception:
                        pass

        return ScanResult(
            usd_try_rate=usd_try,
            deals=deals,
            errors=errors,
            scanned_at=datetime.now(UTC),
        )

    async def search_both(self, query: str) -> list[GameDeal]:
        if not query.strip():
            return []
        async with httpx.AsyncClient(follow_redirects=True) as client:
            results = await asyncio.gather(
                FXService.get_usd_try_rate(client),
                self.steam.search_games(client, query, limit=10),
                self.epic.search_games(client, query, count=10),
                return_exceptions=True,
            )
        usd_try = results[0] if isinstance(results[0], float) else 50.0
        combined: list[GameDeal] = []
        for res in results[1:]:
            if isinstance(res, list):
                for d in res:
                    self._enrich_try(d, usd_try)
                    combined.append(d)
        return combined

    async def search_other_store(self, title: str, current_store: StoreType) -> list[GameDeal]:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            usd_try = await FXService.get_usd_try_rate(client)
            if current_store == StoreType.STEAM:
                matches = await self.epic.search_games(client, title, count=6)
            else:
                matches = await self.steam.search_games(client, title, limit=6)
        for d in matches:
            self._enrich_try(d, usd_try)
        return matches

    async def import_wishlist(self, profile_input: str) -> list[GameDeal]:
        async with httpx.AsyncClient(follow_redirects=True) as client:
            usd_try = await FXService.get_usd_try_rate(client)
            deals = await self.steam.fetch_public_wishlist(client, profile_input, max_items=20)
        for d in deals:
            self._enrich_try(d, usd_try)
        return deals

    @staticmethod
    def _enrich_try(deal: GameDeal, usd_try: float) -> None:
        if deal.currency == "TRY":
            deal.price_try = deal.final_price
            deal.original_price_try = deal.original_price
        elif deal.currency == "USD":
            deal.price_try = round(deal.final_price * usd_try, 2)
            deal.original_price_try = round(deal.original_price * usd_try, 2)
