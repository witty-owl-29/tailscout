"""Jupiter price cross-check (free lite API, no key)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .config import Config
from .http_client import HttpClient


@dataclass
class JupiterPrice:
    address: str
    ok: bool = False
    price_usd: Optional[float] = None
    liquidity_usd: Optional[float] = None
    change_24h_pct: Optional[float] = None
    error: str = ""
    fetched_at: str = ""


class JupiterClient:
    def __init__(self, config: Config, http: HttpClient) -> None:
        self._base = config.jupiter_price_url.rstrip("/")
        self._http = http

    def prices(self, addresses: list[str]) -> dict[str, JupiterPrice]:
        out: dict[str, JupiterPrice] = {}
        if not addresses:
            return out
        ids = ",".join(addresses[:50])
        res = self._http.get_json(f"{self._base}?ids={ids}", ttl=30)
        if not res.ok or not isinstance(res.data, dict):
            for addr in addresses:
                out[addr] = JupiterPrice(
                    address=addr, error=res.error or "jupiter price unavailable",
                    fetched_at=res.fetched_at,
                )
            return out
        for addr in addresses:
            row = res.data.get(addr)
            if isinstance(row, dict) and row.get("usdPrice") is not None:
                out[addr] = JupiterPrice(
                    address=addr,
                    ok=True,
                    price_usd=float(row["usdPrice"]),
                    liquidity_usd=float(row["liquidity"]) if row.get("liquidity") is not None else None,
                    change_24h_pct=float(row["priceChange24h"]) if row.get("priceChange24h") is not None else None,
                    fetched_at=res.fetched_at,
                )
            else:
                out[addr] = JupiterPrice(
                    address=addr, error="not priced by Jupiter (no route/liquidity)",
                    fetched_at=res.fetched_at,
                )
        return out
