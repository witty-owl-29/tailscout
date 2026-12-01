"""Bake a static demo snapshot for GitHub Pages.

Runs a live scout and writes tailscout/static/data/snapshot.json, which the
web UI loads when no Python API is present (static hosting). The Check and
Watchlist tabs still run live in the browser; only the scout board is a
recorded run, labeled with its generation time.

Usage: python3 scripts/make_demo_snapshot.py [--limit 8]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tailscout.__main__ import build_clients
from tailscout.config import Config
from tailscout.http_client import utcnow_iso
from tailscout.scout import StateStore, render_brief, run_scout


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=8)
    args = parser.parse_args()

    cfg = Config.from_env()
    cg, rpc, jup, http = build_clients(cfg)
    store = StateStore(cfg.state_path)
    run = run_scout(cg, rpc, jup, store, cfg.mode_label, deep_limit=args.limit,
                    progress=lambda m: print(f"  {m}", file=sys.stderr))

    out_dir = Path(__file__).resolve().parent.parent / "tailscout" / "static" / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    snapshot = {
        "generated_at": utcnow_iso(),
        "scout": run.to_dict(),
        "brief_markdown": render_brief(run),
    }
    (out_dir / "snapshot.json").write_text(json.dumps(snapshot, indent=2))
    print(f"Wrote {out_dir / 'snapshot.json'}")
    print(f"Candidates: {run.candidates_seen} · entries: {len(run.entries)} · vetoed: {len(run.vetoed)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
