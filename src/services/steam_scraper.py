import asyncio
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime

import httpx

from core.models import DealType, GameDeal, StoreType


class SteamScraper:
    """Steam Store Turkiye (cc=tr) asenkron tarayicisi."""

    BASE_URL = "https://store.steampowered.com/api"
    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
        ),
        "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8",
    }

    async def fetch_specials(self, client: httpx.AsyncClient) -> list[GameDeal]:
        resp = await client.get(
            f"{self.BASE_URL}/featuredcategories",
            params={"cc": "tr", "l": "turkish"},
            headers=self.HEADERS,
            timeout=15.0,
        )
        resp.raise_for_status()
        data = resp.json()

        seen_ids: set[str] = set()
        deals: list[GameDeal] = []

        candidate_lists: list[list[dict]] = []
        for key in ("specials", "top_sellers", "new_releases"):
            section = data.get(key)
            if isinstance(section, dict) and isinstance(section.get("items"), list):
                candidate_lists.append(section["items"])

        for key, val in data.items():
            if key.isdigit() and isinstance(val, dict) and isinstance(val.get("items"), list):
                candidate_lists.append(val["items"])

        for items in candidate_lists:
            for item in items:
                deal = self._parse_featured_item(item)
                if deal and deal.store_app_id not in seen_ids and deal.discount_percent > 0:
                    seen_ids.add(deal.store_app_id)
                    deals.append(deal)

        return deals

    async def search_games(
        self, client: httpx.AsyncClient, query: str, limit: int = 12
    ) -> list[GameDeal]:
        if not query.strip():
            return []

        resp = await client.get(
            f"{self.BASE_URL}/storesearch/",
            params={"term": query.strip(), "cc": "tr", "l": "turkish"},
            headers=self.HEADERS,
            timeout=12.0,
        )
        resp.raise_for_status()
        data = resp.json()

        results: list[GameDeal] = []
        for item in (data.get("items") or [])[:limit]:
            app_id = str(item.get("id", ""))
            name = item.get("name")
            if not app_id or not name:
                continue

            price_info = item.get("price") or {}
            orig_cents = price_info.get("initial") or 0
            final_cents = price_info.get("final") or 0
            orig_price = round(orig_cents / 100.0, 2)
            final_price = round(final_cents / 100.0, 2)
            currency = price_info.get("currency", "USD")

            discount_pct = 0
            if orig_cents > 0 and final_cents < orig_cents:
                discount_pct = round((1 - (final_cents / orig_cents)) * 100)

            deal_type = DealType.DISCOUNT if discount_pct > 0 else DealType.TRACKED
            if orig_cents == 0 and final_cents == 0:
                deal_type = DealType.TRACKED

            results.append(
                GameDeal(
                    store=StoreType.STEAM,
                    store_app_id=app_id,
                    title=name,
                    deal_type=deal_type,
                    original_price=orig_price,
                    final_price=final_price,
                    currency=currency,
                    discount_percent=discount_pct,
                    url=f"https://store.steampowered.com/app/{app_id}/",
                    image_url=item.get("tiny_image")
                    or (
                        "https://shared.fastly.steamstatic.com/"
                        f"store_item_assets/steam/apps/{app_id}/header.jpg"
                    ),
                )
            )
        return results

    async def fetch_app_price(self, client: httpx.AsyncClient, app_id: str) -> GameDeal | None:
        resp = await client.get(
            f"{self.BASE_URL}/appdetails",
            params={"appids": app_id, "cc": "tr", "l": "turkish"},
            headers=self.HEADERS,
            timeout=12.0,
        )
        resp.raise_for_status()
        payload = resp.json().get(str(app_id))
        if not payload or not payload.get("success"):
            return None

        info = payload.get("data") or {}
        name = info.get("name")
        if not name:
            return None

        is_free = bool(info.get("is_free", False))
        po = info.get("price_overview") or {}

        if is_free and not po:
            orig_price, final_price, discount_pct, currency = 0.0, 0.0, 0, "USD"
        else:
            orig_price = round((po.get("initial") or 0) / 100.0, 2)
            final_price = round((po.get("final") or 0) / 100.0, 2)
            discount_pct = int(po.get("discount_percent") or 0)
            currency = po.get("currency", "USD")

        return GameDeal(
            store=StoreType.STEAM,
            store_app_id=str(app_id),
            title=name,
            deal_type=DealType.DISCOUNT if discount_pct > 0 else DealType.TRACKED,
            original_price=orig_price,
            final_price=final_price,
            currency=currency,
            discount_percent=discount_pct,
            url=f"https://store.steampowered.com/app/{app_id}/",
            image_url=info.get("header_image"),
        )

    async def resolve_steam_id64(self, client: httpx.AsyncClient, profile_input: str) -> str:
        raw = profile_input.strip().rstrip("/")
        if raw.isdigit() and len(raw) >= 16:
            return raw
        m_prof = re.search(r"steamcommunity\.com/profiles/(\d+)", raw)
        if m_prof:
            return m_prof.group(1)

        vanity = raw
        m_id = re.search(r"steamcommunity\.com/id/([^/]+)", raw)
        if m_id:
            vanity = m_id.group(1)

        resp = await client.get(
            f"https://steamcommunity.com/id/{vanity}/",
            params={"xml": "1"},
            headers=self.HEADERS,
            timeout=12.0,
        )
        resp.raise_for_status()
        root = ET.fromstring(resp.text)
        sid_node = root.find("steamID64")
        if sid_node is None or not sid_node.text:
            raise ValueError("Steam profili bulunamadi veya gizli.")
        return sid_node.text.strip()

    async def fetch_public_wishlist(
        self,
        client: httpx.AsyncClient,
        profile_input: str,
        max_items: int = 20,
    ) -> list[GameDeal]:
        steam_id = await self.resolve_steam_id64(client, profile_input)
        resp = await client.get(
            "https://api.steampowered.com/IWishlistService/GetWishlist/v1/",
            params={"steamid": steam_id},
            headers=self.HEADERS,
            timeout=15.0,
        )
        resp.raise_for_status()
        items = (resp.json().get("response") or {}).get("items") or []
        if not items:
            return []

        sem = asyncio.Semaphore(5)

        async def _load_one(app_id: str) -> GameDeal | None:
            async with sem:
                try:
                    return await self.fetch_app_price(client, app_id)
                except Exception:
                    return None

        app_ids = [str(it["appid"]) for it in items[:max_items] if it.get("appid")]
        results = await asyncio.gather(*(_load_one(aid) for aid in app_ids))
        return [r for r in results if r is not None]

    @staticmethod
    def _parse_featured_item(item: dict) -> GameDeal | None:
        app_id = item.get("id")
        name = item.get("name")
        if not app_id or not name:
            return None

        orig_cents = item.get("original_price")
        final_cents = item.get("final_price")
        if orig_cents is None or final_cents is None:
            return None

        discount_pct = int(item.get("discount_percent") or 0)
        exp_ts = item.get("discount_expiration")
        discount_end = datetime.fromtimestamp(int(exp_ts), tz=UTC) if exp_ts else None

        deal_type = DealType.FREE_NOW if discount_pct == 100 else DealType.DISCOUNT
        return GameDeal(
            store=StoreType.STEAM,
            store_app_id=str(app_id),
            title=name,
            deal_type=deal_type,
            original_price=round(orig_cents / 100.0, 2),
            final_price=round(final_cents / 100.0, 2),
            currency=item.get("currency") or "USD",
            discount_percent=discount_pct,
            url=f"https://store.steampowered.com/app/{app_id}/",
            image_url=item.get("large_capsule_image") or item.get("header_image"),
            discount_end=discount_end,
        )
