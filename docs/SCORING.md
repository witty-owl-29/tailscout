# TailScout Scoring Methodology

TailScout's score is a **risk-and-evidence score**, not a price prediction.
It answers: *“How clean is the evidence around this token, and how much of
that evidence could we verify?”* Every input is a cited figure from
CoinGecko, Solana RPC, or Jupiter. If a figure is unavailable, the affected
sub-score says so and confidence drops — numbers are never invented.

## Verdicts and confidence

| Total score | Verdict |
|---|---|
| ≥ 70 | Watch — constructive |
| 50–69 | Watch — mixed |
| 35–49 | Caution |
| < 35 | Avoid |
| (nothing computable) | Insufficient data |

**Confidence** = share of total sub-score weight backed by live data.
Sub-scores computed from proxies (currently: distribution breadth from
trading activity when holder data is unavailable) count at half weight.
A score of 85 at 60% confidence is weaker evidence than 75 at 100% — the
memo always shows both.

## Sub-scores

All sub-scores are 0–100, computed with piecewise-linear interpolation over
documented anchor points plus small adjustments. Weights: Liquidity 25,
Momentum 20, Authority & supply safety 25, Distribution 15, Context 15.

### 1. Liquidity health (25)

Base score from total reserve across all pools (CoinGecko
`total_reserve_in_usd`):

| Reserve | $0 | $2k | $5k | $10k | $25k | $50k | $100k | $250k | $1M |
|---|---|---|---|---|---|---|---|---|---|
| Base | 5 | 18 | 32 | 45 | 60 | 72 | 83 | 92 | 97 |

Adjustments:

- **Pool-age discount:** liquidity in a young pool can vanish in seconds, so
  the reserve's evidentiary weight is discounted: main pool <1h → counted at
  50%, <6h → 75%, <24h → 90% (score capped at discounted base + 12).
- **Locked liquidity** (main pool, CoinGecko `locked_liquidity_percentage`):
  ≥80% → +8; ≥50% → +4; <10% → −6 **only** when reserve < $100k (deep markets
  don't need locks to be credible).
- **24h turnover** (volume ÷ reserve): 0.3–3× → +6; >8× → −10 (churn/wash
  pattern); <0.05× → −6 (dormant market).
- **Jupiter agreement:** Jupiter routable liquidity within 0.5–2.5× of the
  CoinGecko reserve → +3. Jupiter unable to route the token → −5.

### 2. Momentum quality (20)

Base score from the headline price change (24h preferred, else 6h, else 1h),
shaped to reward healthy trends and distrust parabolas:

| Change | −80% | −50% | −30% | −10% | 0% | +20% | +50% | +100% | +200% | +400% | +1000% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Base | 15 | 25 | 35 | 45 | 52 | 66 | 74 | 72 | 60 | 45 | 32 |

Adjustments:

- **Window validity:** a price-change window longer than the pool's life just
  repeats the launch move. Pools <1h old: 6h/24h windows are discarded and
  momentum is capped at 55. Pools <6h: 24h window discarded.
- **Parabolic flag:** 24h > +300% is flagged as late-stage pump risk.
- **Trend coherence:** 1h/6h/24h all positive (across lived windows) → +8.
  Rollover (24h > +20% but 1h < −8%) → −10.
- **Buy/sell balance (24h):** 45–65% buys → +6; >75% buys → −4 (mania);
  <35% buys → −8 (distribution).
- **Unique buyers (24h):** ≥100 → +4; <10 → −6.

### 3. Authority & supply safety (25)

Starts at 30; verified on Solana RPC (`getAccountInfo` jsonParsed):

- Mint authority **renounced** → +35. Live → flag (“supply can be created at
  any time”).
- Freeze authority **none** → +20. Live → −10 + flag.
- **Token-2022 extensions** that change holder economics are penalized:
  permanentDelegate −25, transferHook −12, transferFeeConfig −8,
  nonTransferable −6, defaultAccountState −6, confidentialTransferMint −4.
  Benign extensions (metadataPointer, tokenMetadata, …) are listed, not
  penalized.
- **Dilution:** FDV > 5× market cap → −8 (unlock overhang).
- **Supply cross-check:** CoinGecko supply vs on-chain supply differing by
  >1% → −5.

If the mint account cannot be verified, this sub-score is *not computed*
(confidence drops) rather than guessed.

### 4. Distribution breadth (15)

Primary path — **holder concentration** from Solana RPC
(`getTokenLargestAccounts`, top 20), with AMM-vault classification: a token
account whose authority belongs to a known AMM program (Raydium v4/CLMM/CPMM,
Orca Whirlpool/v2, Meteora DLMM/Pools, PumpSwap, Pump.fun) is a liquidity
vault, not a holder, and is excluded.

Base score from top-10 non-AMM holder share of supply:

| Top-10 share | 5% | 20% | 35% | 50% | 65% | 80% | 95% |
|---|---|---|---|---|---|---|---|
| Base | 95 | 88 | 74 | 57 | 40 | 25 | 12 |

Adjustments: top-1 holder >25% → −10; ≥10% of sampled supply sitting in AMM
vaults → +5 (real, tradable float).

Fallback path — when holder data is unavailable on the RPC (public endpoints
throttle largest-accounts queries), distribution is scored from **trading
breadth** (unique buyers 24h), capped by pool age (<1h → 45, <6h → 55, else
65), marked **partial** (half confidence weight), and the memo tells you to
set `HELIUS_API_KEY` or a full RPC for exact analysis. Breadth accumulated in
a launch window is mostly snipers and bots, hence the age caps.

### 5. Market context & price integrity (15)

- **Price cross-check:** Jupiter vs CoinGecko deviation → base score:
  0% → 92, 2% → 85, 5% → 72, 10% → 55, 20% → 35, 40% → 15. Deviation >10% is
  flagged. For single-pool tokens the memo notes the cross-check reads the
  same market. No Jupiter route → base 40.
- **Category momentum** (CoinGecko categories): token's category 24h market-cap
  change >0 → +5; <−3% → −5.
- **Trending:** token in CoinGecko trending searches → +4.
- **Pool age:** <1h → −8; <6h → −4; >7d → +4.

## Hard vetoes (override the number)

| Condition | Effect |
|---|---|
| Total liquidity < $2,000 | **Avoid** — exit liquidity is not credible |
| Mint authority live **and** liquidity < $25,000 | **Avoid** — classic rug setup |
| Freeze authority live | Capped at **Caution** |
| Top non-AMM holder > 40% of supply | Capped at **Caution** |
| Jupiter↔CoinGecko price deviation > 20% | Capped at **Caution** |
| Main pool < 1 hour old | Capped at **Watch — mixed** until the market proves itself |

Vetoes exist because a weighted average can hide a fatal flaw: a token with
great momentum and a live mint authority on $9k of liquidity is not a “50/100
maybe” — it is an Avoid. The memo lists every veto that fired.

## Worked examples

From the parity fixture set (`tests/fixtures/parity_cases.json`), which pins
both the Python and browser engines:

- **mature-clean** (deep liquidity, renounced authorities, top-10 = 28.5%,
  0.4% price deviation): **88.1 — Watch, constructive**, 100% confidence.
- **fresh-launch** (9-minute pool, $17k liquidity, +41% launch move, 86%
  buys): numeric 59.3, momentum capped at 55, distribution proxy-capped at
  45 → **Watch — mixed** (age cap), 93% confidence.
- **rug-setup** (live mint + freeze authority, $9k liquidity, top holder
  35%): numeric 50.1 → **Avoid** by veto.
- **whale-dominated** (locked liquidity, clean authorities, but one holder
  at 55%): numeric 78.6 → **Caution** by cap.
- **no-data**: **Insufficient data** — TailScout would rather say nothing
  than invent a score.

## What the score is not

It is not a return forecast, not a safety guarantee, and not financial
advice. It is a structured first pass: *is the evidence clean, and is it
verified?* Tokens that pass still need human judgment; tokens that fail tell
you exactly why.
