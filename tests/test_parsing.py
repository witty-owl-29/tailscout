"""Parsing tests against recorded live API responses (tests/fixtures).

Run: python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tailscout.coingecko import KNOWN_QUOTES, Pool, TokenInfo
from tailscout.scout import _candidate_mint

FIXTURES = Path(__file__).parent / "fixtures"
BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


class TestTokenParsing(unittest.TestCase):
    def test_bonk_token(self) -> None:
        payload = load("bonk_token.json")
        info = TokenInfo.from_payload(payload["data"], "test", "2026-12-01T00:00:00Z")
        self.assertEqual(info.address, BONK)
        self.assertEqual(info.symbol.lower(), "bonk")
        self.assertIsNotNone(info.price_usd)
        self.assertGreater(info.total_reserve_usd, 0)
        self.assertIsNotNone(info.total_supply)
        self.assertEqual(info.coingecko_coin_id, "bonk")


class TestPoolParsing(unittest.TestCase):
    def test_bonk_pools(self) -> None:
        payload = load("bonk_pools.json")
        pools = [Pool.from_payload(p, "test", "t") for p in payload["data"]]
        self.assertGreater(len(pools), 5)
        main = max(pools, key=lambda p: p.reserve_usd or 0)
        self.assertEqual(main.base_token, BONK)
        self.assertIn(main.quote_token, KNOWN_QUOTES)
        self.assertIn("h24", main.price_change)
        self.assertIn("h24", main.transactions)
        self.assertIsNotNone(main.transactions["h24"]["buyers"])

    def test_pool_detail_locked_liquidity(self) -> None:
        payload = load("bonk_pool_info.json")
        pool = Pool.from_payload(payload["data"], "test", "t")
        self.assertTrue(pool.address)
        self.assertIsNotNone(pool.locked_liquidity_pct)

    def test_new_pools_candidates(self) -> None:
        payload = load("new_pools.json")
        pools = [Pool.from_payload(p, "test", "t") for p in payload["data"]]
        self.assertGreater(len(pools), 0)
        candidates = [c for c in (_candidate_mint(p) for p in pools) if c]
        self.assertGreater(len(candidates), 0)
        # A candidate is never a known quote asset (SOL/USDC/USDT).
        for cand in candidates:
            self.assertNotIn(cand, KNOWN_QUOTES)


if __name__ == "__main__":
    unittest.main()
