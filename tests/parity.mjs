// Parity check: the browser scoring engine must reproduce the Python
// engine's outputs on the shared fixture cases.
// Run: node tests/parity.mjs
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { scoreDossier } = require("../tailscout/static/livecheck.js");
const cases = JSON.parse(readFileSync(new URL("./fixtures/parity_cases.json", import.meta.url), "utf8"));

function buildDossier(spec) {
  const pools = (spec.pools || []).map((p) => ({
    reserve_usd: p.reserve_usd, base_price_usd: p.base_price_usd,
    age_hours: p.age_hours, price_change: p.price_change,
    volume_usd: p.volume_usd, transactions: p.transactions,
    locked_liquidity_pct: p.locked_liquidity_pct, source: p.source,
  }));
  const main = pools[0] || null;
  const tok = spec.token || {};
  const poolSum = pools.reduce((a, p) => a + (p.reserve_usd || 0), 0);
  return {
    token: { ...tok, volume_usd: tok.volume_usd || {} },
    pools, main_pool: main,
    mint_check: spec.mint_check, holder_check: spec.holder_check,
    jupiter: spec.jupiter,
    price_usd: (main && main.base_price_usd) ? main.base_price_usd : (tok.price_usd ?? null),
    total_reserve_usd: tok.total_reserve_usd || (poolSum || null),
    pool_age_hours: main ? main.age_hours : null,
    category_change_24h: spec.category_change_24h,
    category_name: spec.category_name, trending: spec.trending,
  };
}

let failures = 0;
for (const c of cases) {
  const r = scoreDossier(buildDossier(c.dossier));
  const e = c.expected;
  const problems = [];
  if (r.total !== e.total) problems.push(`total ${r.total} != ${e.total}`);
  if (r.verdict !== e.verdict) problems.push(`verdict "${r.verdict}" != "${e.verdict}"`);
  if (Math.abs(r.confidence - e.confidence) > 0.005) problems.push(`confidence ${r.confidence} != ${e.confidence}`);
  if (r.vetoes.length !== e.vetoes) problems.push(`vetoes ${r.vetoes.length} != ${e.vetoes}`);
  for (const s of r.subscores) {
    const got = s.score === null ? null : Math.round(s.score * 10) / 10;
    const want = e.subscores[s.name];
    if (got !== want) problems.push(`${s.name} ${got} != ${want}`);
  }
  if (problems.length) {
    failures++;
    console.log(`FAIL ${c.name}: ${problems.join("; ")}`);
  } else {
    console.log(`ok   ${c.name}: ${r.total} ${r.verdict}`);
  }
}
if (failures) { console.log(`${failures} parity failure(s)`); process.exit(1); }
console.log("All parity cases pass — JS engine matches Python.");
