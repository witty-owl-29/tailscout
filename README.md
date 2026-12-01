# TailScout — Autonomous Solana Long-Tail Scout & Due-Diligence Agent

**TailScout** watches Solana's long tail so you don't have to. It autonomously
screens newly launched and trending tokens with **CoinGecko** onchain data,
verifies each candidate **on-chain via Solana RPC** (mint/freeze authority,
supply, holder concentration), cross-checks prices on **Jupiter**, and writes
evidence-backed due-diligence memos with a transparent 0–100 risk score.
Every figure in every memo cites its source and fetch time. Missing data is
stated plainly — never invented.

Built for the CoinGecko × Superteam **“Long Tail: AI Agents with CoinGecko
Data”** hackathon (AI Agents track).

![TailScout scout board](docs/screenshots/scout-board.png)

## Why it exists

Thousands of tokens launch on Solana every day. Most are noise; some are traps
— live mint authority on a thin market, one wallet holding 60% of supply,
liquidity that vanishes in an hour. A human can't read a thousand token pages
a day, and a price table can't tell you which ones are traps. TailScout does
the first pass of due diligence autonomously: it scouts, verifies, scores,
and briefs — so human attention goes only to candidates that survive
evidence-based screening.

## What it does

| Mode | What happens |
|---|---|
| **Scout** | Pulls new + trending Solana pools from CoinGecko, normalizes and dedupes candidates, pre-filters on liquidity, runs full due diligence on the strongest ones, and produces a ranked brief. Tokens that fail hard vetoes are listed separately **with the reason**. |
| **Check** | Paste a mint address or ticker → a full due-diligence memo: score, verdict, five sub-scores with cited evidence, vetoes, flags, and links. |
| **Watch** | Track mints over time. Each re-check is diffed against the last snapshot and alerts on liquidity drains, authority changes, score drops, and verdict changes. |
| **Brief** | A scheduled scout that prints (and optionally posts to a webhook) a daily-style brief. |

![Due-diligence memo](docs/screenshots/memo.png)

![Live in-browser check](docs/screenshots/live-check.png)

## Quickstart (60 seconds)

Requirements: **Python 3.10+**. No pip installs — TailScout uses only the
standard library.

```bash
git clone https://github.com/witty-owl-29/tailscout
cd tailscout

# Web UI + JSON API (then open http://127.0.0.1:8765)
python3 -m tailscout serve

# …or use the CLI directly
python3 -m tailscout scout --limit 8
python3 -m tailscout check BONK
python3 -m tailscout check DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263
python3 -m tailscout watch add BONK
python3 -m tailscout watch run
```

TailScout runs **keyless** out of the box (CoinGecko demo endpoints +
GeckoTerminal fallback for onchain token data, public Solana RPC, Jupiter
lite API). With a CoinGecko API key it becomes much faster:

```bash
export COINGECKO_API_KEY="your-key"     # Analyst/Pro plan key
export COINGECKO_PLAN="pro"             # default when a key is set
python3 -m tailscout scout
```

See [`.env.example`](.env.example) for all configuration (RPC URL, Helius key
for exact holder analysis, webhook, cache/state paths).

## How CoinGecko API is used

CoinGecko is the agent's sensory system — discovery and market data come from
CoinGecko, and every memo shows CoinGecko attribution (“Data by CoinGecko
API”).

| Endpoint (Pro base `https://pro-api.coingecko.com/api/v3`) | Used for |
|---|---|
| `GET /onchain/networks/solana/new_pools` | Scout discovery: freshly created pools |
| `GET /onchain/networks/solana/trending_pools` | Scout discovery: pools gaining traction |
| `GET /onchain/networks/solana/tokens/{address}` | Token price, FDV, market cap, total reserve, supply |
| `GET /onchain/networks/solana/tokens/{address}/pools` | All pools: reserve, price-change windows, volume, buy/sell balance, unique traders, pool age |
| `GET /onchain/networks/solana/pools/{address}` | Main-pool detail: locked-liquidity percentage |
| `GET /coins/solana/contract/{address}` / `GET /coins/{id}` | Listed-coin record: categories |
| `GET /coins/categories` | Category 24h momentum context |
| `GET /coins/markets?category=…` | Same-category comparables + relative strength in memos |
| `GET /search/trending` | Trending-search context |
| `GET /search` | Ticker/name → coin resolution for `check` |

**Rate-limit handling:** all CoinGecko traffic goes through a token-bucket
limiter (default 12 req/min keyless, 300/min with a Pro/Analyst key;
`COINGECKO_RPM` overrides) plus a SQLite response cache with per-endpoint TTLs
(60s for pool lists, 120s for token data, 15min for categories). 429s back
off and retry; every result carries provenance (URL, fetch time, cache
status) into the memo.

**Keyless mode:** without a key, the demo host serves pool lists, and onchain
token/pool detail falls back to the GeckoTerminal public API (the same
CoinGecko onchain dataset). Memos record which source served each figure.
With `COINGECKO_API_KEY` set, all onchain calls go to CoinGecko Pro with the
`x-cg-pro-api-key` header and no fallback is needed.

## How Solana is used

Solana integration is load-bearing, not decorative: CoinGecko tells TailScout
what the market *claims*; Solana RPC verifies what is *true on-chain*.

- **Mint/freeze authority verification** (`getAccountInfo`, jsonParsed):
  renounced vs live mint authority, freeze authority, token program
  (SPL Token vs Token-2022), Token-2022 extensions (permanent delegate,
  transfer hook, transfer fees, …), decimals, and on-chain supply.
- **Holder concentration** (`getTokenLargestAccounts` + batched
  `getMultipleAccounts`): the largest token accounts are classified — accounts
  whose authority belongs to a known AMM program (Raydium, Orca, Meteora,
  PumpSwap, Pump.fun) are excluded as liquidity vaults, so “top holder”
  means a real holder, not the pool. Optional Helius DAS
  (`HELIUS_API_KEY`) gives the same analysis from `getTokenAccounts` when the
  public RPC throttles largest-accounts queries.
- **Supply cross-check:** CoinGecko's reported supply is compared against the
  on-chain supply; disagreement >1% is flagged.
- **Price integrity:** Jupiter's routable price is cross-checked against
  CoinGecko's; deviation >20% caps the verdict at Caution.
- **State:** watchlist snapshots (score, verdict, reserve, authorities) are
  stored in SQLite and diffed run-over-run to detect drains and authority
  changes.

TailScout is **read-only**: it never signs, never trades, never touches funds.

## Scoring at a glance

Five weighted sub-scores (full methodology in
[`docs/SCORING.md`](docs/SCORING.md)):

| Sub-score | Weight | Signals |
|---|---|---|
| Liquidity health | 25 | Total reserve (age-discounted), locked liquidity, 24h turnover, Jupiter routable liquidity |
| Momentum quality | 20 | Multi-window price change (windows the pool actually lived through), trend coherence/rollover, buy/sell balance, unique traders |
| Authority & supply safety | 25 | Mint/freeze authority, Token-2022 extensions, FDV vs market cap, supply cross-check |
| Distribution breadth | 15 | Top-1/top-10 non-AMM holder share; activity-breadth proxy (capped, marked partial) when holder data is unavailable |
| Market context & price integrity | 15 | Jupiter↔CoinGecko price deviation, category momentum, trending, pool age |

Verdicts: **Watch — constructive** (≥70), **Watch — mixed** (50–69),
**Caution** (35–49), **Avoid** (<35). Hard vetoes override the number:
liquidity under $2,000 → Avoid; live mint authority on a market under $25k →
Avoid; live freeze authority, a >40% holder, or >20% price deviation → capped
at Caution; pools under 1 hour old → capped at Watch (mixed) until the market
proves itself. **Confidence** reports what share of the score is backed by
live data (proxy-scored parts count half).

The browser demo runs the *same* scoring engine: `tailscout/static/livecheck.js`
is a line-faithful port of `tailscout/scoring.py`, pinned by a parity test
(`node tests/parity.mjs`) so the two cannot drift.

## Architecture

```
tailscout/
  config.py       env-driven config (keys, RPC, rate limits, paths)
  http_client.py  throttled + SQLite-cached HTTP with provenance
  coingecko.py    CoinGecko onchain + market client (Pro/demo, GT fallback)
  solana_rpc.py   Solana JSON-RPC: mint checks, holder concentration, AMM classification
  jupiter.py      Jupiter price cross-check
  dossier.py      assembles one token's full evidence bundle
  scoring.py      transparent scoring engine (sub-scores, vetoes, confidence)
  memo.py         memo rendering (Markdown + JSON for the web UI)
  scout.py        scout pipeline, briefs, watchlist state + change detection
  web.py          stdlib http.server web UI + JSON API
  static/         web UI (board, memo, watchlist) + in-browser live check
  __main__.py     CLI: scout / check / watch / brief / serve
tests/            unit tests, recorded API fixtures, Python↔JS parity test
examples/         recorded live runs (scout brief + memos)
docs/SCORING.md   full scoring methodology
```

## Demo

- **Demo video (63s):** [`docs/tailscout-demo.mp4`](docs/tailscout-demo.mp4) —
  scout board → memo → live in-browser check → watchlist re-check.
- **Hosted demo:** <https://witty-owl-29.github.io/tailscout/> — the scout
  board shows a recorded live run; *Check a token* and the watchlist run
  **live in your browser** against CoinGecko onchain data, Solana RPC, and
  Jupiter (optionally paste your own CoinGecko key to use CoinGecko Pro).
- **Local live demo:** `python3 -m tailscout serve` → http://127.0.0.1:8765
  (full scout runs, watchlist diffs, JSON API).
- **Recorded examples:** see [`examples/`](examples/) for timestamped live
  scout output and memos.

## Tests

```bash
python3 -m unittest discover -s tests -v   # parsing + scoring + veto semantics
node tests/parity.mjs                      # JS engine == Python engine
```

## Limitations (stated plainly)

- Public Solana RPCs throttle `getTokenLargestAccounts`; without a Helius key
  or a full RPC, holder concentration falls back to a capped activity-breadth
  proxy and confidence drops accordingly. The memo says so.
- Keyless CoinGecko demo limits make scout runs slow (minutes); an Analyst
  key brings a run to seconds.
- TailScout screens for *risk and evidence quality*, not future returns. A
  constructive verdict means “the evidence is clean enough to look closer,”
  nothing more. **Research tooling, not financial advice.**

## License

MIT — see [LICENSE](LICENSE).

*Data by CoinGecko API · On-chain verification via Solana RPC · Price
cross-check via Jupiter.*
