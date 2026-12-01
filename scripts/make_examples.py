"""Generate examples/ from the demo snapshot + fresh memos.

Writes:
  examples/scout-brief-<date>.md   the recorded scout brief
  examples/memo-<symbol>.md        a full due-diligence memo (top entry)
  examples/memo-<symbol>-avoid.md  a vetoed token's memo (when present)
  examples/README.md               what these files are

Usage: python3 scripts/make_examples.py   (run after make_demo_snapshot.py)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tailscout.__main__ import build_clients
from tailscout.config import Config
from tailscout.dossier import assemble_dossier
from tailscout.memo import render_memo
from tailscout.scoring import score_dossier

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    snapshot = json.loads((ROOT / "tailscout/static/data/snapshot.json").read_text())
    scout = snapshot["scout"]
    date = snapshot["generated_at"][:10]
    out = ROOT / "examples"
    out.mkdir(exist_ok=True)

    (out / f"scout-brief-{date}.md").write_text(snapshot["brief_markdown"])
    print(f"scout-brief-{date}.md")

    cfg = Config.from_env()
    cg, rpc, jup, http = build_clients(cfg)
    cats, _ = cg.categories()
    trending, _ = cg.trending_search()

    def memo_for(entry: dict, suffix: str = "") -> None:
        dossier = assemble_dossier(cg, rpc, jup, entry["mint"],
                                   categories_cache=cats, trending_cache=trending)
        report = score_dossier(dossier)
        name = f"memo-{entry['symbol'].lower()}{suffix}.md"
        (out / name).write_text(render_memo(dossier, report))
        print(name, report.verdict, report.total)

    if scout["entries"]:
        memo_for(scout["entries"][0])
    if scout["vetoed"]:
        memo_for(scout["vetoed"][0], suffix="-avoid")

    (out / "README.md").write_text(
        "# Recorded live runs\n\n"
        f"Generated {snapshot['generated_at']} UTC by `scripts/make_examples.py` "
        "from live CoinGecko + Solana RPC + Jupiter data (keyless demo mode). "
        "Figures are real market data at generation time; TailScout scores are "
        "research tooling, not financial advice.\n\n"
        "- `scout-brief-*.md` — a full scout run: ranked candidates + screened-out tokens with reasons.\n"
        "- `memo-*.md` — full due-diligence memos with cited evidence.\n"
        "- `memo-*-avoid.md` — a token the agent vetoed, showing the hard-veto reasoning.\n\n"
        "Data by CoinGecko API.\n"
    )
    print("README.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
