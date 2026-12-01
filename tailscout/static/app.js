"use strict";

const $ = (sel) => document.querySelector(sel);
let MODE = "api"; // "api" (Python server) | "snapshot" (static hosting)
let snapshot = null;

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}
function fmtUsdLocal(v) {
  if (v === null || v === undefined) return "n/a";
  if (Math.abs(v) >= 1e6) return "$" + (v / 1e6).toFixed(2) + "M";
  if (Math.abs(v) >= 1e3) return "$" + Math.round(v).toLocaleString("en-US");
  return "$" + v;
}
// fmtUsd comes from livecheck.js (loaded first); fall back if it failed.
if (typeof fmtUsd === "undefined") { window.fmtUsd = fmtUsdLocal; }
function fmtPct(v) {
  if (v === null || v === undefined) return "n/a";
  return (v > 0 ? "+" : "") + v.toFixed(1) + "%";
}
function fmtAge(hours) {
  if (hours === null || hours === undefined) return "n/a";
  if (hours < 1) return Math.round(hours * 60) + "m";
  if (hours < 48) return hours.toFixed(1) + "h";
  return (hours / 24).toFixed(1) + "d";
}
function verdictClass(v) {
  if (!v) return "mixed";
  if (v.includes("constructive")) return "constructive";
  if (v.includes("mixed")) return "mixed";
  if (v.includes("Caution")) return "caution";
  return "avoid";
}
function verdictColor(v) {
  return { constructive: "#2fbf71", mixed: "#e0b341", caution: "#e07b39", avoid: "#e5484d" }[verdictClass(v)];
}

function ring(score, verdict) {
  const r = 26, c = 2 * Math.PI * r;
  const frac = score === null || score === undefined ? 0 : Math.max(0, Math.min(1, score / 100));
  const color = verdictColor(verdict);
  return `<svg class="ring" width="64" height="64" viewBox="0 0 64 64" aria-label="score ${score ?? "n/a"}">
    <circle cx="32" cy="32" r="${r}" fill="none" stroke="#22304a" stroke-width="6"/>
    <circle cx="32" cy="32" r="${r}" fill="none" stroke="${color}" stroke-width="6"
      stroke-linecap="round" stroke-dasharray="${c}" stroke-dashoffset="${c * (1 - frac)}"
      transform="rotate(-90 32 32)"/>
    <text x="32" y="37" text-anchor="middle" font-size="15">${score === null || score === undefined ? "–" : Math.round(score)}</text>
  </svg>`;
}

function toast(msg, ms = 4200) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.remove("hidden");
  setTimeout(() => t.classList.add("hidden"), ms);
}

function cardHtml(e) {
  const chg = e.price_change_24h;
  const chgCls = chg === null || chg === undefined ? "" : (chg >= 0 ? "pos" : "neg");
  const flags = (e.top_flags || []).slice(0, 2).map((f) => `<li>${esc(f)}</li>`).join("");
  return `<article class="card" data-mint="${esc(e.mint)}" tabindex="0">
    <div class="card-head">${ring(e.score, e.verdict)}
      <div><h3>${esc(e.name)} <span class="symbol">${esc(e.symbol)}</span></h3>
      <span class="chip ${verdictClass(e.verdict)}">${esc(e.verdict)}</span>
      <span class="chip conf">${Math.round((e.confidence || 0) * 100)}% confidence</span></div>
    </div>
    <div class="stats">
      <span class="k">Price</span><span class="v">${fmtUsd(e.price_usd)}</span>
      <span class="k">24h</span><span class="v ${chgCls}">${fmtPct(chg)}</span>
      <span class="k">Liquidity</span><span class="v">${fmtUsd(e.reserve_usd)}</span>
      <span class="k">FDV</span><span class="v">${fmtUsd(e.fdv_usd)}</span>
      <span class="k">Pool age</span><span class="v">${fmtAge(e.pool_age_hours)}</span>
      <span class="k">DEX</span><span class="v">${esc(e.dex || "—")}</span>
    </div>
    ${flags ? `<ul class="flags">${flags}</ul>` : ""}
  </article>`;
}

function memoHtml(m) {
  const subs = (m.subscores || []).map((s) => {
    const pct = s.score === null || s.score === undefined ? 0 : s.score;
    const reasons = (s.reasons || []).map((r) =>
      `<p class="reason"><strong>${esc(r.label)}:</strong> ${esc(r.detail)} <span class="src">[${esc(r.source)}]</span></p>`).join("");
    const flags = (s.flags || []).map((f) => `<li>${esc(f)}</li>`).join("");
    return `<div class="subscore"><h4><span>${esc(s.name)}${s.partial ? " (partial)" : ""}</span>
      <span class="w">weight ${s.weight} · ${s.score === null || s.score === undefined ? "no data" : s.score + "/100"}</span></h4>
      <div class="scorebar"><div style="width:${pct}%;background:${verdictColor(m.verdict)}"></div></div>
      ${reasons}${flags ? `<ul class="plain">${flags}</ul>` : ""}</div>`;
  }).join("");
  const vetoes = (m.vetoes || []).length
    ? `<div class="vetobox"><strong>Hard vetoes / caps</strong><ul class="plain">${m.vetoes.map((v) => `<li>${esc(v)}</li>`).join("")}</ul></div>` : "";
  const mc = m.mint_check || {};
  const links = m.links || {};
  const linkHtml = [
    links.geckoterminal && `<a href="${esc(links.geckoterminal)}" target="_blank" rel="noopener">GeckoTerminal</a>`,
    links.solscan && `<a href="${esc(links.solscan)}" target="_blank" rel="noopener">Solscan</a>`,
    links.jupiter && `<a href="${esc(links.jupiter)}" target="_blank" rel="noopener">Jupiter</a>`,
    links.coingecko && `<a href="${esc(links.coingecko)}" target="_blank" rel="noopener">CoinGecko</a>`,
    links.pool && `<a href="${esc(links.pool)}" target="_blank" rel="noopener">Main pool</a>`,
  ].filter(Boolean).join("");
  return `<div class="memo">
    <h2>${esc(m.name)} <span class="symbol">(${esc(m.symbol)})</span></h2>
    <div class="sub mono">${esc(m.mint)}</div>
    <div class="verdictline">${ring(m.score, m.verdict)}
      <div><span class="chip ${verdictClass(m.verdict)}">${esc(m.verdict)}</span>
      <span class="chip conf">${Math.round((m.confidence || 0) * 100)}% confidence</span>
      <div class="sub" style="margin:6px 0 0">Price ${fmtUsd(m.price_usd)} · Liquidity ${fmtUsd(m.total_reserve_usd)} ·
      FDV ${fmtUsd(m.fdv_usd)} · ${m.pool_count} pool(s) · main pool ${fmtAge(m.main_pool_age_hours)} (${esc(m.main_pool_dex || "")})</div></div>
    </div>
    <p class="reason">${mc.ok === false
      ? `<strong>Mint/freeze authority:</strong> could not be verified on Solana RPC${mc.error ? " (" + esc(mc.error) + ")" : ""} — authority sub-score not computed.`
      : `<strong>Mint authority:</strong> ${mc.mint_authority ? "LIVE" : "renounced"} ·
      <strong>Freeze authority:</strong> ${mc.freeze_authority ? "LIVE" : "none"} ·
      <strong>Program:</strong> ${esc(mc.program || "n/a")}
      ${mc.extensions && mc.extensions.length ? `· <strong>Extensions:</strong> ${esc(mc.extensions.join(", "))}` : ""}`}</p>
    ${vetoes}${subs}
    ${(m.notes || []).length ? `<div class="subscore"><h4>Data notes</h4><ul class="plain">${m.notes.map((n) => `<li>${esc(n)}</li>`).join("")}</ul></div>` : ""}
    <div class="links">${linkHtml}
      <button class="btn" data-watch="${esc(m.mint)}" style="padding:6px 12px;font-size:13px">＋ Watch</button></div>
    <p class="attribution">${esc(m.attribution || "Data by CoinGecko API")} · fetched ${esc(m.fetched_at || "")} · Research tooling, not financial advice.</p>
  </div>`;
}

function openMemo(m) {
  $("#memoBody").innerHTML = memoHtml(m);
  $("#memoModal").classList.remove("hidden");
  wireWatchButtons($("#memoBody"));
}
function closeMemo() { $("#memoModal").classList.add("hidden"); }

function renderScout(data) {
  const entries = data.entries || [];
  const vetoed = data.vetoed || [];
  $("#scoutGrid").innerHTML = entries.map(cardHtml).join("");
  $("#scoutEmpty").classList.toggle("hidden", entries.length > 0);
  $("#vetoedTitle").classList.toggle("hidden", vetoed.length === 0);
  $("#vetoedList").innerHTML = vetoed.map((e) => {
    const avoidCause = (e.vetoes || []).find((v) => v.includes("below $2,000") || v.includes("rug setup"));
    const why = (e.verdict === "Avoid" && avoidCause) || (e.vetoes && e.vetoes[0]) || (e.top_flags && e.top_flags[0]) || "low score";
    return `<div class="row" data-mint="${esc(e.mint)}"><strong>${esc(e.name)} (${esc(e.symbol)})</strong>
      <span>${e.score}/100</span><span class="why">${esc(why)}</span></div>`;
  }).join("");
  if (data.started_at) {
    $("#scoutMeta").textContent =
      `Last scout: ${data.started_at} UTC · ${data.candidates_seen} candidates screened · ` +
      `${entries.length} worth a look · ${vetoed.length} screened out · ${data.mode || ""}`;
  }
  const byMint = {};
  [...entries, ...vetoed].forEach((e) => { byMint[e.mint] = e.memo; });
  document.querySelectorAll("[data-mint]").forEach((el) => {
    el.addEventListener("click", () => { const m = byMint[el.dataset.mint]; if (m) openMemo(m); });
  });
}

async function api(path, body) {
  const r = await fetch(path, body ? {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  } : {});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
  return j;
}

async function runScout() {
  const btn = $("#runScoutBtn");
  btn.disabled = true;
  btn.innerHTML = '<span class="spin">◌</span> Scouting…';
  try {
    if (MODE === "api") {
      const data = await api("/api/scout", { limit: 8 });
      renderScout(data);
      toast("Scout complete.");
    } else {
      toast("Snapshot demo: the board shows the latest recorded scout. Use “Check a token” for live due diligence, or run TailScout locally for live scouting.", 6500);
    }
  } catch (e) {
    toast("Scout failed: " + e.message, 6500);
  } finally {
    btn.disabled = false;
    btn.textContent = "Run scout";
  }
}

async function doCheck(query) {
  const box = $("#checkResult");
  box.innerHTML = '<p class="hint"><span class="spin">◌</span> Gathering CoinGecko data, verifying on Solana RPC, cross-checking Jupiter…</p>';
  try {
    let memo;
    if (MODE === "api") memo = await api("/api/check", { query });
    else memo = await liveCheck(query, ($("#cgKeyInput").value || "").trim() || null);
    box.innerHTML = memoHtml(memo);
    wireWatchButtons(box);
  } catch (e) {
    box.innerHTML = `<p class="hint" style="color:var(--bad)">Check failed: ${esc(e.message)}</p>`;
  }
}

// ------------------------------------------------------------- watchlist
function lsWatch() { try { return JSON.parse(localStorage.getItem("tailscout-watch") || "[]"); } catch { return []; } }
function lsWatchSave(items) { localStorage.setItem("tailscout-watch", JSON.stringify(items)); }

async function renderWatch() {
  const box = $("#watchList");
  if (MODE === "api") {
    const { items } = await api("/api/watchlist");
    box.innerHTML = items.length ? items.map((i) => `<div class="watch-row">
      <div><span class="mono">${esc(i.mint)}</span>
      <div class="sub" style="color:var(--muted);font-size:12.5px">since ${esc(i.added_at)}${i.last ? ` · last: ${esc(i.last.verdict)} ${Math.round(i.last.score)}/100 (${esc(i.last.ts)})` : ""}</div></div>
      <button class="btn" data-unwatch="${esc(i.mint)}">Remove</button></div>`).join("")
      : '<p class="hint">Watchlist is empty.</p>';
  } else {
    const items = lsWatch();
    box.innerHTML = items.length ? items.map((i) => `<div class="watch-row">
      <div><strong>${esc(i.name || "")} ${i.symbol ? "(" + esc(i.symbol) + ")" : ""}</strong> <span class="mono">${esc(i.mint)}</span>
      <div class="sub" style="color:var(--muted);font-size:12.5px">${i.last ? `last: ${esc(i.last.verdict)} ${Math.round(i.last.score)}/100 · liquidity ${fmtUsd(i.last.reserve)} (${esc(i.last.ts)})` : "not checked yet"}</div></div>
      <button class="btn" data-unwatch="${esc(i.mint)}">Remove</button></div>`).join("")
      : '<p class="hint">Watchlist is empty (stored in this browser for the snapshot demo).</p>';
  }
  box.querySelectorAll("[data-unwatch]").forEach((b) => b.addEventListener("click", async () => {
    if (MODE === "api") await api("/api/watchlist", { remove: b.dataset.unwatch });
    else lsWatchSave(lsWatch().filter((i) => i.mint !== b.dataset.unwatch));
    renderWatch();
  }));
}

function wireWatchButtons(root) {
  root.querySelectorAll("[data-watch]").forEach((b) => b.addEventListener("click", async () => {
    await addWatch(b.dataset.watch);
    toast("Added to watchlist.");
  }));
}

async function addWatch(query) {
  if (MODE === "api") {
    await api("/api/watchlist", { mint: query });
  } else {
    const memo = await liveCheck(query, ($("#cgKeyInput").value || "").trim() || null);
    const items = lsWatch().filter((i) => i.mint !== memo.mint);
    items.push({ mint: memo.mint, name: memo.name, symbol: memo.symbol,
      last: { verdict: memo.verdict, score: memo.score, reserve: memo.total_reserve_usd,
        mint_authority: memo.mint_check.mint_authority, freeze_authority: memo.mint_check.freeze_authority,
        ts: memo.fetched_at } });
    lsWatchSave(items);
  }
  renderWatch();
}

async function runWatch() {
  const btn = $("#watchRunBtn");
  const box = $("#watchResults");
  btn.disabled = true;
  box.innerHTML = '<p class="hint"><span class="spin">◌</span> Re-checking watchlist…</p>';
  try {
    if (MODE === "api") {
      const { results } = await api("/api/watch/run", {});
      box.innerHTML = results.map((r) => `<div class="memo" style="margin-top:12px">
        <h2 style="font-size:17px">${esc(r.name)} (${esc(r.symbol)}) — ${esc(r.verdict)} · ${r.score}/100</h2>
        ${r.alerts.length ? r.alerts.map((a) => `<p class="alert">🚨 ${esc(a)}</p>`).join("") : '<p class="reason">No material change since the last check.</p>'}
        </div>`).join("") || '<p class="hint">Watchlist is empty.</p>';
    } else {
      const items = lsWatch();
      const out = [];
      for (const item of items) {
        const memo = await liveCheck(item.mint, ($("#cgKeyInput").value || "").trim() || null);
        const alerts = [];
        const prev = item.last;
        if (prev) {
          if (!prev.mint_authority && memo.mint_check.mint_authority) alerts.push("Mint authority appeared (was renounced) — supply can now be inflated.");
          if (!prev.freeze_authority && memo.mint_check.freeze_authority) alerts.push("Freeze authority appeared — holder accounts can now be frozen.");
          if (prev.reserve && memo.total_reserve_usd) {
            const chg = (memo.total_reserve_usd - prev.reserve) / prev.reserve * 100;
            if (chg <= -30) alerts.push(`Liquidity fell ${Math.abs(chg).toFixed(0)}% since ${prev.ts} (possible exit/drain).`);
            else if (chg >= 100) alerts.push(`Liquidity doubled (+${chg.toFixed(0)}%) since ${prev.ts}.`);
          }
          if (prev.score !== null && memo.score !== null) {
            const delta = memo.score - prev.score;
            if (delta <= -15) alerts.push(`Score dropped ${Math.abs(delta).toFixed(0)} points (${Math.round(prev.score)} → ${Math.round(memo.score)}).`);
            else if (delta >= 15) alerts.push(`Score rose ${delta.toFixed(0)} points (${Math.round(prev.score)} → ${Math.round(memo.score)}).`);
          }
          if (prev.verdict && prev.verdict !== memo.verdict) alerts.push(`Verdict changed: ${prev.verdict} → ${memo.verdict}.`);
        }
        item.last = { verdict: memo.verdict, score: memo.score, reserve: memo.total_reserve_usd,
          mint_authority: memo.mint_check.mint_authority, freeze_authority: memo.mint_check.freeze_authority, ts: memo.fetched_at };
        out.push(`<div class="memo" style="margin-top:12px"><h2 style="font-size:17px">${esc(memo.name)} (${esc(memo.symbol)}) — ${esc(memo.verdict)} · ${memo.score}/100</h2>
          ${alerts.length ? alerts.map((a) => `<p class="alert">🚨 ${esc(a)}</p>`).join("") : '<p class="reason">No material change since the last check.</p>'}</div>`);
      }
      lsWatchSave(items);
      box.innerHTML = out.join("") || '<p class="hint">Watchlist is empty.</p>';
    }
    renderWatch();
  } catch (e) {
    box.innerHTML = `<p class="hint" style="color:var(--bad)">Watch run failed: ${esc(e.message)}</p>`;
  } finally {
    btn.disabled = false;
  }
}

// ------------------------------------------------------------------ init
async function init() {
  try {
    const status = await api("/api/status");
    MODE = "api";
    $("#modeBadge").textContent = status.mode;
    const scout = await api("/api/scout");
    if (scout && !scout.empty) renderScout(scout);
    else $("#scoutEmpty").classList.remove("hidden");
  } catch (e) {
    MODE = "snapshot";
    $("#modeBadge").textContent = "Snapshot demo · live check in-browser";
    $("#cgKeyRow").classList.remove("hidden");
    try {
      const r = await fetch("data/snapshot.json");
      snapshot = await r.json();
      renderScout(snapshot.scout);
      $("#snapshotBanner").classList.remove("hidden");
      $("#snapshotInfo").textContent = `Board recorded ${snapshot.generated_at} UTC from live CoinGecko + Solana data (${snapshot.scout.candidates_seen} candidates screened).`;
    } catch (e2) {
      $("#scoutEmpty").classList.remove("hidden");
    }
  }
  renderWatch();

  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.remove("active"));
    t.classList.add("active");
    document.querySelectorAll(".tabpane").forEach((p) => p.classList.add("hidden"));
    $("#tab-" + t.dataset.tab).classList.remove("hidden");
  }));
  $("#runScoutBtn").addEventListener("click", runScout);
  $("#checkForm").addEventListener("submit", (ev) => {
    ev.preventDefault();
    const q = $("#checkInput").value.trim();
    if (q) doCheck(q);
  });
  $("#watchForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const q = $("#watchInput").value.trim();
    if (!q) return;
    try { await addWatch(q); $("#watchInput").value = ""; toast("Added to watchlist."); }
    catch (e) { toast("Could not add: " + e.message, 6000); }
  });
  $("#watchRunBtn").addEventListener("click", runWatch);
  $("#memoClose").addEventListener("click", closeMemo);
  $("#memoModal").addEventListener("click", (ev) => { if (ev.target === ev.currentTarget) closeMemo(); });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") closeMemo(); });
}

document.addEventListener("DOMContentLoaded", init);
