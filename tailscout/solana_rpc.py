"""Solana JSON-RPC client (read-only): mint/freeze authority + holder checks.

Holder concentration uses getTokenLargestAccounts when the RPC allows it
(most free public endpoints restrict that method). When it is blocked the
check reports itself unavailable and the scoring layer falls back to
activity-breadth proxies from CoinGecko pool data. An optional Helius API
key (HELIUS_API_KEY) enables true top-holder analysis via the DAS API.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from .config import Config
from .http_client import HttpClient

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"

# Well-known AMM program ids: a largest-account whose authority is one of
# these is almost certainly a liquidity pool vault, not a whale wallet.
AMM_PROGRAMS = {
    "675kPX9MHTjS2zt1qfr1NYHuzeLXfQM9H24wFSUt1Mp8": "Raydium AMM v4",
    "CAMMCzo5YL8w4VFF8KVHrK22GGUsp5VTaW7grrKgrWqK": "Raydium CLMM",
    "CPMMoo8L3F4NbTegBCKVNunggL7H1ZpdTHKxQB5qKP1C": "Raydium CPMM",
    "whirLbMiicVdio4qvUfM5KAg6Ct8VwpYzGff3uctyCc": "Orca Whirlpool",
    "LBUZKhRxPF3XUpBCjp4YzTKgLccjZhTSDM9YuVaPwxo": "Meteora DLMM",
    "Eo7WjKq67rjJQSZxS6z3YkapzY3eMj6Xy8X5EQVn5UaB": "Meteora Pools",
    "pAMMBay6oceH9fJKBRHGP5D4bD4sWpmSwMn52FMfXEA": "PumpSwap",
    "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P": "Pump.fun",
}


@dataclass
class MintCheck:
    address: str
    ok: bool = False
    program: str = ""            # spl-token | token-2022 | other
    decimals: Optional[int] = None
    supply_ui: Optional[float] = None
    mint_authority: Optional[str] = None   # None = renounced
    freeze_authority: Optional[str] = None  # None = none set
    extensions: list = field(default_factory=list)
    error: str = ""
    fetched_at: str = ""


@dataclass
class HolderCheck:
    address: str
    ok: bool = False
    method: str = ""             # largest-accounts | helius-das | unavailable
    top1_pct: Optional[float] = None        # largest non-AMM holder, % of supply
    top10_pct: Optional[float] = None       # top 10 non-AMM holders, % of supply
    largest_is_amm: bool = False
    amm_share_pct: Optional[float] = None   # share held by AMM vaults in sample
    holders_sampled: int = 0
    error: str = ""
    fetched_at: str = ""


class SolanaRpc:
    def __init__(self, config: Config, http: HttpClient) -> None:
        self._urls = [config.solana_rpc_url, *config.solana_rpc_fallbacks]
        self._helius_key = config.helius_api_key
        self._http = http
        self._id = 0

    def _call(self, method: str, params: list) -> tuple[Any, str, str]:
        """JSON-RPC call with endpoint fallback on 429/5xx/connection errors."""
        self._id += 1
        payload = {"jsonrpc": "2.0", "id": self._id, "method": method, "params": params}
        last_err, last_at = "", ""
        for url in self._urls:
            res = self._http.post_json(url, payload, retries=2)
            last_at = res.fetched_at
            if res.ok and isinstance(res.data, dict):
                if res.data.get("error"):
                    return None, f"rpc error: {res.data['error']}", res.fetched_at
                return res.data.get("result"), "", res.fetched_at
            last_err = res.error or f"HTTP {res.status}"
            if res.status not in (429, 500, 502, 503, 0) and "network" not in last_err:
                break
        return None, last_err, last_at

    # -- mint -------------------------------------------------------------
    def mint_check(self, mint: str) -> MintCheck:
        result, err, fetched_at = self._call(
            "getAccountInfo", [mint, {"encoding": "jsonParsed"}]
        )
        chk = MintCheck(address=mint, fetched_at=fetched_at)
        if err or not isinstance(result, dict) or not result.get("value"):
            chk.error = err or "mint account not found"
            return chk
        value = result["value"]
        owner = value.get("owner", "")
        chk.program = (
            "spl-token" if owner == TOKEN_PROGRAM
            else "token-2022" if owner == TOKEN_2022_PROGRAM
            else owner
        )
        parsed = ((value.get("data", {}) or {}).get("parsed", {}) or {})
        info = parsed.get("info", {}) or {}
        if parsed.get("type") != "mint":
            chk.error = f"account is not a mint (type={parsed.get('type')})"
            return chk
        chk.decimals = info.get("decimals")
        chk.mint_authority = info.get("mintAuthority")
        chk.freeze_authority = info.get("freezeAuthority")
        supply_raw = info.get("supply")
        if supply_raw is not None and chk.decimals is not None:
            try:
                chk.supply_ui = int(supply_raw) / (10 ** int(chk.decimals))
            except (TypeError, ValueError):
                chk.supply_ui = None
        for ext in info.get("extensions", []) or []:
            if isinstance(ext, dict) and ext.get("extension"):
                chk.extensions.append(str(ext["extension"]))
        chk.ok = True
        return chk

    # -- holders ----------------------------------------------------------
    def holder_check(self, mint: str, supply_ui: Optional[float]) -> HolderCheck:
        chk = HolderCheck(address=mint)
        if not supply_ui:
            supply_res, serr, _ = self._call("getTokenSupply", [mint])
            if not serr and isinstance(supply_res, dict):
                supply_ui = (supply_res.get("value", {}) or {}).get("uiAmount")
        if self._helius_key:
            das = self._holder_check_helius(mint, supply_ui)
            if das.ok:
                return das
        result, err, fetched_at = self._call("getTokenLargestAccounts", [mint])
        chk.fetched_at = fetched_at
        if err or not isinstance(result, dict) or not result.get("value"):
            chk.method = "unavailable"
            chk.error = err or "largest accounts unavailable on this RPC"
            return chk
        accounts = result["value"][:20]
        chk.holders_sampled = len(accounts)
        if not supply_ui:
            chk.method = "unavailable"
            chk.error = "supply unknown; cannot compute concentration"
            return chk
        amm_flags = self._classify_accounts([a.get("address", "") for a in accounts])
        non_amm: list[float] = []
        amm_total = 0.0
        for idx, entry in enumerate(accounts):
            amount = entry.get("uiAmount")
            if amount is None:
                continue
            if amm_flags[idx]:
                amm_total += float(amount)
                if idx == 0:
                    chk.largest_is_amm = True
            else:
                non_amm.append(float(amount))
        non_amm.sort(reverse=True)
        if non_amm:
            chk.top1_pct = 100.0 * non_amm[0] / supply_ui
            chk.top10_pct = 100.0 * sum(non_amm[:10]) / supply_ui
        chk.amm_share_pct = 100.0 * amm_total / supply_ui if amm_total else 0.0
        chk.method = "largest-accounts"
        chk.ok = True
        return chk

    def _holder_check_helius(self, mint: str, supply_ui: Optional[float]) -> HolderCheck:
        chk = HolderCheck(address=mint, method="helius-das")
        url = f"https://mainnet.helius-rpc.com/?api-key={self._helius_key}"
        self._id += 1
        res = self._http.post_json(
            url,
            {
                "jsonrpc": "2.0", "id": self._id, "method": "getTokenAccounts",
                "params": {
                    "mint": mint, "limit": 1000,
                    "sortBy": {"sortBy": "amount", "sortDirection": "desc"},
                },
            },
            retries=2,
        )
        chk.fetched_at = res.fetched_at
        if not res.ok or not isinstance(res.data, dict):
            chk.error = res.error or "helius DAS request failed"
            return chk
        rows = ((res.data.get("result", {}) or {}).get("token_accounts", []) or [])
        if not rows or not supply_ui:
            chk.error = "helius DAS returned no accounts or supply unknown"
            return chk
        owners = [r.get("owner", "") for r in rows[:20]]
        programs = self._owner_programs(owners)
        non_amm: list[float] = []
        amm_total = 0.0
        for idx, row in enumerate(rows[:20]):
            amount = row.get("amount")
            if amount is None:
                continue
            amount = float(amount)
            if programs[idx] in AMM_PROGRAMS:
                amm_total += amount
                if idx == 0:
                    chk.largest_is_amm = True
            else:
                non_amm.append(amount)
        non_amm.sort(reverse=True)
        if non_amm:
            chk.top1_pct = 100.0 * non_amm[0] / supply_ui
            chk.top10_pct = 100.0 * sum(non_amm[:10]) / supply_ui
        chk.amm_share_pct = 100.0 * amm_total / supply_ui if amm_total else 0.0
        chk.holders_sampled = len(rows)
        chk.ok = True
        return chk

    # -- batch classification helpers --------------------------------------
    def _multiple(self, addresses: list[str], parsed: bool) -> list:
        params: list = [addresses, {"encoding": "jsonParsed" if parsed else "base64"}]
        result, err, _ = self._call("getMultipleAccounts", params)
        if err or not isinstance(result, dict):
            return [None] * len(addresses)
        return result.get("value", []) or [None] * len(addresses)

    def _classify_accounts(self, token_accounts: list[str]) -> list[bool]:
        """True where the token account's authority belongs to a known AMM."""
        values = self._multiple(token_accounts, parsed=True)
        authorities: list[str] = []
        for v in values:
            auth = ""
            if isinstance(v, dict):
                parsed = ((v.get("data", {}) or {}).get("parsed", {}) or {})
                auth = (parsed.get("info", {}) or {}).get("owner", "") or ""
            authorities.append(auth)
        programs = self._owner_programs(authorities)
        return [p in AMM_PROGRAMS for p in programs]

    def _owner_programs(self, accounts: list[str]) -> list[str]:
        values = self._multiple(accounts, parsed=False)
        out: list[str] = []
        for v in values:
            out.append(v.get("owner", "") if isinstance(v, dict) else "")
        return out
