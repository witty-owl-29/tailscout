"""Configuration, read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _load_dotenv(path: str = ".env") -> None:
    """Minimal .env loader (no third-party deps). Existing env wins."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                os.environ.setdefault(key, value)
    except FileNotFoundError:
        pass


@dataclass
class Config:
    coingecko_api_key: str = ""
    # "pro" -> pro-api.coingecko.com (Analyst/Lite/Pro keys)
    # "demo" -> api.coingecko.com (Demo keys; also works keyless, throttled)
    coingecko_plan: str = "demo"
    solana_rpc_url: str = "https://api.mainnet-beta.solana.com"
    solana_rpc_fallbacks: tuple = ("https://solana-rpc.publicnode.com",)
    helius_api_key: str = ""  # optional: enables true top-holder analysis via DAS
    jupiter_price_url: str = "https://lite-api.jup.ag/price/v3"
    # Requests per minute budget for CoinGecko (conservative by default).
    coingecko_rpm: int = 12
    cache_path: str = ".tailscout-cache.sqlite3"
    state_path: str = ".tailscout-state.sqlite3"
    webhook_url: str = ""  # optional Telegram/Discord-style webhook for briefs
    http_timeout: float = 20.0

    @classmethod
    def from_env(cls) -> "Config":
        _load_dotenv()
        key = os.environ.get("COINGECKO_API_KEY", "").strip()
        plan = os.environ.get("COINGECKO_PLAN", "").strip().lower()
        if plan not in ("pro", "demo"):
            # Analyst/Lite/Pro keys are long; demo keys start with CG-.
            # Default: pro when a key exists, demo otherwise. Env can override.
            plan = "pro" if key else "demo"
        rpm = os.environ.get("COINGECKO_RPM", "").strip()
        return cls(
            coingecko_api_key=key,
            coingecko_plan=plan,
            solana_rpc_url=os.environ.get(
                "SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com"
            ).strip(),
            helius_api_key=os.environ.get("HELIUS_API_KEY", "").strip(),
            jupiter_price_url=os.environ.get(
                "JUPITER_PRICE_URL", "https://lite-api.jup.ag/price/v3"
            ).strip(),
            coingecko_rpm=int(rpm) if rpm.isdigit() else (300 if plan == "pro" and key else 12),
            cache_path=os.environ.get("TAILSCOUT_CACHE", ".tailscout-cache.sqlite3"),
            state_path=os.environ.get("TAILSCOUT_STATE", ".tailscout-state.sqlite3"),
            webhook_url=os.environ.get("TAILSCOUT_WEBHOOK_URL", "").strip(),
        )

    @property
    def coingecko_base(self) -> str:
        if self.coingecko_plan == "pro":
            return "https://pro-api.coingecko.com/api/v3"
        return "https://api.coingecko.com/api/v3"

    @property
    def mode_label(self) -> str:
        if self.coingecko_plan == "pro" and self.coingecko_api_key:
            return "CoinGecko Pro API (Analyst key)"
        if self.coingecko_api_key:
            return "CoinGecko Demo API (demo key)"
        return "CoinGecko Demo API (keyless, throttled)"
