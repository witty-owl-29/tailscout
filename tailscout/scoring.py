"""Transparent scoring engine.

Every sub-score is computed from cited figures only. Each reason carries
the value and the source it came from, so a memo can show its work.
Hard vetoes cap the verdict regardless of the numeric score. When data
is missing, the sub-score says so and confidence drops — nothing is
invented. Full methodology: docs/SCORING.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .dossier import Dossier


def fmt_usd(v: Optional[float]) -> str:
    if v is None:
        return "n/a"
    if abs(v) >= 1_000_000_000:
        return f"${v / 1_000_000_000:.2f}B"
    if abs(v) >= 1_000_000:
        return f"${v / 1_000_000:.2f}M"
    if abs(v) >= 1_000:
        return f"${v:,.0f}"
    if abs(v) >= 0.01:
        return f"${v:.4f}".rstrip("0").rstrip(".")
    if v == 0:
        return "$0"
    # Sub-cent prices: keep the first 4 non-zero digits, no scientific notation.
    text = f"{v:.12f}"
    digits = text.split(".")[1]
    sig = 0
    cut = len(digits)
    for i, ch in enumerate(digits):
        if ch != "0":
            sig += 1
            if sig == 4:
                cut = i + 1
                break
    return "$" + text[: 2 + cut].rstrip("0").rstrip(".")


def fmt_pct(v: Optional[float], digits: int = 1) -> str:
    if v is None:
        return "n/a"
    sign = "+" if v > 0 else ""
    return f"{sign}{v:.{digits}f}%"


def fmt_age(hours: Optional[float]) -> str:
    if hours is None:
        return "n/a"
    if hours < 1:
        return f"{int(hours * 60)}m"
    if hours < 48:
        return f"{hours:.1f}h"
    return f"{hours / 24:.1f}d"


@dataclass
class Reason:
    label: str
    detail: str
    source: str = ""


@dataclass
class SubScore:
    name: str
    weight: int
    score: Optional[float]  # None = not enough data
    reasons: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    partial: bool = False   # scored from proxies; counts half toward confidence


@dataclass
class ScoreReport:
    total: Optional[float]
    verdict: str
    confidence: float  # 0..1 share of weight backed by live data
    subscores: list = field(default_factory=list)
    vetoes: list = field(default_factory=list)
    flags: list = field(default_factory=list)


def _clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def _interp(x: float, points: list[tuple[float, float]]) -> float:
    """Piecewise-linear interpolation over sorted (x, y) points."""
    if x <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x <= x1:
            if x1 == x0:
                return y1
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return points[-1][1]


# --------------------------------------------------------------------------
# Sub-scores
# --------------------------------------------------------------------------

def score_liquidity(d: Dossier) -> SubScore:
    s = SubScore("Liquidity health", 25, None)
    reserve = d.total_reserve_usd
    pool = d.main_pool
    if reserve is None and pool is None:
        s.flags.append("No liquidity data available.")
        return s
    if reserve is None:
        reserve = pool.reserve_usd if pool else None
    if reserve is None:
        s.flags.append("Pool reserve not reported yet (very new pool).")
        return s
    base = _interp(reserve, [
        (0, 5), (2_000, 18), (5_000, 32), (10_000, 45), (25_000, 60),
        (50_000, 72), (100_000, 83), (250_000, 92), (1_000_000, 97),
    ])
    src = (d.token.source if d.token else (pool.source if pool else "CoinGecko API"))
    s.reasons.append(Reason(
        "Total liquidity reserve",
        f"{fmt_usd(reserve)} across {len(d.pools)} pool(s)",
        src,
    ))
    score = base
    # Young pools can lose liquidity in seconds; discount the reserve's
    # evidentiary weight until the market has survived a while.
    age = d.pool_age_hours
    if age is not None and age < 24:
        factor = 0.5 if age < 1 else (0.75 if age < 6 else 0.9)
        discounted = _interp(reserve * factor, [
            (0, 5), (2_000, 18), (5_000, 32), (10_000, 45), (25_000, 60),
            (50_000, 72), (100_000, 83), (250_000, 92), (1_000_000, 97),
        ])
        score = min(score, discounted + 12)
        s.reasons.append(Reason(
            "Pool-age discount",
            f"main pool is {fmt_age(age)} old; reserve counted at {factor:.0%} weight",
            pool.source if pool else src))
    # Locked liquidity (main pool, when the API reports it). The unlock
    # penalty only bites on thin markets; deep markets don't need locks.
    if pool is not None and pool.locked_liquidity_pct is not None:
        locked = pool.locked_liquidity_pct
        if locked >= 80:
            score += 8
        elif locked >= 50:
            score += 4
        elif locked < 10 and reserve < 100_000:
            score -= 6
        s.reasons.append(Reason(
            "Locked liquidity (main pool)", fmt_pct(locked, 0), pool.source))
    # Turnover health: 24h volume vs reserve
    vol24 = None
    if pool is not None:
        vol24 = pool.volume_usd.get("h24")
    if vol24 is None and d.token is not None:
        vol24 = d.token.volume_usd.get("h24")
    if vol24 is not None and reserve > 0:
        turnover = vol24 / reserve
        if 0.3 <= turnover <= 3:
            score += 6
        elif turnover > 8:
            score -= 10
            s.flags.append("Volume is >8x liquidity in 24h — churn/wash-trading pattern.")
        elif turnover < 0.05:
            score -= 6
            s.flags.append("Almost no trading in 24h relative to liquidity — dormant market.")
        s.reasons.append(Reason(
            "24h turnover", f"{turnover:.2f}x reserve (vol {fmt_usd(vol24)})", src))
    # Jupiter liquidity agreement
    if d.jupiter is not None:
        if d.jupiter.ok and d.jupiter.liquidity_usd:
            ratio = d.jupiter.liquidity_usd / reserve if reserve else 0
            if 0.5 <= ratio <= 2.5:
                score += 3
            s.reasons.append(Reason(
                "Jupiter routable liquidity", fmt_usd(d.jupiter.liquidity_usd),
                "Jupiter price API"))
        elif not d.jupiter.ok:
            score -= 5
            s.flags.append("Jupiter cannot route this token — exits may be hard.")
    s.score = _clamp(score)
    return s


def score_momentum(d: Dossier) -> SubScore:
    s = SubScore("Momentum quality", 20, None)
    pool = d.main_pool
    if pool is None:
        s.flags.append("No pool price history available.")
        return s
    pc = pool.price_change
    chg24, chg6, chg1 = pc.get("h24"), pc.get("h6"), pc.get("h1")
    if chg24 is None and chg1 is None:
        s.flags.append("Price-change windows not reported yet.")
        return s
    age = d.pool_age_hours
    # Windows longer than the pool's life repeat the launch move; only
    # trust a window the pool has actually lived through.
    if age is not None:
        if age < 1:
            chg6 = chg24 = None
        elif age < 6:
            chg24 = None
    headline = chg24 if chg24 is not None else (chg6 if chg6 is not None else (chg1 or 0))
    score = _interp(headline, [
        (-80, 15), (-50, 25), (-30, 35), (-10, 45), (0, 52), (20, 66),
        (50, 74), (100, 72), (200, 60), (400, 45), (1000, 32),
    ])
    s.reasons.append(Reason(
        "Price change", f"1h {fmt_pct(chg1)} · 6h {fmt_pct(chg6)} · 24h {fmt_pct(chg24)}",
        pool.source))
    if chg24 is not None and chg24 > 300:
        s.flags.append("Parabolic 24h move (>+300%) — late-stage pump risk.")
    if age is not None and age < 1:
        score = min(score, 55)
        s.flags.append(
            "Launch-window momentum: the pool is under 1h old, so price "
            "windows repeat the launch move; momentum capped.")
    # Trend coherence / rollover (only across windows the pool lived through)
    if None not in (chg1, chg6, chg24):
        if chg1 > 0 and chg6 > 0 and chg24 > 0:
            score += 8
            s.reasons.append(Reason("Trend coherence", "1h/6h/24h all positive", pool.source))
        elif chg24 > 20 and chg1 < -8:
            score -= 10
            s.flags.append("Rollover: 24h up but 1h falling sharply.")
    tx24 = pool.transactions.get("h24", {})
    buys, sells = tx24.get("buys"), tx24.get("sells")
    buyers, sellers = tx24.get("buyers"), tx24.get("sellers")
    if buys is not None and sells is not None and (buys + sells) > 0:
        ratio = buys / (buys + sells)
        if 0.45 <= ratio <= 0.65:
            score += 6
        elif ratio > 0.75:
            score -= 4
            s.flags.append("One-sided buying (>75% of trades) — mania profile.")
        elif ratio < 0.35:
            score -= 8
            s.flags.append("Sellers dominate (<35% buys) — distribution profile.")
        s.reasons.append(Reason(
            "Buy/sell balance (24h)", f"{buys} buys / {sells} sells ({ratio * 100:.0f}% buys)",
            pool.source))
    if buyers is not None:
        if buyers >= 100:
            score += 4
        elif buyers < 10:
            score -= 6
            s.flags.append(f"Only {buyers} unique buyers in 24h — thin real demand.")
        s.reasons.append(Reason(
            "Unique traders (24h)", f"{buyers} buyers / {sellers if sellers is not None else 'n/a'} sellers",
            pool.source))
    s.score = _clamp(score)
    return s


def score_authority(d: Dossier) -> SubScore:
    s = SubScore("Authority & supply safety", 25, None)
    mc = d.mint_check
    if mc is None or not mc.ok:
        s.flags.append("Mint/freeze authority could not be verified on-chain.")
        return s
    score = 30.0
    if mc.mint_authority is None:
        score += 35
        s.reasons.append(Reason("Mint authority", "renounced (supply cannot be inflated)", "Solana RPC"))
    else:
        s.reasons.append(Reason("Mint authority", f"ACTIVE ({mc.mint_authority[:8]}…) — supply can be inflated", "Solana RPC"))
        s.flags.append("Mint authority is live: new supply can be created at any time.")
    if mc.freeze_authority is None:
        score += 20
        s.reasons.append(Reason("Freeze authority", "none (holders cannot be frozen)", "Solana RPC"))
    else:
        score -= 10
        s.reasons.append(Reason("Freeze authority", f"ACTIVE ({mc.freeze_authority[:8]}…) — holder accounts can be frozen", "Solana RPC"))
        s.flags.append("Freeze authority is live: the issuer can freeze holder accounts.")
    s.reasons.append(Reason("Token program", mc.program, "Solana RPC"))
    # Only extensions that change holder economics are penalized; metadata
    # pointers are benign and merely listed.
    risky = {
        "permanentDelegate": 25, "transferHook": 12, "transferFeeConfig": 8,
        "nonTransferable": 6, "defaultAccountState": 6, "confidentialTransferMint": 4,
    }
    for ext in mc.extensions:
        pen = risky.get(ext, 0)
        if pen:
            score -= pen
            s.flags.append(f"Token-2022 extension present: {ext} (−{pen}).")
    if mc.extensions:
        s.reasons.append(Reason("Token-2022 extensions", ", ".join(mc.extensions), "Solana RPC"))
    # Dilution: FDV vs market cap
    tok = d.token
    if tok and tok.fdv_usd and tok.market_cap_usd and tok.market_cap_usd > 0:
        ratio = tok.fdv_usd / tok.market_cap_usd
        if ratio > 5:
            score -= 8
            s.flags.append(f"FDV is {ratio:.1f}x market cap — heavy future dilution overhang.")
        s.reasons.append(Reason(
            "FDV / market cap", f"{fmt_usd(tok.fdv_usd)} / {fmt_usd(tok.market_cap_usd)}", tok.source))
    elif tok and tok.fdv_usd:
        s.reasons.append(Reason(
            "Valuation basis", f"FDV {fmt_usd(tok.fdv_usd)} (no circulating market cap reported)",
            tok.source))
    # Supply cross-check: CoinGecko vs chain
    if tok and tok.total_supply and mc.supply_ui:
        diff = abs(tok.total_supply - mc.supply_ui) / mc.supply_ui
        if diff > 0.01:
            score -= 5
            s.flags.append("CoinGecko supply disagrees with on-chain supply by >1%.")
        else:
            s.reasons.append(Reason("Supply cross-check", "CoinGecko supply matches on-chain supply", "CoinGecko API + Solana RPC"))
    s.score = _clamp(score)
    return s


def score_distribution(d: Dossier) -> SubScore:
    s = SubScore("Distribution breadth", 15, None)
    hc = d.holder_check
    if hc is not None and hc.ok and hc.top10_pct is not None:
        score = _interp(hc.top10_pct, [
            (5, 95), (20, 88), (35, 74), (50, 57), (65, 40), (80, 25), (95, 12),
        ])
        s.reasons.append(Reason(
            "Top-10 holder share", f"{hc.top10_pct:.1f}% of supply (excl. AMM vaults)",
            f"Solana RPC ({hc.method})"))
        if hc.top1_pct is not None:
            s.reasons.append(Reason(
                "Largest holder", f"{hc.top1_pct:.1f}% of supply", f"Solana RPC ({hc.method})"))
            if hc.top1_pct > 25:
                score -= 10
                s.flags.append(f"Single holder controls {hc.top1_pct:.0f}% of supply.")
        if hc.amm_share_pct:
            s.reasons.append(Reason(
                "Supply in AMM vaults (sample)", f"{hc.amm_share_pct:.1f}%", f"Solana RPC ({hc.method})"))
            if hc.amm_share_pct >= 10:
                score += 5
        s.score = _clamp(score)
        return s
    # Proxy path: activity breadth from pool transactions.
    pool = d.main_pool
    if pool is None:
        s.flags.append("No holder or activity data available.")
        return s
    tx24 = pool.transactions.get("h24", {})
    buyers, sellers = tx24.get("buyers"), tx24.get("sellers")
    if buyers is None:
        s.flags.append("Holder data unavailable and no activity breadth reported.")
        return s
    s.partial = True
    score = _interp(float(buyers), [
        (0, 22), (10, 34), (50, 48), (200, 58), (500, 64), (2000, 65),
    ])
    # Breadth accumulated in a launch window is mostly snipers/bots;
    # cap the proxy until the market has lived a while.
    age = d.pool_age_hours
    cap = 65.0
    if age is not None and age < 1:
        cap = 45.0
    elif age is not None and age < 6:
        cap = 55.0
    score = min(score, cap)
    s.reasons.append(Reason(
        "Unique buyers (24h, proxy)", f"{buyers} buyers / {sellers if sellers is not None else 'n/a'} sellers",
        pool.source))
    s.flags.append(
        "Holder concentration could not be verified on this RPC; "
        "distribution scored from trading breadth (capped). "
        "Set HELIUS_API_KEY or a full RPC for exact holder analysis.")
    if sellers is not None and buyers > 0:
        balance = sellers / buyers
        if balance > 1.5:
            score -= 6
            s.flags.append("More unique sellers than buyers — net distribution.")
    s.score = _clamp(score, 0, cap)
    return s


def score_context(d: Dossier) -> SubScore:
    s = SubScore("Market context & price integrity", 15, None)
    price = d.price_usd
    score = 50.0
    have_signal = False
    if d.jupiter is not None and d.jupiter.ok and price:
        dev = abs(d.jupiter.price_usd - price) / price * 100.0
        score = _interp(dev, [(0, 92), (2, 85), (5, 72), (10, 55), (20, 35), (40, 15)])
        have_signal = True
        s.reasons.append(Reason(
            "Price cross-check (Jupiter vs CoinGecko)",
            f"deviation {dev:.2f}% (Jupiter {fmt_usd(d.jupiter.price_usd)})",
            "Jupiter price API"))
        if len(d.pools) <= 1:
            s.reasons.append(Reason(
                "Cross-check depth", "single-pool token: Jupiter routes through the same market",
                "TailScout"))
        if dev > 10:
            s.flags.append(f"Jupiter price deviates {dev:.1f}% from CoinGecko — price may be stale or manipulated.")
    elif d.jupiter is not None and not d.jupiter.ok:
        score = 40.0
        have_signal = True
        s.flags.append("No Jupiter route/price — market price is single-sourced.")
    if d.category_change_24h is not None:
        have_signal = True
        if d.category_change_24h > 0:
            score += 5
        elif d.category_change_24h < -3:
            score -= 5
        s.reasons.append(Reason(
            "Category momentum", f"{d.category_name} {fmt_pct(d.category_change_24h)} (24h)",
            "CoinGecko API categories"))
    if d.trending:
        have_signal = True
        score += 4
        s.reasons.append(Reason("Trending", "in CoinGecko trending searches", "CoinGecko API"))
    if d.comparables:
        have_signal = True
        top = d.comparables[:3]
        s.reasons.append(Reason(
            "Same-category comparables",
            " · ".join(f"{c['symbol']} {fmt_pct(c['price_change_24h'])}" for c in top) + " (24h)",
            f"CoinGecko API categories ({d.category_name})"))
        changes = sorted(
            c["price_change_24h"] for c in d.comparables
            if c["price_change_24h"] is not None
        )
        token_chg = d.main_pool.price_change.get("h24") if d.main_pool else None
        if changes and token_chg is not None:
            median = changes[len(changes) // 2]
            s.reasons.append(Reason(
                "Relative strength",
                f"{fmt_pct(token_chg)} vs category median {fmt_pct(median)} (24h)",
                "CoinGecko API categories"))
    age = d.pool_age_hours
    if age is not None:
        have_signal = True
        if age < 1:
            score -= 8
            s.flags.append("Main pool is under 1 hour old — unproven market.")
        elif age < 6:
            score -= 4
        elif age > 24 * 7:
            score += 4
        s.reasons.append(Reason("Main pool age", fmt_age(age), (d.main_pool.source if d.main_pool else "")))
    if not have_signal:
        s.flags.append("No context signals available.")
        return s
    s.score = _clamp(score)
    return s


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------

def score_dossier(d: Dossier) -> ScoreReport:
    subs = [
        score_liquidity(d),
        score_momentum(d),
        score_authority(d),
        score_distribution(d),
        score_context(d),
    ]
    total_weight = sum(s.weight for s in subs)
    scored = [s for s in subs if s.score is not None]
    if not scored:
        return ScoreReport(None, "Insufficient data", 0.0, subs, [], ["No sub-score could be computed."])
    weighted = sum(s.score * s.weight for s in scored) / sum(s.weight for s in scored)
    backed = sum(s.weight * (0.5 if s.partial else 1.0) for s in scored)
    confidence = backed / total_weight

    vetoes: list[str] = []
    cap_rank = 3  # 3=constructive allowed, 2=mixed, 1=caution, 0=avoid
    reserve = d.total_reserve_usd or 0
    age = d.pool_age_hours
    if age is not None and age < 1:
        vetoes.append("Main pool is under 1 hour old — verdict capped at Watch (mixed) until the market proves itself.")
        cap_rank = min(cap_rank, 2)
    mc = d.mint_check
    if reserve and reserve < 2_000:
        vetoes.append(f"Liquidity reserve {fmt_usd(reserve)} is below $2,000 — effectively untradeable.")
        cap_rank = 0
    if mc and mc.ok and mc.mint_authority is not None and reserve < 25_000:
        vetoes.append("Mint authority is live while liquidity is thin (<$25k) — classic rug setup.")
        cap_rank = 0
    if mc and mc.ok and mc.freeze_authority is not None:
        vetoes.append("Freeze authority is live — verdict capped at Caution.")
        cap_rank = min(cap_rank, 1)
    hc = d.holder_check
    if hc and hc.ok and hc.top1_pct is not None and hc.top1_pct > 40:
        vetoes.append(f"One holder controls {hc.top1_pct:.0f}% of supply — verdict capped at Caution.")
        cap_rank = min(cap_rank, 1)
    price = d.price_usd
    if d.jupiter and d.jupiter.ok and price:
        dev = abs(d.jupiter.price_usd - price) / price * 100.0
        if dev > 20:
            vetoes.append(f"Jupiter/CoinGecko price deviation {dev:.0f}% — verdict capped at Caution.")
            cap_rank = min(cap_rank, 1)

    if weighted >= 70:
        verdict, rank = "Watch — constructive", 3
    elif weighted >= 50:
        verdict, rank = "Watch — mixed", 2
    elif weighted >= 35:
        verdict, rank = "Caution", 1
    else:
        verdict, rank = "Avoid", 0
    if rank > cap_rank:
        verdict = {3: "Watch — constructive", 2: "Watch — mixed", 1: "Caution", 0: "Avoid"}[cap_rank]
        if cap_rank == 0:
            verdict = "Avoid"
    flags: list[str] = []
    for s in subs:
        flags.extend(s.flags)
    return ScoreReport(
        total=round(weighted, 1), verdict=verdict, confidence=round(confidence, 2),
        subscores=subs, vetoes=vetoes, flags=flags,
    )
