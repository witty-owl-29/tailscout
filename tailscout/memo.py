"""Due-diligence memo rendering (Markdown + JSON dict for the web API)."""

from __future__ import annotations

from typing import Optional

from .dossier import Dossier
from .scoring import ScoreReport, fmt_age, fmt_pct, fmt_usd

ATTRIBUTION = "Data by CoinGecko API"


LINK_LABELS = {
    "geckoterminal": "GeckoTerminal",
    "solscan": "Solscan",
    "jupiter": "Jupiter",
    "coingecko": "CoinGecko",
    "pool": "Main pool (GeckoTerminal)",
}


def token_links(d: Dossier) -> dict:
    links = {
        "geckoterminal": f"https://www.geckoterminal.com/solana/tokens/{d.mint}",
        "solscan": f"https://solscan.io/token/{d.mint}",
        "jupiter": f"https://jup.ag/swap/SOL-{d.mint}",
    }
    coin_id = ""
    if d.token and d.token.coingecko_coin_id:
        coin_id = d.token.coingecko_coin_id
    elif d.coin:
        coin_id = d.coin.get("id", "") or ""
    if coin_id:
        links["coingecko"] = f"https://www.coingecko.com/en/coins/{coin_id}"
    if d.main_pool:
        links["pool"] = f"https://www.geckoterminal.com/solana/pools/{d.main_pool.address}"
    return links


def memo_dict(d: Dossier, r: ScoreReport) -> dict:
    pool = d.main_pool
    return {
        "mint": d.mint,
        "name": d.name,
        "symbol": d.symbol,
        "price_usd": d.price_usd,
        "fdv_usd": (d.token.fdv_usd if d.token else (pool.fdv_usd if pool else None)),
        "market_cap_usd": (d.token.market_cap_usd if d.token else None),
        "total_reserve_usd": d.total_reserve_usd,
        "pool_count": len(d.pools),
        "main_pool_age_hours": d.pool_age_hours,
        "main_pool_dex": (pool.dex if pool else ""),
        "main_pool": None if pool is None else {
            "address": pool.address,
            "name": pool.name,
            "dex": pool.dex,
            "reserve_usd": pool.reserve_usd,
            "age_hours": d.pool_age_hours,
            "price_change": pool.price_change,
            "volume_usd": pool.volume_usd,
            "transactions": pool.transactions,
            "locked_liquidity_pct": pool.locked_liquidity_pct,
            "source": pool.source,
            "fetched_at": pool.fetched_at,
        },
        "score": r.total,
        "verdict": r.verdict,
        "confidence": r.confidence,
        "vetoes": r.vetoes,
        "flags": r.flags,
        "notes": d.notes,
        "subscores": [
            {
                "name": s.name,
                "weight": s.weight,
                "score": (round(s.score, 1) if s.score is not None else None),
                "partial": s.partial,
                "reasons": [
                    {"label": x.label, "detail": x.detail, "source": x.source}
                    for x in s.reasons
                ],
                "flags": s.flags,
            }
            for s in r.subscores
        ],
        "mint_check": None if d.mint_check is None else {
            "ok": d.mint_check.ok,
            "program": d.mint_check.program,
            "mint_authority": d.mint_check.mint_authority,
            "freeze_authority": d.mint_check.freeze_authority,
            "decimals": d.mint_check.decimals,
            "supply_ui": d.mint_check.supply_ui,
            "extensions": d.mint_check.extensions,
            "error": d.mint_check.error,
        },
        "holder_check": None if d.holder_check is None else {
            "ok": d.holder_check.ok,
            "method": d.holder_check.method,
            "top1_pct": d.holder_check.top1_pct,
            "top10_pct": d.holder_check.top10_pct,
            "amm_share_pct": d.holder_check.amm_share_pct,
            "error": d.holder_check.error,
        },
        "jupiter": None if d.jupiter is None else {
            "ok": d.jupiter.ok,
            "price_usd": d.jupiter.price_usd,
            "liquidity_usd": d.jupiter.liquidity_usd,
            "change_24h_pct": d.jupiter.change_24h_pct,
            "error": d.jupiter.error,
        },
        "categories": d.categories,
        "category_change_24h": d.category_change_24h,
        "comparables": d.comparables,
        "trending": d.trending,
        "links": token_links(d),
        "assembled_at": d.assembled_at,
        "fetched_at": d.assembled_at,
        "attribution": ATTRIBUTION,
    }


def render_memo(d: Dossier, r: ScoreReport) -> str:
    pool = d.main_pool
    lines: list[str] = []
    lines.append(f"# TailScout Due-Diligence Memo — {d.name} ({d.symbol})")
    lines.append("")
    lines.append(
        f"**Verdict: {r.verdict}** · Score {r.total if r.total is not None else 'n/a'}/100 · "
        f"Confidence {r.confidence:.0%} · {d.assembled_at} UTC"
    )
    lines.append("")
    lines.append(f"- Mint: `{d.mint}`")
    lines.append(f"- Price: {fmt_usd(d.price_usd)}")
    fdv = d.token.fdv_usd if d.token else (pool.fdv_usd if pool else None)
    lines.append(f"- FDV: {fmt_usd(fdv)} · Market cap: {fmt_usd(d.token.market_cap_usd if d.token else None)}")
    lines.append(
        f"- Liquidity: {fmt_usd(d.total_reserve_usd)} across {len(d.pools)} pool(s)"
        + (f" · main pool {pool.name} on {pool.dex}, age {fmt_age(d.pool_age_hours)}" if pool else "")
    )
    if d.categories:
        lines.append(f"- CoinGecko categories: {', '.join(d.categories)}")
    lines.append("")
    if r.vetoes:
        lines.append("## Hard vetoes")
        for v in r.vetoes:
            lines.append(f"- ⛔ {v}")
        lines.append("")
    lines.append("## Score breakdown")
    lines.append("")
    lines.append("| Dimension | Score | Weight |")
    lines.append("|---|---|---|")
    for s in r.subscores:
        val = f"{s.score:.0f}" if s.score is not None else "n/a"
        lines.append(f"| {s.name} | {val} | {s.weight}% |")
    lines.append("")
    lines.append("## Evidence")
    for s in r.subscores:
        val = f"{s.score:.0f}/100" if s.score is not None else "not scored"
        lines.append("")
        lines.append(f"### {s.name} — {val}")
        for reason in s.reasons:
            src = f" _({reason.source})_" if reason.source else ""
            lines.append(f"- **{reason.label}:** {reason.detail}{src}")
        for flag in s.flags:
            lines.append(f"- ⚠️ {flag}")
    if d.notes:
        lines.append("")
        lines.append("## Data gaps")
        for note in d.notes:
            lines.append(f"- {note}")
    lines.append("")
    lines.append("## Links")
    for key, url in token_links(d).items():
        lines.append(f"- [{LINK_LABELS.get(key, key)}]({url})")
    lines.append("")
    lines.append(f"_{ATTRIBUTION} · Generated by TailScout · Research tooling, not financial advice._")
    return "\n".join(lines) + "\n"
