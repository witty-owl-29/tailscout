"""Scout pipeline: screen new + trending Solana pools, DD the best, brief.

A scout run:
  1. Pulls new pools (2 pages) and trending pools from CoinGecko.
  2. Normalizes candidates (the non-quote side of each pool), dedupes.
  3. Pre-filters on reserve/volume, then runs full due diligence
     (CoinGecko + Solana RPC + Jupiter) on the strongest candidates.
  4. Ranks by score, separates vetoed tokens with their reasons, and
     stores a snapshot so the next run can report what changed.
"""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass, field
from typing import Optional

from .coingecko import KNOWN_QUOTES, CoinGeckoClient, Pool
from .dossier import Dossier, assemble_dossier
from .http_client import utcnow_iso
from .jupiter import JupiterClient
from .memo import memo_dict
from .scoring import ScoreReport, fmt_pct, fmt_usd, score_dossier
from .solana_rpc import SolanaRpc


@dataclass
class ScoutEntry:
    mint: str
    dossier: Dossier
    report: ScoreReport
    pool: Optional[Pool] = None


@dataclass
class ScoutRun:
    started_at: str
    finished_at: str = ""
    candidates_seen: int = 0
    entries: list = field(default_factory=list)   # list[ScoutEntry], score desc
    vetoed: list = field(default_factory=list)   # list[ScoutEntry] with Avoid verdict
    sources: list = field(default_factory=list)
    mode: str = ""

    def to_dict(self) -> dict:
        def brief(e: ScoutEntry) -> dict:
            d, r = e.dossier, e.report
            return {
                "mint": e.mint,
                "name": d.name,
                "symbol": d.symbol,
                "price_usd": d.price_usd,
                "reserve_usd": d.total_reserve_usd,
                "fdv_usd": (d.token.fdv_usd if d.token else None),
                "pool_age_hours": d.pool_age_hours,
                "dex": (e.pool.dex if e.pool else ""),
                "price_change_24h": (e.pool.price_change.get("h24") if e.pool else None),
                "score": r.total,
                "verdict": r.verdict,
                "confidence": r.confidence,
                "vetoes": r.vetoes,
                "top_flags": r.flags[:3],
                "memo": memo_dict(d, r),
            }

        return {
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "candidates_seen": self.candidates_seen,
            "mode": self.mode,
            "sources": self.sources,
            "entries": [brief(e) for e in self.entries],
            "vetoed": [brief(e) for e in self.vetoed],
            "attribution": "Data by CoinGecko API",
        }


class StateStore:
    """SQLite store: watchlist + score snapshots for change detection."""

    def __init__(self, path: str) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS watchlist (
                mint TEXT PRIMARY KEY, added_at TEXT, note TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                mint TEXT, ts TEXT, source TEXT, score REAL, verdict TEXT,
                reserve_usd REAL, price_usd REAL,
                mint_authority TEXT, freeze_authority TEXT);
            CREATE INDEX IF NOT EXISTS idx_snap_mint ON snapshots(mint, id);
            """
        )
        self._db.commit()

    # watchlist -----------------------------------------------------------
    def watch_add(self, mint: str, note: str = "") -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO watchlist (mint, added_at, note) VALUES (?, ?, ?)",
                (mint, utcnow_iso(), note),
            )
            self._db.commit()

    def watch_remove(self, mint: str) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM watchlist WHERE mint = ?", (mint,))
            self._db.commit()
            return cur.rowcount > 0

    def watch_list(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT mint, added_at, note FROM watchlist ORDER BY added_at"
            ).fetchall()
        return [{"mint": m, "added_at": a, "note": n} for m, a, n in rows]

    # snapshots -----------------------------------------------------------
    def save_snapshot(self, mint: str, source: str, d: Dossier, r: ScoreReport) -> None:
        mc = d.mint_check
        with self._lock:
            self._db.execute(
                "INSERT INTO snapshots (mint, ts, source, score, verdict, reserve_usd,"
                " price_usd, mint_authority, freeze_authority) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    mint, utcnow_iso(), source, r.total, r.verdict,
                    d.total_reserve_usd, d.price_usd,
                    (mc.mint_authority if mc else None),
                    (mc.freeze_authority if mc else None),
                ),
            )
            self._db.commit()

    def last_snapshot(self, mint: str, exclude_latest: bool = False) -> Optional[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT ts, source, score, verdict, reserve_usd, price_usd,"
                " mint_authority, freeze_authority FROM snapshots"
                " WHERE mint = ? ORDER BY id DESC LIMIT 2",
                (mint,),
            ).fetchall()
        idx = 1 if exclude_latest else 0
        if len(rows) <= idx:
            return None
        ts, source, score, verdict, reserve, price, ma, fa = rows[idx]
        return {
            "ts": ts, "source": source, "score": score, "verdict": verdict,
            "reserve_usd": reserve, "price_usd": price,
            "mint_authority": ma, "freeze_authority": fa,
        }


def _candidate_mint(pool: Pool) -> Optional[str]:
    base, quote = pool.base_token, pool.quote_token
    if not base:
        return None
    if base in KNOWN_QUOTES and quote and quote not in KNOWN_QUOTES:
        return quote
    if base in KNOWN_QUOTES and quote in KNOWN_QUOTES:
        return None
    return base


def run_scout(
    cg: CoinGeckoClient,
    rpc: SolanaRpc,
    jup: JupiterClient,
    store: StateStore,
    mode_label: str,
    deep_limit: int = 10,
    min_reserve: float = 2_500.0,
    progress=None,
) -> ScoutRun:
    run = ScoutRun(started_at=utcnow_iso(), mode=mode_label)
    pools: list[Pool] = []
    for page in (1, 2):
        batch, res = cg.new_pools(page)
        for pool in batch:
            pool.origin = "new"
        pools.extend(batch)
        if res.ok and res.url not in run.sources:
            run.sources.append("CoinGecko new pools")
    batch, res = cg.trending_pools(1)
    for pool in batch:
        pool.origin = "trending"
    pools.extend(batch)
    if res.ok:
        run.sources.append("CoinGecko trending pools")

    # Normalize + dedupe by candidate mint (keep the strongest pool), and
    # remember whether the candidate came from new pools, trending, or both.
    best: dict[str, Pool] = {}
    origin: dict[str, set] = {}
    for pool in pools:
        mint = _candidate_mint(pool)
        if not mint:
            continue
        origin.setdefault(mint, set()).add(pool.origin)
        cur = best.get(mint)
        strength = (pool.reserve_usd or 0) + (pool.volume_usd.get("h24") or 0)
        cur_strength = ((cur.reserve_usd or 0) + (cur.volume_usd.get("h24") or 0)) if cur else -1
        if strength > cur_strength:
            best[mint] = pool
    run.candidates_seen = len(best)

    # Pre-filter: known reserve below the floor is skipped; unknown reserve
    # (brand-new pools) survives to DD, which fills the figure in.
    def eligible(mint: str, pool: Pool) -> bool:
        reserve = pool.reserve_usd
        vol1 = pool.volume_usd.get("h1") or 0
        if reserve is not None and reserve < min_reserve:
            return False
        if vol1 <= 0 and (reserve or 0) < 10_000:
            return False
        return True

    def strength(mp) -> float:
        pool = mp[1]
        return (pool.reserve_usd or 0) + (pool.volume_usd.get("h24") or 0)

    new_side = sorted(
        ((m, p) for m, p in best.items() if "new" in origin[m] and eligible(m, p)),
        key=strength, reverse=True,
    )
    trend_side = sorted(
        ((m, p) for m, p in best.items() if "new" not in origin[m] and eligible(m, p)),
        key=strength, reverse=True,
    )
    # Split the DD budget: fresh launches are the long tail's front line,
    # trending pools are where established movers surface. Backfill either
    # side from the other when one runs dry.
    half = (deep_limit + 1) // 2
    shortlist = new_side[:half] + trend_side[: deep_limit - half]
    seen = {m for m, _ in shortlist}
    for cand in new_side[half:] + trend_side[deep_limit - half:]:
        if len(shortlist) >= deep_limit:
            break
        if cand[0] not in seen:
            shortlist.append(cand)
            seen.add(cand[0])

    cats, _ = cg.categories()
    trending, _ = cg.trending_search()
    for mint, pool in shortlist:
        if progress:
            progress(f"DD {mint[:8]}… ({pool.name or 'pool'})")
        dossier = assemble_dossier(
            cg, rpc, jup, mint, categories_cache=cats, trending_cache=trending, deep=True
        )
        report = score_dossier(dossier)
        entry = ScoutEntry(mint=mint, dossier=dossier, report=report, pool=dossier.main_pool or pool)
        store.save_snapshot(mint, "scout", dossier, report)
        if report.verdict == "Avoid":
            run.vetoed.append(entry)
        else:
            run.entries.append(entry)
    run.entries.sort(key=lambda e: (e.report.total or 0), reverse=True)
    run.vetoed.sort(key=lambda e: (e.report.total or 0), reverse=True)
    run.finished_at = utcnow_iso()
    return run


def primary_veto(vetoes: list, verdict: str) -> str:
    """The veto that best explains the verdict (Avoid causes first)."""
    if not vetoes:
        return ""
    if verdict == "Avoid":
        for v in vetoes:
            if "below $2,000" in v or "rug setup" in v:
                return v
    return vetoes[0]


def render_brief(run: ScoutRun, top_n: int = 6) -> str:
    lines: list[str] = []
    lines.append(f"# TailScout Brief — Solana Long-Tail Scout")
    lines.append("")
    lines.append(
        f"Run {run.started_at} → {run.finished_at} UTC · {run.candidates_seen} candidate "
        f"tokens screened · mode: {run.mode}"
    )
    lines.append("")
    lines.append("## Worth a look")
    if not run.entries:
        lines.append("")
        lines.append("_No candidate cleared the bar this run._")
    for e in run.entries[:top_n]:
        d, r = e.dossier, e.report
        chg = e.pool.price_change.get("h24") if e.pool else None
        lines.append("")
        lines.append(
            f"### {d.name} ({d.symbol}) — {r.verdict} · {r.total}/100"
        )
        lines.append(
            f"- Price {fmt_usd(d.price_usd)} ({fmt_pct(chg)} 24h) · Liquidity "
            f"{fmt_usd(d.total_reserve_usd)} · FDV {fmt_usd(d.token.fdv_usd if d.token else None)}"
        )
        top_reasons = []
        for s in r.subscores:
            if s.reasons:
                top_reasons.append(f"{s.name}: {s.reasons[0].detail}")
        for reason in top_reasons[:3]:
            lines.append(f"- {reason}")
        for flag in r.flags[:2]:
            lines.append(f"- ⚠️ {flag}")
        lines.append(f"- Mint: `{e.mint}`")
    if run.vetoed:
        lines.append("")
        lines.append("## Screened out (Avoid)")
        for e in run.vetoed[:8]:
            d, r = e.dossier, e.report
            why = primary_veto(r.vetoes, r.verdict) or (r.flags[0] if r.flags else "low score")
            lines.append(f"- **{d.name} ({d.symbol})** {r.total}/100 — {why}")
    lines.append("")
    lines.append("_Data by CoinGecko API · TailScout research tooling, not financial advice._")
    return "\n".join(lines) + "\n"


def detect_changes(store: StateStore, mint: str, d: Dossier, r: ScoreReport) -> list[str]:
    """Compare the just-saved snapshot with the previous one."""
    prev = store.last_snapshot(mint, exclude_latest=True)
    if not prev:
        return []
    alerts: list[str] = []
    mc = d.mint_check
    if mc and mc.ok:
        if prev["mint_authority"] is None and mc.mint_authority is not None:
            alerts.append("Mint authority appeared (was renounced) — supply can now be inflated.")
        if prev["freeze_authority"] is None and mc.freeze_authority is not None:
            alerts.append("Freeze authority appeared — holder accounts can now be frozen.")
    if prev["reserve_usd"] and d.total_reserve_usd:
        change = (d.total_reserve_usd - prev["reserve_usd"]) / prev["reserve_usd"] * 100
        if change <= -30:
            alerts.append(f"Liquidity fell {abs(change):.0f}% since {prev['ts']} (possible exit/drain).")
        elif change >= 100:
            alerts.append(f"Liquidity doubled (+{change:.0f}%) since {prev['ts']}.")
    if prev["score"] is not None and r.total is not None:
        delta = r.total - prev["score"]
        if delta <= -15:
            alerts.append(f"Score dropped {abs(delta):.0f} points ({prev['score']:.0f} → {r.total:.0f}).")
        elif delta >= 15:
            alerts.append(f"Score rose {delta:.0f} points ({prev['score']:.0f} → {r.total:.0f}).")
    if prev["verdict"] and prev["verdict"] != r.verdict:
        alerts.append(f"Verdict changed: {prev['verdict']} → {r.verdict}.")
    return alerts
