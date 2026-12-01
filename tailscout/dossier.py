"""Dossier assembly: gather every input the scoring engine reasons over.

Each piece keeps its provenance (source + fetch time) so memos can cite
where every figure came from. Missing data is represented explicitly,
never invented.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from .coingecko import CoinGeckoClient, Pool, TokenInfo
from .jupiter import JupiterClient, JupiterPrice
from .solana_rpc import HolderCheck, MintCheck, SolanaRpc


@dataclass
class Dossier:
    mint: str
    token: Optional[TokenInfo] = None
    pools: list = field(default_factory=list)          # list[Pool], reserve desc
    main_pool: Optional[Pool] = None
    mint_check: Optional[MintCheck] = None
    holder_check: Optional[HolderCheck] = None
    jupiter: Optional[JupiterPrice] = None
    coin: Optional[dict] = None                        # CoinGecko coin record if listed
    categories: list = field(default_factory=list)     # category names for this coin
    category_change_24h: Optional[float] = None        # best-matching category 24h %
    category_name: str = ""
    comparables: list = field(default_factory=list)    # same-category top coins (24h %)
    trending: bool = False
    notes: list = field(default_factory=list)          # data gaps, plainly stated
    assembled_at: str = ""

    @property
    def symbol(self) -> str:
        if self.token and self.token.symbol:
            return self.token.symbol
        if self.coin:
            return (self.coin.get("symbol") or "").upper()
        return self.mint[:6] + "…"

    @property
    def name(self) -> str:
        if self.token and self.token.name:
            return self.token.name
        if self.coin:
            return self.coin.get("name") or ""
        return "Unknown token"

    @property
    def price_usd(self) -> Optional[float]:
        if self.main_pool and self.main_pool.base_price_usd:
            return self.main_pool.base_price_usd
        if self.token:
            return self.token.price_usd
        return None

    @property
    def total_reserve_usd(self) -> Optional[float]:
        if self.token and self.token.total_reserve_usd:
            return self.token.total_reserve_usd
        reserves = [p.reserve_usd for p in self.pools if p.reserve_usd]
        return sum(reserves) if reserves else None

    @property
    def pool_age_hours(self) -> Optional[float]:
        if not self.main_pool or not self.main_pool.pool_created_at:
            return None
        try:
            created = datetime.strptime(
                self.main_pool.pool_created_at, "%Y-%m-%dT%H:%M:%SZ"
            ).replace(tzinfo=timezone.utc)
        except ValueError:
            return None
        return (datetime.now(timezone.utc) - created).total_seconds() / 3600.0


def assemble_dossier(
    cg: CoinGeckoClient,
    rpc: SolanaRpc,
    jup: JupiterClient,
    mint: str,
    categories_cache: Optional[list] = None,
    trending_cache: Optional[dict] = None,
    deep: bool = True,
) -> Dossier:
    """Build a full dossier for one mint.

    deep=True adds the main-pool detail call (locked liquidity) and the
    CoinGecko coin record (categories). Scout pre-screening uses deep=False.
    """
    from .http_client import utcnow_iso

    d = Dossier(mint=mint, assembled_at=utcnow_iso())

    info, res = cg.token_info(mint)
    d.token = info
    if not res.ok:
        d.notes.append(f"Token info unavailable ({res.error or 'no data'}).")

    pools, pres = cg.token_pools(mint)
    pools = [p for p in pools if p.base_token == mint] or pools
    pools.sort(key=lambda p: (p.reserve_usd or 0), reverse=True)
    d.pools = pools
    if pools:
        d.main_pool = pools[0]
        if deep and d.main_pool.locked_liquidity_pct is None:
            detailed, _ = cg.pool_info(d.main_pool.address)
            if detailed is not None:
                d.main_pool = detailed
                d.pools[0] = detailed
    elif not pres.ok:
        d.notes.append(f"Pool data unavailable ({pres.error or 'no data'}).")

    d.mint_check = rpc.mint_check(mint)
    if not d.mint_check.ok:
        d.notes.append(f"Mint authority check unavailable ({d.mint_check.error}).")

    supply = d.mint_check.supply_ui if d.mint_check else None
    d.holder_check = rpc.holder_check(mint, supply)
    if not d.holder_check.ok:
        d.notes.append(
            "Holder concentration unavailable on this RPC "
            f"({d.holder_check.error}); distribution scored from activity breadth."
        )

    d.jupiter = jup.prices([mint]).get(mint)
    if d.jupiter and not d.jupiter.ok:
        d.notes.append(f"Jupiter cross-check unavailable ({d.jupiter.error}).")

    if deep:
        coin = None
        if info and info.coingecko_coin_id:
            coin, _ = cg.coin_by_id(info.coingecko_coin_id)
        if coin is None:
            coin, _ = cg.coin_by_contract(mint)
        d.coin = coin
        if coin:
            d.categories = [c for c in (coin.get("categories") or []) if c]
            cats = categories_cache
            if cats is None:
                cats, _ = cg.categories()
            by_name = {c.get("name", ""): c for c in cats if isinstance(c, dict)}
            # Prefer a specific Solana category (e.g. "Solana Meme") over
            # the generic "Solana Ecosystem" bucket, then any Solana
            # category, then the coin's first category.
            def _cat_rank(n: str) -> int:
                low = n.lower()
                if "solana" in low and low != "solana ecosystem":
                    return 0
                if "solana" in low:
                    return 1
                return 2

            ordered = sorted(d.categories, key=_cat_rank)
            for name in ordered:
                row = by_name.get(name)
                if row is not None:
                    try:
                        d.category_change_24h = float(row.get("market_cap_change_24h"))
                    except (TypeError, ValueError):
                        d.category_change_24h = None
                    d.category_name = name
                    # Same-category comparables: top coins by market cap.
                    cat_id = row.get("id", "")
                    if cat_id:
                        markets, _ = cg.category_markets(cat_id, per_page=10)
                        self_id = (info.coingecko_coin_id if info else "") or coin.get("id", "")
                        d.comparables = [
                            m for m in markets
                            if m["id"] != self_id and m["market_cap"]
                        ][:5]
                    break
        trending = trending_cache
        if trending is None:
            trending, _ = cg.trending_search()
        coin_id = (info.coingecko_coin_id if info else "") or (coin or {}).get("id", "")
        if coin_id and isinstance(trending, dict):
            for entry in trending.get("coins", []) or []:
                item = entry.get("item", {}) if isinstance(entry, dict) else {}
                if item.get("id") == coin_id:
                    d.trending = True
                    break
    return d
