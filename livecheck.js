// TailScout live check — browser port of the Python due-diligence engine.
// Queries CoinGecko onchain data (GeckoTerminal keyless, or CoinGecko Pro
// with a user-supplied key), Solana RPC, and Jupiter directly from the
// browser, then applies the same scoring rules as tailscout/scoring.py.
// Parity with the Python engine is pinned by tests/parity.mjs.
"use strict";

const GT = "https://api.geckoterminal.com/api/v2";
const CG_DEMO = "https://api.coingecko.com/api/v3";
const CG_PRO = "https://pro-api.coingecko.com/api/v3";
const RPC_URLS = [
  "https://api.mainnet-beta.solana.com",
  "https://solana-rpc.publicnode.com",
];
const JUP = "https://lite-api.jup.ag/price/v3";
const KNOWN_QUOTES = new Set([
  "So11111111111111111111111111111111111111112",
  "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
  "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",
]);
const AMM_PROGRAMS = new Set([
  "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8", // Raydium AMM v4
  "CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK", // Raydium CLMM
  "CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C", // Raydium CPMM
  "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc", // Orca Whirlpool
  "9W959DqEETiGZocYWCQPaJ6sBmUzgfxXfqGeTEdp3aQP", // Orca v2
  "LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo", // Meteora DLMM
  "Eo7WjKq67rjJQSZxS6z3YkapzY3eMj6Xy8X5EQVn5UaB", // Meteora Pools
  "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA", // PumpSwap
  "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P", // Pump.fun
]);
const BASE58 = /^[1-9A-HJ-NP-Za-km-z]{32,44}$/;

function nowIso() { return new Date().toISOString().replace(/\.\d+Z$/, "Z"); }
function fnum(v) { const n = parseFloat(v); return Number.isFinite(n) ? n : null; }
function clamp(v, lo = 0, hi = 100) { return Math.max(lo, Math.min(hi, v)); }
function interp(x, table) {
  if (x <= table[0][0]) return table[0][1];
  for (let i = 1; i < table.length; i++) {
    if (x <= table[i][0]) {
      const [x0, y0] = table[i - 1], [x1, y1] = table[i];
      return x1 === x0 ? y1 : y0 + (y1 - y0) * (x - x0) / (x1 - x0);
    }
  }
  return table[table.length - 1][1];
}
function fmtUsd(v) {
  if (v === null || v === undefined) return "n/a";
  if (Math.abs(v) >= 1e9) return "$" + (v / 1e9).toFixed(2) + "B";
  if (Math.abs(v) >= 1e6) return "$" + (v / 1e6).toFixed(2) + "M";
  if (Math.abs(v) >= 1e3) return "$" + Math.round(v).toLocaleString("en-US");
  if (Math.abs(v) >= 0.01) return "$" + v.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
  if (v === 0) return "$0";
  const text = v.toFixed(12), digits = text.split(".")[1];
  let sig = 0, cut = digits.length;
  for (let i = 0; i < digits.length; i++) { if (digits[i] !== "0") { sig++; if (sig === 4) { cut = i + 1; break; } } }
  return "$" + text.slice(0, 2 + cut).replace(/0+$/, "").replace(/\.$/, "");
}
function fmtPct(v, nd = 1) {
  if (v === null || v === undefined) return "n/a";
  return (v > 0 ? "+" : "") + v.toFixed(nd) + "%";
}
function fmtAge(hours) {
  if (hours === null || hours === undefined) return "n/a";
  if (hours < 1) return Math.trunc(hours * 60) + "m";
  if (hours < 48) return hours.toFixed(1) + "h";
  return (hours / 24).toFixed(1) + "d";
}

async function getJson(url, headers) {
  const r = await fetch(url, { headers: headers || {}, signal: AbortSignal.timeout(20000) });
  if (!r.ok) throw new Error("HTTP " + r.status);
  return r.json();
}
async function rpc(method, params) {
  let lastErr = new Error("RPC unavailable");
  const plan = [[RPC_URLS[0], 2], [RPC_URLS[1], 1]];
  for (const [url, attempts] of plan) {
    for (let attempt = 0; attempt < attempts; attempt++) {
      try {
        const r = await fetch(url, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }),
          signal: AbortSignal.timeout(15000),
        });
        if (r.status === 429 || r.status >= 500) {
          lastErr = new Error("HTTP " + r.status);
          await new Promise((res) => setTimeout(res, 700 * (attempt + 1)));
          continue;
        }
        if (!r.ok) throw new Error("HTTP " + r.status);
        const j = await r.json();
        if (j.error) throw new Error(j.error.message || "RPC error");
        return j.result;
      } catch (e) {
        lastErr = e;
        await new Promise((res) => setTimeout(res, 300 * (attempt + 1)));
      }
    }
  }
  throw lastErr;
}

function parsePool(item, source, fetchedAt) {
  const a = item.attributes || {};
  const rel = item.relationships || {};
  const relAddr = (k) => {
    const id = (((rel[k] || {}).data || {}).id) || "";
    return id.includes("_") ? id.split("_").slice(1).join("_") : id;
  };
  const pc = a.price_change_percentage || {};
  const vol = a.volume_usd || {};
  const tx = {};
  for (const [win, vals] of Object.entries(a.transactions || {})) {
    if (vals && typeof vals === "object") {
      tx[win] = { buys: vals.buys ?? null, sells: vals.sells ?? null, buyers: vals.buyers ?? null, sellers: vals.sellers ?? null };
    }
  }
  const created = a.pool_created_at ? Date.parse(a.pool_created_at) : null;
  return {
    address: a.address, name: a.name || a.pool_name || "",
    dex: ((rel.dex || {}).data || {}).id || "",
    base_token: relAddr("base_token"), quote_token: relAddr("quote_token"),
    base_price_usd: fnum(a.base_token_price_usd),
    reserve_usd: fnum(a.reserve_in_usd),
    fdv_usd: fnum(a.fdv_usd), market_cap_usd: fnum(a.market_cap_usd),
    pool_created_at: a.pool_created_at || "",
    age_hours: created ? (Date.now() - created) / 36e5 : null,
    price_change: { m5: fnum(pc.m5), m15: fnum(pc.m15), m30: fnum(pc.m30), h1: fnum(pc.h1), h6: fnum(pc.h6), h24: fnum(pc.h24) },
    volume_usd: { m5: fnum(vol.m5), m15: fnum(vol.m15), m30: fnum(vol.m30), h1: fnum(vol.h1), h6: fnum(vol.h6), h24: fnum(vol.h24) },
    transactions: tx,
    locked_liquidity_pct: fnum(a.locked_liquidity_percentage),
    source, fetched_at: fetchedAt,
  };
}

async function fetchToken(mint, cgKey) {
  const fetchedAt = nowIso();
  const base = cgKey ? CG_PRO : GT;
  const prefix = cgKey ? "/onchain" : "";
  const headers = cgKey ? { "x-cg-pro-api-key": cgKey } : {};
  const src = cgKey ? "CoinGecko API" : "GeckoTerminal API (CoinGecko onchain data, keyless fallback)";
  const [tok, poolsRes] = await Promise.all([
    getJson(`${base}${prefix}/networks/solana/tokens/${mint}`, headers),
    getJson(`${base}${prefix}/networks/solana/tokens/${mint}/pools?page=1`, headers),
  ]);
  const a = tok.data.attributes;
  const vol = (a.volume_usd && typeof a.volume_usd === "object")
    ? Object.fromEntries(Object.entries(a.volume_usd).map(([k, v]) => [k, fnum(v)]))
    : { h24: fnum(a.volume_usd) };
  const token = {
    address: mint, name: a.name || "", symbol: a.symbol || "", decimals: a.decimals ?? null,
    coingecko_coin_id: a.coingecko_coin_id || "",
    total_supply: fnum(a.normalized_total_supply || a.total_supply),
    price_usd: fnum(a.price_usd), fdv_usd: fnum(a.fdv_usd), market_cap_usd: fnum(a.market_cap_usd),
    total_reserve_usd: fnum(a.total_reserve_in_usd), volume_usd: vol,
    source: src, fetched_at: fetchedAt,
  };
  let pools = (poolsRes.data || []).map((p) => parsePool(p, src, fetchedAt));
  const basePools = pools.filter((p) => p.base_token === mint);
  if (basePools.length) pools = basePools;
  pools.sort((x, y) => (y.reserve_usd || 0) - (x.reserve_usd || 0));
  if (pools.length && pools[0].locked_liquidity_pct === null) {
    try {
      const detail = await getJson(`${base}${prefix}/networks/solana/pools/${pools[0].address}`, headers);
      pools[0] = parsePool(detail.data, src, fetchedAt);
    } catch (e) { /* locked liquidity stays unknown */ }
  }
  return { token, pools };
}

async function fetchMintCheck(mint) {
  const out = { ok: false, error: "", program: "", decimals: null, supply_ui: null,
    mint_authority: null, freeze_authority: null, extensions: [] };
  try {
    const res = await rpc("getAccountInfo", [mint, { encoding: "jsonParsed" }]);
    const value = res && res.value;
    if (!value) { out.error = "account not found"; return out; }
    const info = ((value.data || {}).parsed || {}).info || {};
    const owner = value.owner || "";
    out.program = owner === "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb" ? "token-2022"
      : owner === "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA" ? "spl-token" : owner;
    out.decimals = info.decimals ?? null;
    out.mint_authority = info.mintAuthority ?? null;
    out.freeze_authority = info.freezeAuthority ?? null;
    if (info.supply !== undefined && out.decimals !== null) out.supply_ui = parseInt(info.supply, 10) / (10 ** out.decimals);
    out.extensions = (info.extensions || []).map((e) => e.extension).filter(Boolean);
    out.ok = true;
  } catch (e) { out.error = e.message; }
  return out;
}

async function fetchHolders(mint, supplyUi) {
  const out = { ok: false, error: "", method: "unavailable", top1_pct: null, top10_pct: null,
    amm_share_pct: null, largest_is_amm: false, holders_sampled: 0 };
  if (!supplyUi) {
    try {
      const s = await rpc("getTokenSupply", [mint]);
      supplyUi = s && s.value ? s.value.uiAmount : null;
    } catch (e) { /* handled below */ }
  }
  let rows;
  try {
    const res = await rpc("getTokenLargestAccounts", [mint]);
    rows = ((res && res.value) || []).slice(0, 20);
  } catch (e) { out.error = e.message; return out; }
  if (!rows.length) { out.error = "largest accounts unavailable on this RPC"; return out; }
  out.holders_sampled = rows.length;
  if (!supplyUi) { out.error = "supply unknown; cannot compute concentration"; return out; }
  // Classify AMM vaults: token account owner -> owner's program.
  let ammFlags = rows.map(() => false);
  try {
    const accs = await rpc("getMultipleAccounts", [rows.map((r) => r.address), { encoding: "jsonParsed" }]);
    const owners = ((accs && accs.value) || []).map((acc) => {
      const info = acc && acc.data && acc.data.parsed && acc.data.parsed.info;
      return info ? info.owner : "";
    });
    const uniq = [...new Set(owners.filter(Boolean))];
    const progByOwner = {};
    if (uniq.length) {
      const oaccs = await rpc("getMultipleAccounts", [uniq, { encoding: "base64" }]);
      ((oaccs && oaccs.value) || []).forEach((acc, i) => { progByOwner[uniq[i]] = acc ? acc.owner : ""; });
    }
    ammFlags = owners.map((o) => AMM_PROGRAMS.has(progByOwner[o] || ""));
  } catch (e) { /* unclassified: concentration may be overstated */ }
  const nonAmm = [];
  let ammTotal = 0;
  rows.forEach((r, i) => {
    if (r.uiAmount === null || r.uiAmount === undefined) return;
    if (ammFlags[i]) { ammTotal += r.uiAmount; if (i === 0) out.largest_is_amm = true; }
    else nonAmm.push(r.uiAmount);
  });
  nonAmm.sort((a, b) => b - a);
  if (nonAmm.length) {
    out.top1_pct = 100 * nonAmm[0] / supplyUi;
    out.top10_pct = 100 * nonAmm.slice(0, 10).reduce((s, v) => s + v, 0) / supplyUi;
  }
  out.amm_share_pct = ammTotal ? 100 * ammTotal / supplyUi : 0;
  out.method = "largest-accounts";
  out.ok = true;
  return out;
}

async function fetchJupiter(mint) {
  try {
    const j = await getJson(`${JUP}?ids=${mint}`);
    const e = j[mint];
    if (!e) return null; // token absent from a successful response
    return { ok: true, price_usd: fnum(e.usdPrice), liquidity_usd: fnum(e.liquidity),
      price_change_24h: fnum(e.priceChange24h), fetched_at: nowIso() };
  } catch (e) {
    return { ok: false, price_usd: null, liquidity_usd: null, error: e.message };
  }
}

async function fetchContext(mint, coinId, cgKey) {
  // Best-effort CoinGecko coin record -> category momentum, same-category
  // comparables, and trending flag.
  const out = { category_change_24h: null, category_name: "", trending: false, comparables: [] };
  const base = cgKey ? CG_PRO : CG_DEMO;
  const headers = cgKey ? { "x-cg-pro-api-key": cgKey } : {};
  try {
    let coin = null;
    if (coinId) {
      coin = await getJson(`${base}/coins/${coinId}?localization=false&tickers=false&market_data=false&community_data=false&developer_data=false`, headers);
    } else {
      coin = await getJson(`${base}/coins/solana/contract/${mint}`, headers);
    }
    const cats = (coin.categories || []).filter(Boolean);
    // Prefer a specific Solana category over the generic ecosystem bucket.
    const catRank = (n) => {
      const low = n.toLowerCase();
      if (low.includes("solana") && low !== "solana ecosystem") return 0;
      if (low.includes("solana")) return 1;
      return 2;
    };
    cats.sort((a, b) => catRank(a) - catRank(b));
    if (cats.length) {
      const rows = await getJson(`${base}/coins/categories`, headers);
      const byName = Object.fromEntries((rows || []).map((c) => [c.name, c]));
      for (const name of cats) {
        if (byName[name]) {
          out.category_change_24h = fnum(byName[name].market_cap_change_24h);
          out.category_name = name;
          const catId = byName[name].id;
          if (catId) {
            try {
              const markets = await getJson(
                `${base}/coins/markets?vs_currency=usd&category=${encodeURIComponent(catId)}&order=market_cap_desc&per_page=10&price_change_percentage=24h`,
                headers);
              const selfId = coin.id || coinId;
              out.comparables = (markets || [])
                .filter((m) => m.id !== selfId && m.market_cap)
                .slice(0, 5)
                .map((m) => ({ id: m.id, symbol: (m.symbol || "").toUpperCase(), name: m.name || "",
                  market_cap: fnum(m.market_cap), price_change_24h: fnum(m.price_change_percentage_24h_in_currency) }));
            } catch (e) { /* comparables stay empty */ }
          }
          break;
        }
      }
    }
    const id = coin.id || coinId;
    if (id) {
      const tr = await getJson(`${base}/search/trending`, headers);
      out.trending = (tr.coins || []).some((e) => e.item && e.item.id === id);
    }
  } catch (e) { /* context stays empty */ }
  return out;
}

async function resolveQuery(query, cgKey) {
  const q = query.trim();
  if (BASE58.test(q)) return q;
  const base = cgKey ? CG_PRO : CG_DEMO;
  const headers = cgKey ? { "x-cg-pro-api-key": cgKey } : {};
  try {
    const j = await getJson(`${base}/search?query=${encodeURIComponent(q)}`, headers);
    const coins = (j.coins || []).slice(0, 5);
    coins.sort((a, b) => ((a.symbol || "").toLowerCase() === q.toLowerCase() ? 0 : 1) - ((b.symbol || "").toLowerCase() === q.toLowerCase() ? 0 : 1));
    for (const c of coins) {
      try {
        const d = await getJson(`${base}/coins/${c.id}?localization=false&tickers=false&market_data=false&community_data=false&developer_data=false`, headers);
        const mint = d.platforms && d.platforms.solana;
        if (mint) return mint;
      } catch (e) { /* next */ }
    }
  } catch (e) { /* fall through */ }
  const j = await getJson(`${GT}/search/pools?query=${encodeURIComponent(q)}&network=solana`);
  for (const p of (j.data || [])) {
    const b = ((p.relationships || {}).base_token || {}).data;
    const id = b && b.id;
    if (id && id.startsWith("solana_")) {
      const mint = id.slice(7);
      if (!KNOWN_QUOTES.has(mint)) return mint;
    }
  }
  throw new Error(`No Solana token found for "${q}"`);
}

// ---------------------------------------------------------------- scoring
// Exact port of tailscout/scoring.py. Dossier shape:
// { token, pools, main_pool, mint_check, holder_check, jupiter,
//   price_usd, total_reserve_usd, pool_age_hours,
//   category_change_24h, category_name, trending }
function R(label, detail, source) { return { label, detail, source }; }
function Sub(name, weight) { return { name, weight, score: null, reasons: [], flags: [], partial: false }; }

function scoreLiquidity(d) {
  const s = Sub("Liquidity health", 25);
  let reserve = d.total_reserve_usd;
  const pool = d.main_pool;
  if ((reserve === null || reserve === undefined) && !pool) { s.flags.push("No liquidity data available."); return s; }
  if (reserve === null || reserve === undefined) reserve = pool ? pool.reserve_usd : null;
  if (reserve === null || reserve === undefined) { s.flags.push("Pool reserve not reported yet (very new pool)."); return s; }
  const table = [[0,5],[2000,18],[5000,32],[10000,45],[25000,60],[50000,72],[100000,83],[250000,92],[1e6,97]];
  let score = interp(reserve, table);
  const src = d.token ? d.token.source : (pool ? pool.source : "CoinGecko API");
  s.reasons.push(R("Total liquidity reserve", `${fmtUsd(reserve)} across ${d.pools.length} pool(s)`, src));
  const age = d.pool_age_hours;
  if (age !== null && age !== undefined && age < 24) {
    const factor = age < 1 ? 0.5 : (age < 6 ? 0.75 : 0.9);
    score = Math.min(score, interp(reserve * factor, table) + 12);
    s.reasons.push(R("Pool-age discount", `main pool is ${fmtAge(age)} old; reserve counted at ${Math.round(factor * 100)}% weight`, pool ? pool.source : src));
  }
  if (pool && pool.locked_liquidity_pct !== null && pool.locked_liquidity_pct !== undefined) {
    const locked = pool.locked_liquidity_pct;
    if (locked >= 80) score += 8; else if (locked >= 50) score += 4;
    else if (locked < 10 && reserve < 100000) score -= 6;
    s.reasons.push(R("Locked liquidity (main pool)", fmtPct(locked, 0), pool.source));
  }
  let vol24 = pool ? pool.volume_usd.h24 : null;
  if ((vol24 === null || vol24 === undefined) && d.token) vol24 = d.token.volume_usd.h24;
  if (vol24 !== null && vol24 !== undefined && reserve > 0) {
    const turnover = vol24 / reserve;
    if (turnover >= 0.3 && turnover <= 3) score += 6;
    else if (turnover > 8) { score -= 10; s.flags.push("Volume is >8x liquidity in 24h — churn/wash-trading pattern."); }
    else if (turnover < 0.05) { score -= 6; s.flags.push("Almost no trading in 24h relative to liquidity — dormant market."); }
    s.reasons.push(R("24h turnover", `${turnover.toFixed(2)}x reserve (vol ${fmtUsd(vol24)})`, src));
  }
  if (d.jupiter) {
    if (d.jupiter.ok && d.jupiter.liquidity_usd) {
      const ratio = reserve ? d.jupiter.liquidity_usd / reserve : 0;
      if (ratio >= 0.5 && ratio <= 2.5) score += 3;
      s.reasons.push(R("Jupiter routable liquidity", fmtUsd(d.jupiter.liquidity_usd), "Jupiter price API"));
    } else if (!d.jupiter.ok) {
      score -= 5;
      s.flags.push("Jupiter cannot route this token — exits may be hard.");
    }
  }
  s.score = clamp(score);
  return s;
}

function scoreMomentum(d) {
  const s = Sub("Momentum quality", 20);
  const pool = d.main_pool;
  if (!pool) { s.flags.push("No pool price history available."); return s; }
  const pc = pool.price_change;
  let chg24 = pc.h24, chg6 = pc.h6, chg1 = pc.h1;
  if (chg24 === null && chg1 === null) { s.flags.push("Price-change windows not reported yet."); return s; }
  const age = d.pool_age_hours;
  if (age !== null && age !== undefined) {
    if (age < 1) { chg6 = null; chg24 = null; }
    else if (age < 6) { chg24 = null; }
  }
  const headline = chg24 !== null ? chg24 : (chg6 !== null ? chg6 : (chg1 || 0));
  let score = interp(headline, [[-80,15],[-50,25],[-30,35],[-10,45],[0,52],[20,66],[50,74],[100,72],[200,60],[400,45],[1000,32]]);
  s.reasons.push(R("Price change", `1h ${fmtPct(chg1)} · 6h ${fmtPct(chg6)} · 24h ${fmtPct(chg24)}`, pool.source));
  if (chg24 !== null && chg24 > 300) s.flags.push("Parabolic 24h move (>+300%) — late-stage pump risk.");
  if (age !== null && age !== undefined && age < 1) {
    score = Math.min(score, 55);
    s.flags.push("Launch-window momentum: the pool is under 1h old, so price windows repeat the launch move; momentum capped.");
  }
  if (chg1 !== null && chg6 !== null && chg24 !== null) {
    if (chg1 > 0 && chg6 > 0 && chg24 > 0) { score += 8; s.reasons.push(R("Trend coherence", "1h/6h/24h all positive", pool.source)); }
    else if (chg24 > 20 && chg1 < -8) { score -= 10; s.flags.push("Rollover: 24h up but 1h falling sharply."); }
  }
  const tx24 = pool.transactions.h24 || {};
  const buys = tx24.buys ?? null, sells = tx24.sells ?? null;
  const buyers = tx24.buyers ?? null, sellers = tx24.sellers ?? null;
  if (buys !== null && sells !== null && (buys + sells) > 0) {
    const ratio = buys / (buys + sells);
    if (ratio >= 0.45 && ratio <= 0.65) score += 6;
    else if (ratio > 0.75) { score -= 4; s.flags.push("One-sided buying (>75% of trades) — mania profile."); }
    else if (ratio < 0.35) { score -= 8; s.flags.push("Sellers dominate (<35% buys) — distribution profile."); }
    s.reasons.push(R("Buy/sell balance (24h)", `${buys} buys / ${sells} sells (${Math.round(ratio * 100)}% buys)`, pool.source));
  }
  if (buyers !== null) {
    if (buyers >= 100) score += 4;
    else if (buyers < 10) { score -= 6; s.flags.push(`Only ${buyers} unique buyers in 24h — thin real demand.`); }
    s.reasons.push(R("Unique traders (24h)", `${buyers} buyers / ${sellers === null ? "n/a" : sellers} sellers`, pool.source));
  }
  s.score = clamp(score);
  return s;
}

function scoreAuthority(d) {
  const s = Sub("Authority & supply safety", 25);
  const mc = d.mint_check;
  if (!mc || !mc.ok) { s.flags.push("Mint/freeze authority could not be verified on-chain."); return s; }
  let score = 30;
  if (mc.mint_authority === null) { score += 35; s.reasons.push(R("Mint authority", "renounced (supply cannot be inflated)", "Solana RPC")); }
  else {
    s.reasons.push(R("Mint authority", `ACTIVE (${mc.mint_authority.slice(0, 8)}…) — supply can be inflated`, "Solana RPC"));
    s.flags.push("Mint authority is live: new supply can be created at any time.");
  }
  if (mc.freeze_authority === null) { score += 20; s.reasons.push(R("Freeze authority", "none (holders cannot be frozen)", "Solana RPC")); }
  else {
    score -= 10;
    s.reasons.push(R("Freeze authority", `ACTIVE (${mc.freeze_authority.slice(0, 8)}…) — holder accounts can be frozen`, "Solana RPC"));
    s.flags.push("Freeze authority is live: the issuer can freeze holder accounts.");
  }
  s.reasons.push(R("Token program", mc.program, "Solana RPC"));
  const risky = { permanentDelegate: 25, transferHook: 12, transferFeeConfig: 8, nonTransferable: 6, defaultAccountState: 6, confidentialTransferMint: 4 };
  for (const ext of mc.extensions) {
    const pen = risky[ext] || 0;
    if (pen) { score -= pen; s.flags.push(`Token-2022 extension present: ${ext} (−${pen}).`); }
  }
  if (mc.extensions.length) s.reasons.push(R("Token-2022 extensions", mc.extensions.join(", "), "Solana RPC"));
  const tok = d.token;
  if (tok && tok.fdv_usd && tok.market_cap_usd && tok.market_cap_usd > 0) {
    const ratio = tok.fdv_usd / tok.market_cap_usd;
    if (ratio > 5) { score -= 8; s.flags.push(`FDV is ${ratio.toFixed(1)}x market cap — heavy future dilution overhang.`); }
    s.reasons.push(R("FDV / market cap", `${fmtUsd(tok.fdv_usd)} / ${fmtUsd(tok.market_cap_usd)}`, tok.source));
  } else if (tok && tok.fdv_usd) {
    s.reasons.push(R("Valuation basis", `FDV ${fmtUsd(tok.fdv_usd)} (no circulating market cap reported)`, tok.source));
  }
  if (tok && tok.total_supply && mc.supply_ui) {
    const diff = Math.abs(tok.total_supply - mc.supply_ui) / mc.supply_ui;
    if (diff > 0.01) { score -= 5; s.flags.push("CoinGecko supply disagrees with on-chain supply by >1%."); }
    else s.reasons.push(R("Supply cross-check", "CoinGecko supply matches on-chain supply", "CoinGecko API + Solana RPC"));
  }
  s.score = clamp(score);
  return s;
}

function scoreDistribution(d) {
  const s = Sub("Distribution breadth", 15);
  const hc = d.holder_check;
  if (hc && hc.ok && hc.top10_pct !== null && hc.top10_pct !== undefined) {
    let score = interp(hc.top10_pct, [[5,95],[20,88],[35,74],[50,57],[65,40],[80,25],[95,12]]);
    s.reasons.push(R("Top-10 holder share", `${hc.top10_pct.toFixed(1)}% of supply (excl. AMM vaults)`, `Solana RPC (${hc.method})`));
    if (hc.top1_pct !== null && hc.top1_pct !== undefined) {
      s.reasons.push(R("Largest holder", `${hc.top1_pct.toFixed(1)}% of supply`, `Solana RPC (${hc.method})`));
      if (hc.top1_pct > 25) { score -= 10; s.flags.push(`Single holder controls ${hc.top1_pct.toFixed(0)}% of supply.`); }
    }
    if (hc.amm_share_pct) {
      s.reasons.push(R("Supply in AMM vaults (sample)", `${hc.amm_share_pct.toFixed(1)}%`, `Solana RPC (${hc.method})`));
      if (hc.amm_share_pct >= 10) score += 5;
    }
    s.score = clamp(score);
    return s;
  }
  const pool = d.main_pool;
  if (!pool) { s.flags.push("No holder or activity data available."); return s; }
  const tx24 = pool.transactions.h24 || {};
  const buyers = tx24.buyers ?? null, sellers = tx24.sellers ?? null;
  if (buyers === null) { s.flags.push("Holder data unavailable and no activity breadth reported."); return s; }
  s.partial = true;
  let score = interp(buyers, [[0,22],[10,34],[50,48],[200,58],[500,64],[2000,65]]);
  const age = d.pool_age_hours;
  let cap = 65;
  if (age !== null && age !== undefined && age < 1) cap = 45;
  else if (age !== null && age !== undefined && age < 6) cap = 55;
  score = Math.min(score, cap);
  s.reasons.push(R("Unique buyers (24h, proxy)", `${buyers} buyers / ${sellers === null ? "n/a" : sellers} sellers`, pool.source));
  s.flags.push("Holder concentration could not be verified on this RPC; distribution scored from trading breadth (capped). Set HELIUS_API_KEY or a full RPC for exact holder analysis.");
  if (sellers !== null && buyers > 0 && sellers / buyers > 1.5) { score -= 6; s.flags.push("More unique sellers than buyers — net distribution."); }
  s.score = clamp(score, 0, cap);
  return s;
}

function scoreContext(d) {
  const s = Sub("Market context & price integrity", 15);
  const price = d.price_usd;
  let score = 50;
  let haveSignal = false;
  if (d.jupiter && d.jupiter.ok && price) {
    const dev = Math.abs(d.jupiter.price_usd - price) / price * 100;
    score = interp(dev, [[0,92],[2,85],[5,72],[10,55],[20,35],[40,15]]);
    haveSignal = true;
    s.reasons.push(R("Price cross-check (Jupiter vs CoinGecko)", `deviation ${dev.toFixed(2)}% (Jupiter ${fmtUsd(d.jupiter.price_usd)})`, "Jupiter price API"));
    if (d.pools.length <= 1) s.reasons.push(R("Cross-check depth", "single-pool token: Jupiter routes through the same market", "TailScout"));
    if (dev > 10) s.flags.push(`Jupiter price deviates ${dev.toFixed(1)}% from CoinGecko — price may be stale or manipulated.`);
  } else if (d.jupiter && !d.jupiter.ok) {
    score = 40;
    haveSignal = true;
    s.flags.push("No Jupiter route/price — market price is single-sourced.");
  }
  if (d.category_change_24h !== null && d.category_change_24h !== undefined) {
    haveSignal = true;
    if (d.category_change_24h > 0) score += 5;
    else if (d.category_change_24h < -3) score -= 5;
    s.reasons.push(R("Category momentum", `${d.category_name} ${fmtPct(d.category_change_24h)} (24h)`, "CoinGecko API categories"));
  }
  if (d.trending) {
    haveSignal = true;
    score += 4;
    s.reasons.push(R("Trending", "in CoinGecko trending searches", "CoinGecko API"));
  }
  if (d.comparables && d.comparables.length) {
    haveSignal = true;
    const top = d.comparables.slice(0, 3);
    s.reasons.push(R("Same-category comparables",
      top.map((c) => `${c.symbol} ${fmtPct(c.price_change_24h)}`).join(" · ") + " (24h)",
      `CoinGecko API categories (${d.category_name})`));
    const changes = d.comparables.map((c) => c.price_change_24h).filter((v) => v !== null && v !== undefined).sort((a, b) => a - b);
    const tokenChg = d.main_pool ? d.main_pool.price_change.h24 : null;
    if (changes.length && tokenChg !== null && tokenChg !== undefined) {
      const median = changes[Math.floor(changes.length / 2)];
      s.reasons.push(R("Relative strength", `${fmtPct(tokenChg)} vs category median ${fmtPct(median)} (24h)`, "CoinGecko API categories"));
    }
  }
  const age = d.pool_age_hours;
  if (age !== null && age !== undefined) {
    haveSignal = true;
    if (age < 1) { score -= 8; s.flags.push("Main pool is under 1 hour old — unproven market."); }
    else if (age < 6) score -= 4;
    else if (age > 24 * 7) score += 4;
    s.reasons.push(R("Main pool age", fmtAge(age), d.main_pool ? d.main_pool.source : ""));
  }
  if (!haveSignal) { s.flags.push("No context signals available."); return s; }
  s.score = clamp(score);
  return s;
}

function scoreDossier(d) {
  const subs = [scoreLiquidity(d), scoreMomentum(d), scoreAuthority(d), scoreDistribution(d), scoreContext(d)];
  const totalWeight = subs.reduce((a, s) => a + s.weight, 0);
  const scored = subs.filter((s) => s.score !== null);
  if (!scored.length) {
    return { total: null, verdict: "Insufficient data", confidence: 0, subscores: subs, vetoes: [], flags: ["No sub-score could be computed."] };
  }
  const weighted = scored.reduce((a, s) => a + s.score * s.weight, 0) / scored.reduce((a, s) => a + s.weight, 0);
  const backed = scored.reduce((a, s) => a + s.weight * (s.partial ? 0.5 : 1.0), 0);
  const confidence = Math.round(backed / totalWeight * 100) / 100;

  const vetoes = [];
  let capRank = 3;
  const reserve = d.total_reserve_usd || 0;
  const age = d.pool_age_hours;
  if (age !== null && age !== undefined && age < 1) {
    vetoes.push("Main pool is under 1 hour old — verdict capped at Watch (mixed) until the market proves itself.");
    capRank = Math.min(capRank, 2);
  }
  if (reserve && reserve < 2000) {
    vetoes.push(`Liquidity reserve ${fmtUsd(reserve)} is below $2,000 — effectively untradeable.`);
    capRank = 0;
  }
  const mc = d.mint_check;
  if (mc && mc.ok && mc.mint_authority !== null && reserve < 25000) {
    vetoes.push("Mint authority is live while liquidity is thin (<$25k) — classic rug setup.");
    capRank = 0;
  }
  if (mc && mc.ok && mc.freeze_authority !== null) {
    vetoes.push("Freeze authority is live — verdict capped at Caution.");
    capRank = Math.min(capRank, 1);
  }
  const hc = d.holder_check;
  if (hc && hc.ok && hc.top1_pct !== null && hc.top1_pct !== undefined && hc.top1_pct > 40) {
    vetoes.push(`One holder controls ${hc.top1_pct.toFixed(0)}% of supply — verdict capped at Caution.`);
    capRank = Math.min(capRank, 1);
  }
  const price = d.price_usd;
  if (d.jupiter && d.jupiter.ok && price) {
    const dev = Math.abs(d.jupiter.price_usd - price) / price * 100;
    if (dev > 20) {
      vetoes.push(`Jupiter/CoinGecko price deviation ${dev.toFixed(0)}% — verdict capped at Caution.`);
      capRank = Math.min(capRank, 1);
    }
  }
  let rank = weighted >= 70 ? 3 : weighted >= 50 ? 2 : weighted >= 35 ? 1 : 0;
  rank = Math.min(rank, capRank);
  const verdict = ["Avoid", "Caution", "Watch — mixed", "Watch — constructive"][rank];
  const flags = [];
  for (const s of subs) flags.push(...s.flags);
  return { total: Math.round(weighted * 10) / 10, verdict, confidence, subscores: subs, vetoes, flags };
}

async function liveCheck(query, cgKey) {
  const mint = await resolveQuery(query, cgKey);
  const [{ token, pools }, mintCheck, jupiter] = await Promise.all([
    fetchToken(mint, cgKey), fetchMintCheck(mint), fetchJupiter(mint),
  ]);
  const mainPool = pools[0] || null;
  const [holders, ctx] = await Promise.all([
    fetchHolders(mint, mintCheck.supply_ui),
    fetchContext(mint, token.coingecko_coin_id, cgKey),
  ]);
  const notes = [];
  if (!holders.ok) notes.push(`Holder concentration unavailable on this RPC (${holders.error}); distribution scored from activity breadth.`);
  if (jupiter && !jupiter.ok) notes.push(`Jupiter cross-check unavailable (${jupiter.error}).`);
  const price = (mainPool && mainPool.base_price_usd) ? mainPool.base_price_usd : token.price_usd;
  const poolReserveSum = pools.reduce((a, p) => a + (p.reserve_usd || 0), 0);
  const d = {
    token, pools, main_pool: mainPool, mint_check: mintCheck, holder_check: holders, jupiter,
    price_usd: price,
    total_reserve_usd: token.total_reserve_usd || (poolReserveSum || null),
    pool_age_hours: mainPool ? mainPool.age_hours : null,
    category_change_24h: ctx.category_change_24h, category_name: ctx.category_name, trending: ctx.trending,
    comparables: ctx.comparables,
  };
  const r = scoreDossier(d);
  return {
    mint, name: token.name, symbol: token.symbol,
    price_usd: d.price_usd, total_reserve_usd: d.total_reserve_usd,
    fdv_usd: token.fdv_usd, market_cap_usd: token.market_cap_usd,
    pool_count: pools.length, main_pool_age_hours: d.pool_age_hours,
    main_pool_dex: mainPool ? mainPool.dex : "",
    score: r.total, verdict: r.verdict, confidence: r.confidence,
    subscores: r.subscores.map((s) => ({ name: s.name, weight: s.weight,
      score: s.score === null ? null : Math.round(s.score * 10) / 10, partial: s.partial,
      reasons: s.reasons, flags: s.flags })),
    vetoes: r.vetoes, flags: r.flags, notes,
    comparables: ctx.comparables,
    mint_check: { ok: mintCheck.ok, error: mintCheck.error || "", program: mintCheck.program,
      mint_authority: mintCheck.mint_authority,
      freeze_authority: mintCheck.freeze_authority, decimals: mintCheck.decimals,
      supply_ui: mintCheck.supply_ui, extensions: mintCheck.extensions },
    holders: { ok: holders.ok, top1_pct: holders.top1_pct, top10_pct: holders.top10_pct,
      amm_share_pct: holders.amm_share_pct, method: holders.method },
    jupiter: jupiter && jupiter.ok ? { price_usd: jupiter.price_usd, liquidity: jupiter.liquidity_usd, price_change_24h: jupiter.price_change_24h } : null,
    links: {
      geckoterminal: `https://www.geckoterminal.com/solana/tokens/${mint}`,
      solscan: `https://solscan.io/token/${mint}`,
      jupiter: `https://jup.ag/swap/SOL-${mint}`,
      coingecko: token.coingecko_coin_id ? `https://www.coingecko.com/en/coins/${token.coingecko_coin_id}` : null,
      pool: mainPool ? `https://www.geckoterminal.com/solana/pools/${mainPool.address}` : null,
    },
    fetched_at: nowIso(),
    attribution: "Data by CoinGecko API",
    live: true,
  };
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = { scoreDossier, interp, fmtUsd, fmtAge };
}
