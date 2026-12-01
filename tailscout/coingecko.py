"""CoinGecko API client (onchain + core), with a keyless GeckoTerminal fallback.

Primary source is always the CoinGecko API:
  - Analyst/Lite/Pro key -> https://pro-api.coingecko.com/api/v3
  - Demo key / keyless   -> https://api.coingecko.com/api/v3

Some onchain endpoints require at least a Demo key on the CoinGecko host.
When CoinGecko answers 401/403 and no key is configured, the client falls
back to the GeckoTerminal public API (CoinGecko's onchain data product,
same dataset) so the agent still runs end to end. Every result records
which source served it; memos cite that source next to each figure.
"""

from __future__ import annotations

import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Optional

from .config import Config
from .http_client import FetchResult, HttpClient

NETWORK = "solana"
GT_BASE = "https://api.geckoterminal.com/api/v2"

# Quote tokens we treat as "real" pairs for scouting (SOL, stables).
KNOWN_QUOTES = {
    "So11111111111111111111111111111111111111112": "SOL",
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": "USDC",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": "USDT",
}


def _f(value: Any) -> Optional[float]:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _i(value: Any) -> Optional[int]:
    try:
        if value is None:
            return None
        return int(float(value))
    except (TypeError, ValueError):
        return None


@dataclass
class Pool:
    address: str
    name: str = ""
    dex: str = ""
    base_token: str = ""
    quote_token: str = ""
    base_price_usd: Optional[float] = None
    reserve_usd: Optional[float] = None
    fdv_usd: Optional[float] = None
    market_cap_usd: Optional[float] = None
    pool_created_at: str = ""
    price_change: dict = field(default_factory=dict)   # window -> pct
    volume_usd: dict = field(default_factory=dict)     # window -> usd
    transactions: dict = field(default_factory=dict)   # window -> {buys,sells,buyers,sellers}
    locked_liquidity_pct: Optional[float] = None
    origin: str = ""        # scout discovery source: new | trending
    source: str = ""
    fetched_at: str = ""

    @classmethod
    def from_payload(cls, item: dict, source: str, fetched_at: str) -> "Pool":
        a = item.get("attributes", {}) or {}
        rel = item.get("relationships", {}) or {}

        def rel_addr(key: str) -> str:
            rid = ((rel.get(key, {}) or {}).get("data", {}) or {}).get("id", "")
            return rid.split("_", 1)[1] if "_" in rid else rid

        tx = {}
        for win, vals in (a.get("transactions", {}) or {}).items():
            if isinstance(vals, dict):
                tx[win] = {
                    "buys": _i(vals.get("buys")),
                    "sells": _i(vals.get("sells")),
                    "buyers": _i(vals.get("buyers")),
                    "sellers": _i(vals.get("sellers")),
                }
        return cls(
            address=a.get("address", ""),
            name=a.get("name", "") or a.get("pool_name", ""),
            dex=((rel.get("dex", {}) or {}).get("data", {}) or {}).get("id", ""),
            base_token=rel_addr("base_token"),
            quote_token=rel_addr("quote_token"),
            base_price_usd=_f(a.get("base_token_price_usd")),
            reserve_usd=_f(a.get("reserve_in_usd")),
            fdv_usd=_f(a.get("fdv_usd")),
            market_cap_usd=_f(a.get("market_cap_usd")),
            pool_created_at=a.get("pool_created_at", "") or "",
            price_change={k: _f(v) for k, v in (a.get("price_change_percentage", {}) or {}).items()},
            volume_usd={k: _f(v) for k, v in (a.get("volume_usd", {}) or {}).items()},
            transactions=tx,
            locked_liquidity_pct=_f(a.get("locked_liquidity_percentage")),
            source=source,
            fetched_at=fetched_at,
        )


@dataclass
class TokenInfo:
    address: str
    name: str = ""
    symbol: str = ""
    decimals: Optional[int] = None
    coingecko_coin_id: str = ""
    total_supply: Optional[float] = None
    price_usd: Optional[float] = None
    fdv_usd: Optional[float] = None
    market_cap_usd: Optional[float] = None
    total_reserve_usd: Optional[float] = None
    volume_usd: dict = field(default_factory=dict)
    source: str = ""
    fetched_at: str = ""

    @classmethod
    def from_payload(cls, item: dict, source: str, fetched_at: str) -> "TokenInfo":
        a = item.get("attributes", {}) or {}
        vol = a.get("volume_usd", {})
        if isinstance(vol, dict):
            vol = {k: _f(v) for k, v in vol.items()}
        else:
            vol = {"h24": _f(vol)}
        return cls(
            address=a.get("address", ""),
            name=a.get("name", "") or "",
            symbol=a.get("symbol", "") or "",
            decimals=_i(a.get("decimals")),
            coingecko_coin_id=a.get("coingecko_coin_id", "") or "",
            total_supply=_f(a.get("normalized_total_supply") or a.get("total_supply")),
            price_usd=_f(a.get("price_usd")),
            fdv_usd=_f(a.get("fdv_usd")),
            market_cap_usd=_f(a.get("market_cap_usd")),
            total_reserve_usd=_f(a.get("total_reserve_in_usd")),
            volume_usd=vol,
            source=source,
            fetched_at=fetched_at,
        )


class CoinGeckoClient:
    def __init__(self, config: Config, http: HttpClient) -> None:
        self._cfg = config
        self._http = http
        self._base = config.coingecko_base
        self._headers: dict = {}
        if config.coingecko_api_key:
            if config.coingecko_plan == "pro":
                self._headers["x-cg-pro-api-key"] = config.coingecko_api_key
            else:
                self._headers["x-cg-demo-api-key"] = config.coingecko_api_key

    # -- plumbing ---------------------------------------------------------
    def _cg(self, path: str, ttl: float) -> FetchResult:
        return self._http.get_json(f"{self._base}{path}", ttl=ttl, headers=self._headers)

    def _gt(self, path: str, ttl: float) -> FetchResult:
        return self._http.get_json(f"{GT_BASE}{path}", ttl=ttl)

    def _onchain(self, cg_path: str, gt_path: str, ttl: float) -> tuple[FetchResult, str]:
        """CoinGecko first; GeckoTerminal fallback only on auth gating."""
        res = self._cg(cg_path, ttl)
        if res.ok:
            return res, "CoinGecko API"
        if res.status in (401, 403) and not self._cfg.coingecko_api_key:
            gt = self._gt(gt_path, ttl)
            if gt.ok:
                return gt, "GeckoTerminal API (CoinGecko onchain data, keyless fallback)"
            return gt, "GeckoTerminal API (CoinGecko onchain data, keyless fallback)"
        return res, "CoinGecko API"

    # -- onchain ----------------------------------------------------------
    def new_pools(self, page: int = 1) -> tuple[list[Pool], FetchResult]:
        res, source = self._onchain(
            f"/onchain/networks/{NETWORK}/new_pools?page={page}",
            f"/networks/{NETWORK}/new_pools?page={page}",
            ttl=45,
        )
        return self._pools(res, source), res

    def trending_pools(self, page: int = 1) -> tuple[list[Pool], FetchResult]:
        res, source = self._onchain(
            f"/onchain/networks/{NETWORK}/trending_pools?page={page}",
            f"/networks/{NETWORK}/trending_pools?page={page}",
            ttl=60,
        )
        return self._pools(res, source), res

    def pool_info(self, pool_address: str) -> tuple[Optional[Pool], FetchResult]:
        res, source = self._onchain(
            f"/onchain/networks/{NETWORK}/pools/{pool_address}",
            f"/networks/{NETWORK}/pools/{pool_address}",
            ttl=60,
        )
        if res.ok and isinstance(res.data, dict) and isinstance(res.data.get("data"), dict):
            return Pool.from_payload(res.data["data"], source, res.fetched_at), res
        return None, res

    def token_info(self, token_address: str) -> tuple[Optional[TokenInfo], FetchResult]:
        res, source = self._onchain(
            f"/onchain/networks/{NETWORK}/tokens/{token_address}",
            f"/networks/{NETWORK}/tokens/{token_address}",
            ttl=120,
        )
        if res.ok and isinstance(res.data, dict) and isinstance(res.data.get("data"), dict):
            return TokenInfo.from_payload(res.data["data"], source, res.fetched_at), res
        return None, res

    def token_pools(self, token_address: str) -> tuple[list[Pool], FetchResult]:
        res, source = self._onchain(
            f"/onchain/networks/{NETWORK}/tokens/{token_address}/pools",
            f"/networks/{NETWORK}/tokens/{token_address}/pools",
            ttl=120,
        )
        return self._pools(res, source), res

    def token_prices(self, addresses: list[str]) -> tuple[dict, FetchResult]:
        """Batch prices via CoinGecko simple token_price (key-gated).

        Falls back to per-token info prices in keyless mode.
        Returns {address: {price_usd, change_24h_pct, source, fetched_at}}.
        """
        joined = ",".join(addresses[:30])
        res = self._cg(
            f"/onchain/simple/networks/{NETWORK}/token_price/{joined}"
            "?include_24hr_price_change=true",
            ttl=30,
        )
        out: dict = {}
        if res.ok and isinstance(res.data, dict):
            prices = (res.data.get("data", {}) or {}).get("attributes", {}) or {}
            token_prices = prices.get("token_prices", {}) or {}
            changes = prices.get("h24_price_change_percentage", {}) or {}
            for addr in addresses:
                if addr in token_prices:
                    out[addr] = {
                        "price_usd": _f(token_prices.get(addr)),
                        "change_24h_pct": _f(changes.get(addr)),
                        "source": "CoinGecko API",
                        "fetched_at": res.fetched_at,
                    }
            return out, res
        # Keyless fallback: token info per address (cached, throttled).
        for addr in addresses:
            info, _ = self.token_info(addr)
            if info and info.price_usd is not None:
                out[addr] = {
                    "price_usd": info.price_usd,
                    "change_24h_pct": None,
                    "source": info.source,
                    "fetched_at": info.fetched_at,
                }
        return out, res

    def _pools(self, res: FetchResult, source: str) -> list[Pool]:
        if not res.ok or not isinstance(res.data, dict):
            return []
        items = res.data.get("data", [])
        if not isinstance(items, list):
            return []
        return [Pool.from_payload(it, source, res.fetched_at) for it in items if isinstance(it, dict)]

    # -- core CoinGecko ---------------------------------------------------
    def categories(self) -> tuple[list[dict], FetchResult]:
        res = self._cg("/coins/categories", ttl=600)
        rows = res.data if (res.ok and isinstance(res.data, list)) else []
        return rows, res

    def category_markets(self, category_id: str, per_page: int = 10) -> tuple[list[dict], FetchResult]:
        """Top coins in a category by market cap (same-category comparables)."""
        q = urllib.parse.urlencode({
            "vs_currency": "usd", "category": category_id,
            "order": "market_cap_desc", "per_page": per_page,
            "price_change_percentage": "24h",
        })
        res = self._cg(f"/coins/markets?{q}", ttl=900)
        rows = res.data if (res.ok and isinstance(res.data, list)) else []
        out = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            out.append({
                "id": row.get("id", ""),
                "symbol": (row.get("symbol") or "").upper(),
                "name": row.get("name", ""),
                "market_cap": _f(row.get("market_cap")),
                "price_change_24h": _f(row.get("price_change_percentage_24h_in_currency")),
            })
        return out, res

    def trending_search(self) -> tuple[dict, FetchResult]:
        res = self._cg("/search/trending", ttl=300)
        return (res.data if res.ok and isinstance(res.data, dict) else {}), res

    def coin_by_contract(self, token_address: str) -> tuple[Optional[dict], FetchResult]:
        res = self._cg(f"/coins/{NETWORK}/contract/{token_address}", ttl=600)
        if res.ok and isinstance(res.data, dict):
            return res.data, res
        return None, res

    def coin_by_id(self, coin_id: str) -> tuple[Optional[dict], FetchResult]:
        q = urllib.parse.urlencode(
            {"localization": "false", "tickers": "false", "community_data": "true",
             "developer_data": "false", "sparkline": "false"}
        )
        res = self._cg(f"/coins/{coin_id}?{q}", ttl=600)
        if res.ok and isinstance(res.data, dict):
            return res.data, res
        return None, res

    def search(self, query: str) -> tuple[dict, FetchResult]:
        q = urllib.parse.urlencode({"query": query})
        res = self._cg(f"/search?{q}", ttl=300)
        return (res.data if res.ok and isinstance(res.data, dict) else {}), res
