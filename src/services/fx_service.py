import time

import httpx


class FXService:
    """Canli USD -> TRY kur servisi."""

    _cached_rate: float | None = None
    _last_fetched: float = 0.0
    _ttl_seconds: float = 6 * 3600
    _fallback_rate: float = 50.0

    @classmethod
    async def get_usd_try_rate(cls, client: httpx.AsyncClient) -> float:
        now = time.monotonic()
        if cls._cached_rate is not None and (now - cls._last_fetched) < cls._ttl_seconds:
            return cls._cached_rate

        rate = await cls._fetch_open_er(client)
        if rate is None:
            rate = await cls._fetch_frankfurter(client)

        if rate is not None and rate > 0:
            cls._cached_rate = rate
            cls._last_fetched = now
            return rate

        return cls._cached_rate or cls._fallback_rate

    @staticmethod
    async def _fetch_open_er(client: httpx.AsyncClient) -> float | None:
        try:
            resp = await client.get("https://open.er-api.com/v6/latest/USD", timeout=8.0)
            resp.raise_for_status()
            rate = resp.json().get("rates", {}).get("TRY")
            return float(rate) if rate else None
        except Exception:
            return None

    @staticmethod
    async def _fetch_frankfurter(client: httpx.AsyncClient) -> float | None:
        try:
            resp = await client.get(
                "https://api.frankfurter.dev/v1/latest",
                params={"base": "USD", "symbols": "TRY"},
                timeout=8.0,
            )
            resp.raise_for_status()
            rate = resp.json().get("rates", {}).get("TRY")
            return float(rate) if rate else None
        except Exception:
            return None
