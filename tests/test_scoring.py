"""Python-side parity + scoring behavior tests.

Run: python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tailscout.scoring import _interp, fmt_age, fmt_usd, score_dossier
from tests.gen_parity import build_dossier

FIXTURES = Path(__file__).parent / "fixtures"


class TestParity(unittest.TestCase):
    def test_cases_match_expected(self) -> None:
        cases = json.loads((FIXTURES / "parity_cases.json").read_text())
        for case in cases:
            with self.subTest(case=case["name"]):
                report = score_dossier(build_dossier(case["dossier"]))
                exp = case["expected"]
                self.assertEqual(report.total, exp["total"])
                self.assertEqual(report.verdict, exp["verdict"])
                self.assertAlmostEqual(report.confidence, exp["confidence"], places=2)
                self.assertEqual(len(report.vetoes), exp["vetoes"])
                for sub in report.subscores:
                    got = round(sub.score, 1) if sub.score is not None else None
                    self.assertEqual(got, exp["subscores"][sub.name], sub.name)


class TestScoringPrimitives(unittest.TestCase):
    def test_interp(self) -> None:
        table = [(0, 0), (10, 100), (20, 100)]
        self.assertEqual(_interp(-5, table), 0)
        self.assertEqual(_interp(5, table), 50)
        self.assertEqual(_interp(15, table), 100)
        self.assertEqual(_interp(99, table), 100)

    def test_fmt_usd_subcent(self) -> None:
        self.assertEqual(fmt_usd(0.0000022055), "$0.0000022055")
        self.assertEqual(fmt_usd(1_390_000), "$1.39M")
        self.assertEqual(fmt_usd(17_151), "$17,151")
        self.assertEqual(fmt_usd(None), "n/a")

    def test_fmt_age(self) -> None:
        self.assertEqual(fmt_age(0.15), "9m")
        self.assertEqual(fmt_age(30), "30.0h")
        self.assertEqual(fmt_age(24 * 10), "10.0d")


class TestVetoSemantics(unittest.TestCase):
    """Vetoes must override attractive numeric scores."""

    def _case(self, name: str) -> dict:
        cases = json.loads((FIXTURES / "parity_cases.json").read_text())
        return next(c for c in cases if c["name"] == name)["dossier"]

    def test_live_mint_thin_market_is_avoid(self) -> None:
        report = score_dossier(build_dossier(self._case("rug-setup")))
        self.assertEqual(report.verdict, "Avoid")
        self.assertTrue(any("rug setup" in v for v in report.vetoes))

    def test_thin_liquidity_floor(self) -> None:
        report = score_dossier(build_dossier(self._case("thin-liquidity")))
        self.assertEqual(report.verdict, "Avoid")

    def test_whale_caps_at_caution(self) -> None:
        report = score_dossier(build_dossier(self._case("whale-dominated")))
        self.assertGreaterEqual(report.total, 70)  # numeric score is high…
        self.assertEqual(report.verdict, "Caution")  # …but the cap wins

    def test_fresh_pool_caps_at_mixed(self) -> None:
        report = score_dossier(build_dossier(self._case("fresh-launch")))
        self.assertEqual(report.verdict, "Watch — mixed")
        momentum = next(s for s in report.subscores if s.name == "Momentum quality")
        self.assertLessEqual(momentum.score, 55)

    def test_proxy_distribution_reduces_confidence(self) -> None:
        report = score_dossier(build_dossier(self._case("fresh-launch")))
        dist = next(s for s in report.subscores if s.name == "Distribution breadth")
        self.assertTrue(dist.partial)
        self.assertLess(report.confidence, 1.0)

    def test_no_data_is_honest(self) -> None:
        report = score_dossier(build_dossier(self._case("no-data")))
        self.assertIsNone(report.total)
        self.assertEqual(report.verdict, "Insufficient data")

    def test_comparables_add_reasons_without_changing_score(self) -> None:
        spec = self._case("mature-clean")
        plain = score_dossier(build_dossier(spec))
        dossier = build_dossier(spec)
        dossier.comparables = [
            {"id": "official-trump", "symbol": "TRUMP", "name": "OFFICIAL TRUMP",
             "market_cap": 319_000_000, "price_change_24h": 51.0},
            {"id": "dogwifcoin", "symbol": "WIF", "name": "dogwifhat",
             "market_cap": 139_000_000, "price_change_24h": 1.1},
        ]
        dossier.category_name = "Solana Meme"
        with_comp = score_dossier(dossier)
        self.assertEqual(plain.total, with_comp.total)
        context = next(s for s in with_comp.subscores if "context" in s.name)
        labels = [r.label for r in context.reasons]
        self.assertIn("Same-category comparables", labels)
        self.assertIn("Relative strength", labels)


if __name__ == "__main__":
    unittest.main()
