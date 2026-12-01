"""TailScout CLI.

  python3 -m tailscout scout [--limit N] [--json]
  python3 -m tailscout check <mint-address | ticker> [--json]
  python3 -m tailscout watch add <mint> [--note TEXT]
  python3 -m tailscout watch remove <mint>
  python3 -m tailscout watch list
  python3 -m tailscout watch run [--json]
  python3 -m tailscout brief [--limit N]     (scout + print brief, post webhook)
  python3 -m tailscout serve [--host H] [--port P]
"""

from __future__ import annotations

import argparse
import json
import re
import sys

from .coingecko import CoinGeckoClient
from .config import Config
from .dossier import assemble_dossier
from .http_client import HttpClient
from .jupiter import JupiterClient
from .memo import memo_dict, render_memo
from .scoring import score_dossier
from .scout import StateStore, detect_changes, render_brief, run_scout
from .solana_rpc import SolanaRpc

BASE58_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def build_clients(cfg: Config):
    http = HttpClient(cfg.cache_path, rpm=cfg.coingecko_rpm)
    return CoinGeckoClient(cfg, http), SolanaRpc(cfg, http), JupiterClient(cfg, http), http


def resolve_token(cg: CoinGeckoClient, query: str) -> tuple[str | None, str]:
    """Resolve a mint address or ticker/name to a Solana mint."""
    q = query.strip()
    if BASE58_RE.match(q):
        return q, "address"
    payload, res = cg.search(q)
    if not res.ok:
        return None, f"search failed: {res.error}"
    coins = payload.get("coins") or []
    if not coins:
        return None, f"no CoinGecko coin matches '{q}'"
    # Prefer an exact symbol match, then the top result with a Solana mint.
    coins.sort(key=lambda c: (0 if (c.get("symbol") or "").lower() == q.lower() else 1))
    for coin in coins[:5]:
        detail, dres = cg.coin_by_id(coin["id"])
        if not dres.ok:
            continue
        mint = (detail.get("platforms") or {}).get("solana")
        if mint:
            return mint, f"{coin.get('name')} ({coin.get('symbol')})"
    return None, f"no Solana mint found for '{q}' (top match: {coins[0].get('name')})"


def cmd_scout(args, cfg: Config) -> int:
    cg, rpc, jup, http = build_clients(cfg)
    store = StateStore(cfg.state_path)
    print(f"TailScout scout · {cfg.mode_label}", file=sys.stderr)
    run = run_scout(
        cg, rpc, jup, store, cfg.mode_label,
        deep_limit=args.limit,
        progress=(None if args.json else lambda m: print(f"  {m}", file=sys.stderr)),
    )
    if args.json:
        print(json.dumps(run.to_dict(), indent=2))
    else:
        print(render_brief(run))
    return 0


def cmd_check(args, cfg: Config) -> int:
    cg, rpc, jup, http = build_clients(cfg)
    mint, label = resolve_token(cg, args.query)
    if not mint:
        print(f"Could not resolve '{args.query}': {label}", file=sys.stderr)
        return 2
    cats, _ = cg.categories()
    trending, _ = cg.trending_search()
    dossier = assemble_dossier(cg, rpc, jup, mint, categories_cache=cats, trending_cache=trending)
    report = score_dossier(dossier)
    if args.json:
        print(json.dumps(memo_dict(dossier, report), indent=2))
    else:
        print(render_memo(dossier, report))
    return 0


def cmd_watch(args, cfg: Config) -> int:
    cg, rpc, jup, http = build_clients(cfg)
    store = StateStore(cfg.state_path)
    if args.action == "add":
        mint, label = resolve_token(cg, args.target)
        if not mint:
            print(f"Could not resolve '{args.target}': {label}", file=sys.stderr)
            return 2
        store.watch_add(mint, note=args.note or "")
        print(f"Watching {label}: {mint}")
        return 0
    if args.action == "remove":
        mint, _ = resolve_token(cg, args.target)
        target = mint or args.target
        print("Removed." if store.watch_remove(target) else "Not on the watchlist.")
        return 0
    if args.action == "list":
        items = store.watch_list()
        if not items:
            print("Watchlist is empty. Add one: python3 -m tailscout watch add <mint>")
        for item in items:
            snap = store.last_snapshot(item["mint"])
            last = f" · last: {snap['verdict']} {snap['score']:.0f}/100 ({snap['ts']})" if snap else ""
            print(f"- {item['mint']} (since {item['added_at']}){last} {item['note']}")
        return 0
    # run
    items = store.watch_list()
    if not items:
        print("Watchlist is empty.", file=sys.stderr)
        return 0
    cats, _ = cg.categories()
    trending, _ = cg.trending_search()
    results = []
    for item in items:
        mint = item["mint"]
        dossier = assemble_dossier(cg, rpc, jup, mint, categories_cache=cats, trending_cache=trending)
        report = score_dossier(dossier)
        store.save_snapshot(mint, "watch", dossier, report)
        alerts = detect_changes(store, mint, dossier, report)
        results.append({
            "mint": mint, "name": dossier.name, "symbol": dossier.symbol,
            "score": report.total, "verdict": report.verdict, "alerts": alerts,
            "memo": memo_dict(dossier, report),
        })
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            print(f"\n{r['name']} ({r['symbol']}) — {r['verdict']} · {r['score']}/100")
            for alert in r["alerts"]:
                print(f"  🚨 {alert}")
            if not r["alerts"]:
                print("  No material change since the last check.")
    return 0


def cmd_brief(args, cfg: Config) -> int:
    cg, rpc, jup, http = build_clients(cfg)
    store = StateStore(cfg.state_path)
    run = run_scout(cg, rpc, jup, store, cfg.mode_label, deep_limit=args.limit,
                    progress=lambda m: print(f"  {m}", file=sys.stderr))
    brief = render_brief(run)
    print(brief)
    if cfg.webhook_url:
        res = http.post_json(cfg.webhook_url, {"content": brief[:1900], "text": brief[:1900]})
        print(f"Webhook post: {'ok' if res.ok else res.error}", file=sys.stderr)
    return 0


def cmd_serve(args, cfg: Config) -> int:
    from .web import serve

    serve(cfg, host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tailscout", description="TailScout — autonomous Solana long-tail scout & due-diligence agent (CoinGecko × Solana).")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("scout", help="screen new + trending pools and rank due-diligence briefs")
    p.add_argument("--limit", type=int, default=10, help="candidates to deep-check (default 10)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_scout)

    p = sub.add_parser("check", help="full due-diligence memo for one token (mint or ticker)")
    p.add_argument("query")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("watch", help="watchlist: add/remove/list/run")
    p.add_argument("action", choices=["add", "remove", "list", "run"])
    p.add_argument("target", nargs="?", default="")
    p.add_argument("--note", default="")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_watch)

    p = sub.add_parser("brief", help="run a scout and print (optionally post) the brief")
    p.add_argument("--limit", type=int, default=10)
    p.set_defaults(func=cmd_brief)

    p = sub.add_parser("serve", help="run the web UI + JSON API")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.set_defaults(func=cmd_serve)

    args = parser.parse_args(argv)
    cfg = Config.from_env()
    return args.func(args, cfg)


if __name__ == "__main__":
    raise SystemExit(main())
