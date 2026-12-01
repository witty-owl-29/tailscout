"""Regenerate tests/fixtures/parity_cases.json expected outputs from the
Python engine. The JS port (static/livecheck.js) is pinned to the same
numbers by tests/parity.mjs, so the two engines cannot drift silently.

Usage: python3 tests/gen_parity.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tailscout.coingecko import Pool, TokenInfo
from tailscout.dossier import Dossier
from tailscout.jupiter import JupiterPrice
from tailscout.scoring import score_dossier
from tailscout.solana_rpc import HolderCheck, MintCheck

SRC = "CoinGecko API"


def pool(reserve, price, age_h, pc=None, vol24=None, tx=None, locked=None):
    return {
        "reserve_usd": reserve, "base_price_usd": price, "age_hours": age_h,
        "price_change": pc or {"h1": 1.0, "h6": 2.0, "h24": 5.0},
        "volume_usd": {"h24": vol24 if vol24 is not None else reserve * 0.5},
        "transactions": {"h24": tx or {"buys": 500, "sells": 450, "buyers": 300, "sellers": 280}},
        "locked_liquidity_pct": locked, "source": SRC,
    }


CASES = [
    {
        "name": "mature-clean",
        "dossier": {
            "token": {"price_usd": 0.0000022, "fdv_usd": 194_000_000, "market_cap_usd": 194_000_000,
                      "total_reserve_usd": 1_390_000, "total_supply": 88_000_000_000, "source": SRC},
            "pools": [pool(201_000, 0.0000022, 5150, pc={"h1": 1.1, "h6": 0.5, "h24": 6.3},
                           vol24=257_000, tx={"buys": 5160, "sells": 5880, "buyers": 1699, "sellers": 1845}, locked=0)],
            "mint_check": {"ok": True, "program": "spl-token", "mint_authority": None,
                           "freeze_authority": None, "extensions": [], "supply_ui": 88_000_000_000},
            "holder_check": {"ok": True, "method": "largest-accounts", "top1_pct": 4.2, "top10_pct": 28.5, "amm_share_pct": 12.0},
            "jupiter": {"ok": True, "price_usd": 0.00000221, "liquidity_usd": 5_580_000},
            "category_change_24h": 2.4, "category_name": "Meme", "trending": False,
        },
    },
    {
        "name": "fresh-launch",
        "dossier": {
            "token": {"price_usd": 0.0000247, "fdv_usd": 25_000, "market_cap_usd": None,
                      "total_reserve_usd": 17_151, "total_supply": 1_000_000_000, "source": SRC},
            "pools": [pool(17_151, 0.0000247, 0.15, pc={"h1": 41.1, "h6": 41.1, "h24": 41.1},
                           vol24=40_218, tx={"buys": 949, "sells": 157, "buyers": 899, "sellers": 88}, locked=0)],
            "mint_check": {"ok": True, "program": "token-2022", "mint_authority": None,
                           "freeze_authority": None, "extensions": ["metadataPointer", "tokenMetadata"],
                           "supply_ui": 1_000_000_000},
            "holder_check": {"ok": False, "method": "unavailable"},
            "jupiter": {"ok": True, "price_usd": 0.0000276, "liquidity_usd": 18_420},
            "category_change_24h": None, "category_name": "", "trending": False,
        },
    },
    {
        "name": "rug-setup",
        "dossier": {
            "token": {"price_usd": 0.001, "fdv_usd": 900_000, "market_cap_usd": None,
                      "total_reserve_usd": 9_000, "total_supply": 900_000_000, "source": SRC},
            "pools": [pool(9_000, 0.001, 30)],
            "mint_check": {"ok": True, "program": "spl-token", "mint_authority": "Auth1111111111111111111111111111111111111",
                           "freeze_authority": "Frz11111111111111111111111111111111111111",
                           "extensions": [], "supply_ui": 900_000_000},
            "holder_check": {"ok": True, "method": "largest-accounts", "top1_pct": 35.0, "top10_pct": 70.0, "amm_share_pct": 0.0},
            "jupiter": {"ok": True, "price_usd": 0.001, "liquidity_usd": 9_500},
            "category_change_24h": None, "category_name": "", "trending": False,
        },
    },
    {
        "name": "thin-liquidity",
        "dossier": {
            "token": {"price_usd": 0.0005, "fdv_usd": 50_000, "market_cap_usd": None,
                      "total_reserve_usd": 1_500, "total_supply": 100_000_000, "source": SRC},
            "pools": [pool(1_500, 0.0005, 200)],
            "mint_check": {"ok": True, "program": "spl-token", "mint_authority": None,
                           "freeze_authority": None, "extensions": [], "supply_ui": 100_000_000},
            "holder_check": {"ok": False, "method": "unavailable"},
            "jupiter": {"ok": True, "price_usd": 0.0005, "liquidity_usd": 1_600},
            "category_change_24h": None, "category_name": "", "trending": False,
        },
    },
    {
        "name": "whale-dominated",
        "dossier": {
            "token": {"price_usd": 0.02, "fdv_usd": 20_000_000, "market_cap_usd": 18_000_000,
                      "total_reserve_usd": 220_000, "total_supply": 1_000_000_000, "source": SRC},
            "pools": [pool(220_000, 0.02, 900, pc={"h1": 0.5, "h6": 1.5, "h24": 8.0}, locked=85)],
            "mint_check": {"ok": True, "program": "spl-token", "mint_authority": None,
                           "freeze_authority": None, "extensions": [], "supply_ui": 1_000_000_000},
            "holder_check": {"ok": True, "method": "largest-accounts", "top1_pct": 55.0, "top10_pct": 80.0, "amm_share_pct": 5.0},
            "jupiter": {"ok": True, "price_usd": 0.0201, "liquidity_usd": 240_000},
            "category_change_24h": 1.0, "category_name": "AI", "trending": True,
        },
    },
    {
        "name": "parabolic",
        "dossier": {
            "token": {"price_usd": 0.004, "fdv_usd": 4_000_000, "market_cap_usd": None,
                      "total_reserve_usd": 80_000, "total_supply": 1_000_000_000, "source": SRC},
            "pools": [pool(80_000, 0.004, 100, pc={"h1": -12.0, "h6": 60.0, "h24": 450.0},
                           vol24=900_000, tx={"buys": 4000, "sells": 900, "buyers": 2500, "sellers": 600})],
            "mint_check": {"ok": True, "program": "spl-token", "mint_authority": None,
                           "freeze_authority": None, "extensions": [], "supply_ui": 1_000_000_000},
            "holder_check": {"ok": True, "method": "largest-accounts", "top1_pct": 8.0, "top10_pct": 40.0, "amm_share_pct": 20.0},
            "jupiter": {"ok": True, "price_usd": 0.0041, "liquidity_usd": 85_000},
            "category_change_24h": -4.5, "category_name": "Meme", "trending": True,
        },
    },
    {
        "name": "jupiter-missing",
        "dossier": {
            "token": {"price_usd": 0.1, "fdv_usd": 10_000_000, "market_cap_usd": 9_000_000,
                      "total_reserve_usd": 120_000, "total_supply": 100_000_000, "source": SRC},
            "pools": [pool(120_000, 0.1, 400, locked=60)],
            "mint_check": {"ok": True, "program": "spl-token", "mint_authority": None,
                           "freeze_authority": None, "extensions": [], "supply_ui": 100_000_000},
            "holder_check": {"ok": True, "method": "largest-accounts", "top1_pct": 6.0, "top10_pct": 25.0, "amm_share_pct": 15.0},
            "jupiter": {"ok": False},
            "category_change_24h": None, "category_name": "", "trending": False,
        },
    },
    {
        "name": "no-data",
        "dossier": {
            "token": {"price_usd": None, "fdv_usd": None, "market_cap_usd": None,
                      "total_reserve_usd": None, "total_supply": None, "source": SRC},
            "pools": [],
            "mint_check": {"ok": False},
            "holder_check": {"ok": False, "method": "unavailable"},
            "jupiter": None,
            "category_change_24h": None, "category_name": "", "trending": False,
        },
    },
]


def build_dossier(spec: dict) -> Dossier:
    d = Dossier(mint="CaseMint111111111111111111111111111111111")
    tok = spec.get("token") or {}
    d.token = TokenInfo(
        address=d.mint, name="Case", symbol="CASE",
        price_usd=tok.get("price_usd"), fdv_usd=tok.get("fdv_usd"),
        market_cap_usd=tok.get("market_cap_usd"),
        total_reserve_usd=tok.get("total_reserve_usd"),
        total_supply=tok.get("total_supply"),
        volume_usd=tok.get("volume_usd") or {},
        source=tok.get("source", SRC),
    )
    now = datetime.now(timezone.utc)
    pools = []
    for p in spec.get("pools", []):
        created = now - timedelta(hours=p.get("age_hours") or 0)
        pools.append(Pool(
            address="PoolCase111111111111111111111111111111111",
            name="CASE / SOL", dex="raydium",
            base_token=d.mint, quote_token="So11111111111111111111111111111111111111112",
            base_price_usd=p.get("base_price_usd"), reserve_usd=p.get("reserve_usd"),
            pool_created_at=created.strftime("%Y-%m-%dT%H:%M:%SZ"),
            price_change=p.get("price_change") or {},
            volume_usd=p.get("volume_usd") or {},
            transactions=p.get("transactions") or {},
            locked_liquidity_pct=p.get("locked_liquidity_pct"),
            source=p.get("source", SRC),
        ))
    d.pools = pools
    d.main_pool = pools[0] if pools else None
    mc = spec.get("mint_check") or {}
    d.mint_check = MintCheck(
        address=d.mint, ok=bool(mc.get("ok")), program=mc.get("program", ""),
        mint_authority=mc.get("mint_authority"), freeze_authority=mc.get("freeze_authority"),
        extensions=mc.get("extensions") or [], supply_ui=mc.get("supply_ui"),
    )
    hc = spec.get("holder_check") or {}
    d.holder_check = HolderCheck(
        address=d.mint, ok=bool(hc.get("ok")), method=hc.get("method", ""),
        top1_pct=hc.get("top1_pct"), top10_pct=hc.get("top10_pct"),
        amm_share_pct=hc.get("amm_share_pct"),
    )
    jup = spec.get("jupiter")
    d.jupiter = None if jup is None else JupiterPrice(
        address=d.mint, ok=bool(jup.get("ok")),
        price_usd=jup.get("price_usd"), liquidity_usd=jup.get("liquidity_usd"),
    )
    d.category_change_24h = spec.get("category_change_24h")
    d.category_name = spec.get("category_name", "")
    d.trending = bool(spec.get("trending"))
    return d


def main() -> None:
    out = []
    for case in CASES:
        report = score_dossier(build_dossier(case["dossier"]))
        out.append({
            "name": case["name"],
            "dossier": case["dossier"],
            "expected": {
                "total": report.total,
                "verdict": report.verdict,
                "confidence": report.confidence,
                "vetoes": len(report.vetoes),
                "subscores": {
                    s.name: (round(s.score, 1) if s.score is not None else None)
                    for s in report.subscores
                },
            },
        })
        print(case["name"], report.total, report.verdict, report.confidence)
    path = Path(__file__).parent / "fixtures" / "parity_cases.json"
    path.write_text(json.dumps(out, indent=2) + "\n")
    print("wrote", path)


if __name__ == "__main__":
    main()
