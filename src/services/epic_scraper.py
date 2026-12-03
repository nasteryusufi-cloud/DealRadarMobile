from datetime import UTC, datetime

import httpx

from core.models import DealType, GameDeal, StoreType


class EpicScraper:
    """Epic Games Store Turkiye (TRY / country=TR) asenkron tarayicisi."""

    FREE_GAMES_URL = "https://store-site-backend-static-ipv4.ak.epicgames.com/freeGamesPromotions"
    GRAPHQL_URL = "https://graphql.epicgames.com/graphql"
    HEADERS = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
        "Origin": "https://store.epicgames.com",
        "Referer": "https://store.epicgames.com/",
    }

    SEARCH_QUERY = """
    query searchStoreQuery(
        $allowCountries: String,
        $category: String,
        $count: Int,
        $country: String!,
        $keywords: String,
        $locale: String,
        $onSale: Boolean,
        $sortBy: String,
        $sortDir: String
    ) {
        Catalog {
            searchStore(
                allowCountries: $allowCountries
                category: $category
                count: $count
                country: $country
                keywords: $keywords
                locale: $locale
                onSale: $onSale
                sortBy: $sortBy
                sortDir: $sortDir
            ) {
                elements {
                    title
                    id
                    namespace
                    productSlug
                    urlSlug
                    catalogNs {
                        mappings(pageType: "productHome") {
                            pageSlug
                        }
                    }
                    offerMappings {
                        pageSlug
                    }
                    keyImages {
                        type
                        url
                    }
                    price(country: $country) {
                        totalPrice {
                            discountPrice
                            originalPrice
                            currencyCode
                        }
                    }
                    promotions {
                        promotionalOffers {
                            promotionalOffers {
                                startDate
                                endDate
                                discountSetting {
                                    discountPercentage
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    """

    async def fetch_free_games(self, client: httpx.AsyncClient) -> list[GameDeal]:
        resp = await client.get(
            self.FREE_GAMES_URL,
            params={"locale": "tr", "country": "TR", "allowCountries": "TR"},
            headers=self.HEADERS,
            timeout=15.0,
        )
        resp.raise_for_status()
        elements = (
            resp.json()
            .get("data", {})
            .get("Catalog", {})
            .get("searchStore", {})
            .get("elements", [])
        )

        now = datetime.now(UTC)
        deals: list[GameDeal] = []

        for elem in elements:
            promos = elem.get("promotions") or {}
            active_groups = promos.get("promotionalOffers") or []
            upcoming_groups = promos.get("upcomingPromotionalOffers") or []

            matched_offer = None
            deal_type = None

            for group in active_groups:
                for offer in group.get("promotionalOffers") or []:
                    ds = offer.get("discountSetting") or {}
                    if ds.get("discountPercentage") == 0:
                        start = self._parse_iso(offer.get("startDate"))
                        end = self._parse_iso(offer.get("endDate"))
                        if start and end and start <= now <= end:
                            matched_offer = (start, end)
                            deal_type = DealType.FREE_NOW
                            break
                if matched_offer:
                    break

            if not matched_offer:
                for group in upcoming_groups:
                    for offer in group.get("promotionalOffers") or []:
                        ds = offer.get("discountSetting") or {}
                        if ds.get("discountPercentage") == 0:
                            start = self._parse_iso(offer.get("startDate"))
                            end = self._parse_iso(offer.get("endDate"))
                            if start and end:
                                matched_offer = (start, end)
                                deal_type = DealType.FREE_UPCOMING
                                break
                    if matched_offer:
                        break

            if not matched_offer or not deal_type:
                continue

            total_price = (elem.get("price") or {}).get("totalPrice") or {}
            orig_minor = total_price.get("originalPrice") or 0
            currency = total_price.get("currencyCode") or "TRY"
            deals.append(
                GameDeal(
                    store=StoreType.EPIC,
                    store_app_id=f"{elem.get('namespace', '')}:{elem.get('id', '')}",
                    title=elem.get("title", "Bilinmeyen Oyun"),
                    deal_type=deal_type,
                    original_price=round(orig_minor / 100.0, 2),
                    final_price=0.0,
                    currency=currency,
                    discount_percent=100 if deal_type == DealType.FREE_NOW else 0,
                    url=self._build_url(elem),
                    image_url=self._pick_image(elem.get("keyImages") or []),
                    discount_start=matched_offer[0],
                    discount_end=matched_offer[1],
                )
            )
        return deals

    async def fetch_discounts(self, client: httpx.AsyncClient, count: int = 30) -> list[GameDeal]:
        variables = {
            "allowCountries": "TR",
            "category": "games/edition/base|bundles/games",
            "count": count,
            "country": "TR",
            "locale": "tr",
            "onSale": True,
            "sortBy": "currentPrice",
            "sortDir": "ASC",
        }
        return await self._run_graphql_search(client, variables, only_discounted=True)

    async def search_games(
        self, client: httpx.AsyncClient, query: str, count: int = 12
    ) -> list[GameDeal]:
        if not query.strip():
            return []
        variables = {
            "allowCountries": "TR",
            "category": "games/edition/base|bundles/games",
            "count": count,
            "country": "TR",
            "keywords": query.strip(),
            "locale": "tr",
            "sortBy": "relevancy",
            "sortDir": "DESC",
        }
        return await self._run_graphql_search(client, variables, only_discounted=False)

    async def _run_graphql_search(
        self, client: httpx.AsyncClient, variables: dict, only_discounted: bool
    ) -> list[GameDeal]:
        resp = await client.post(
            self.GRAPHQL_URL,
            json={"query": self.SEARCH_QUERY, "variables": variables},
            headers=self.HEADERS,
            timeout=15.0,
        )
        resp.raise_for_status()
        elements = (
            resp.json()
            .get("data", {})
            .get("Catalog", {})
            .get("searchStore", {})
            .get("elements", [])
        )

        deals: list[GameDeal] = []
        for elem in elements:
            total_price = (elem.get("price") or {}).get("totalPrice") or {}
            orig_minor = total_price.get("originalPrice") or 0
            final_minor = total_price.get("discountPrice") or 0
            currency = total_price.get("currencyCode") or "TRY"

            discount_pct = 0
            if orig_minor > 0 and final_minor < orig_minor:
                discount_pct = round((1 - (final_minor / orig_minor)) * 100)

            if only_discounted and discount_pct <= 0:
                continue

            promo_end = None
            promos = (elem.get("promotions") or {}).get("promotionalOffers") or []
            for group in promos:
                for offer in group.get("promotionalOffers") or []:
                    promo_end = self._parse_iso(offer.get("endDate"))
                    if promo_end:
                        break
                if promo_end:
                    break

            deal_type = (
                DealType.FREE_NOW
                if discount_pct == 100
                else (DealType.DISCOUNT if discount_pct > 0 else DealType.TRACKED)
            )
            deals.append(
                GameDeal(
                    store=StoreType.EPIC,
                    store_app_id=f"{elem.get('namespace', '')}:{elem.get('id', '')}",
                    title=elem.get("title", "Bilinmeyen Oyun"),
                    deal_type=deal_type,
                    original_price=round(orig_minor / 100.0, 2),
                    final_price=round(final_minor / 100.0, 2),
                    currency=currency,
                    discount_percent=discount_pct,
                    url=self._build_url(elem),
                    image_url=self._pick_image(elem.get("keyImages") or []),
                    discount_end=promo_end,
                )
            )
        return deals

    @staticmethod
    def _parse_iso(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None

    @staticmethod
    def _pick_image(images: list[dict]) -> str | None:
        priority = (
            "OfferImageWide",
            "DieselStoreFrontWide",
            "Thumbnail",
            "OfferImageTall",
        )
        by_type = {img.get("type"): img.get("url") for img in images if img.get("url")}
        for p in priority:
            if p in by_type:
                return by_type[p]
        return next(iter(by_type.values()), None)

    @staticmethod
    def _build_url(elem: dict) -> str:
        mappings = (elem.get("catalogNs") or {}).get("mappings") or []
        for m in mappings:
            if m.get("pageSlug"):
                return f"https://store.epicgames.com/tr/p/{m['pageSlug']}"

        offer_mappings = elem.get("offerMappings") or []
        for m in offer_mappings:
            if m.get("pageSlug"):
                return f"https://store.epicgames.com/tr/p/{m['pageSlug']}"

        slug = (elem.get("productSlug") or elem.get("urlSlug") or "").removesuffix("/home")
        if slug:
            return f"https://store.epicgames.com/tr/p/{slug}"
        return "https://store.epicgames.com/tr/"
