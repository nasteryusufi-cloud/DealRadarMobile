from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import StrEnum


class StoreType(StrEnum):
    STEAM = "steam"
    EPIC = "epic"


class DealType(StrEnum):
    DISCOUNT = "discount"
    FREE_NOW = "free_now"
    FREE_UPCOMING = "free_upcoming"
    TRACKED = "tracked"


@dataclass
class GameDeal:
    store: StoreType
    store_app_id: str
    title: str
    deal_type: DealType
    original_price: float = 0.0
    final_price: float = 0.0
    currency: str = "USD"
    discount_percent: int = 0
    price_try: float | None = None
    original_price_try: float | None = None
    url: str = ""
    image_url: str | None = None
    discount_start: datetime | None = None
    discount_end: datetime | None = None
    target_price_try: float | None = None

    @property
    def unique_key(self) -> str:
        return f"{self.store.value}:{self.store_app_id}"

    def to_dict(self) -> dict:
        data = asdict(self)
        data["store"] = self.store.value
        data["deal_type"] = self.deal_type.value
        data["discount_start"] = self.discount_start.isoformat() if self.discount_start else None
        data["discount_end"] = self.discount_end.isoformat() if self.discount_end else None
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "GameDeal":
        ds = data.get("discount_start")
        de = data.get("discount_end")
        return cls(
            store=StoreType(data["store"]),
            store_app_id=str(data["store_app_id"]),
            title=str(data["title"]),
            deal_type=DealType(data["deal_type"]),
            original_price=float(data.get("original_price", 0.0)),
            final_price=float(data.get("final_price", 0.0)),
            currency=str(data.get("currency", "USD")),
            discount_percent=int(data.get("discount_percent", 0)),
            price_try=data.get("price_try"),
            original_price_try=data.get("original_price_try"),
            url=str(data.get("url", "")),
            image_url=data.get("image_url"),
            discount_start=datetime.fromisoformat(ds) if ds else None,
            discount_end=datetime.fromisoformat(de) if de else None,
            target_price_try=data.get("target_price_try"),
        )


@dataclass
class ScanResult:
    usd_try_rate: float
    deals: list[GameDeal] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    scanned_at: datetime | None = None
