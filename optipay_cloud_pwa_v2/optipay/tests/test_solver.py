"""Unit tests for OptiPay MILP Solver, Liquidity Scoring & Multi-Period Lookahead (Student 1)."""
import unittest

from data.catalog_loader import get_catalog
from solver.liquidity import compute_global_liquidity, compute_personalized_liquidity
from solver.lookahead_solver import solve_lookahead_plan
from solver.milp_solver import solve_payment
from solver.models import (
    ArbitrageOfferCandidate,
    AssetCandidate,
    LookaheadRequest,
    MutualExclusion,
    OptimizationRequest,
    PlannedPurchase,
)


class TestMILPSolver(unittest.TestCase):
    def setUp(self):
        self.cat = get_catalog()

    def test_graph_and_personalized_liquidity_ordering(self):
        liq_buyme = compute_global_liquidity("gift_card", "buyme_all", catalog=self.cat)
        liq_castro = compute_global_liquidity("gift_card", "castro_gift", catalog=self.cat)
        liq_single = compute_global_liquidity("gift_card", None, single_merchant_id="castro", catalog=self.cat)
        liq_cash = compute_global_liquidity("credit_card", "max_back", catalog=self.cat)

        self.assertLess(liq_single, liq_castro)
        self.assertLess(liq_castro, liq_buyme)
        self.assertLess(liq_buyme, liq_cash)

        # Personalized liquidity drops when user mostly shops outside voucher's coverage
        history_supermarket_heavy = {"shufersal": 30, "rami_levy": 20, "castro": 1}
        p_liq_castro = compute_personalized_liquidity(
            "gift_card", "castro_gift", None, history_supermarket_heavy, catalog=self.cat
        )
        self.assertLess(p_liq_castro, liq_castro)

    def test_prefers_expiring_and_less_liquid_gift_card(self):
        req = OptimizationRequest(
            merchant_id="fox",
            amount=150.0,
            channel="physical",
            candidates=[
                AssetCandidate(id="gc_buyme", name="BuyMe ALL", asset_type="gift_card", card_template_id="buyme_all", balance=300, days_to_expiry=120),
                AssetCandidate(id="gc_dream", name="Dream Card", asset_type="gift_card", card_template_id="dream_card", balance=200, days_to_expiry=7),
                AssetCandidate(id="cc_1", name="Max Back", asset_type="credit_card", card_template_id="max_back", balance=50000, cashback_rate=0.015),
            ],
        )
        res = solve_payment(req, self.cat)
        self.assertEqual(res.status, "optimal")
        self.assertEqual(res.steps[0].asset_id, "gc_dream")
        self.assertAlmostEqual(res.steps[0].amount_applied, 150.0, places=2)
        self.assertIsNotNone(res.runner_up)

    def test_mutual_exclusion_prevents_double_dipping(self):
        req = OptimizationRequest(
            merchant_id="fox",
            amount=300.0,
            channel="physical",
            candidates=[
                AssetCandidate(id="cpn1", name="קופון 50 ₪", asset_type="coupon", balance=50, discount_type="fixed", discount_value=50, min_spend=200, days_to_expiry=10),
                AssetCandidate(id="cpn2", name="קופון 30 ₪", asset_type="coupon", balance=30, discount_type="fixed", discount_value=30, min_spend=100, days_to_expiry=5),
                AssetCandidate(id="gc_hever", name="חבר של קבע", asset_type="gift_card", card_template_id="hever_keva", balance=250, days_to_expiry=60),
                AssetCandidate(id="cc1", name="Max Back", asset_type="credit_card", card_template_id="max_back", balance=50000, cashback_rate=0.015),
            ],
            exclusions=[
                MutualExclusion(asset_id_a="cpn1", asset_id_b="cpn2"),
                MutualExclusion(asset_id_a="cpn1", asset_id_b="gc_hever"),
                MutualExclusion(asset_id_a="cpn2", asset_id_b="gc_hever"),
            ],
        )
        res = solve_payment(req, self.cat)
        used = {s.asset_id for s in res.steps}
        self.assertFalse({"cpn1", "cpn2"}.issubset(used))
        self.assertFalse({"cpn1", "gc_hever"}.issubset(used))
        self.assertFalse({"cpn2", "gc_hever"}.issubset(used))

    def test_tiered_credit_card_monthly_cap(self):
        # Card A gives 3% up to 100 ILS remaining cap, then 0%; Card B gives 1.5% with plenty of cap
        req = OptimizationRequest(
            merchant_id="shufersal",
            amount=300.0,
            channel="physical",
            candidates=[
                AssetCandidate(id="cc_capped", name="Shufersal CC", asset_type="credit_card", card_template_id="shufersal_credit", balance=50000, cashback_rate=0.035, monthly_cap=4000, monthly_spent=3900, over_cap_rate=0.0),
                AssetCandidate(id="cc_open", name="Cal FixBack", asset_type="credit_card", card_template_id="cal_fixback", balance=50000, cashback_rate=0.02, monthly_cap=5000, monthly_spent=1000, over_cap_rate=0.005),
            ],
        )
        res = solve_payment(req, self.cat)
        self.assertEqual(res.status, "optimal")
        # Optimal splits: 100 on cc_capped (3.50 cashback) + 200 on cc_open (4.00 cashback) = 7.50 total!
        self.assertAlmostEqual(res.total_cashback, 7.50, places=2)
        by_id = {s.asset_id: s.amount_applied for s in res.steps}
        self.assertAlmostEqual(by_id.get("cc_capped", 0.0), 100.0, places=1)
        self.assertAlmostEqual(by_id.get("cc_open", 0.0), 200.0, places=1)

    def test_club_arbitrage_beats_plain_credit_card(self):
        req = OptimizationRequest(
            merchant_id="golf",
            amount=250.0,
            channel="physical",
            candidates=[
                AssetCandidate(id="cc1", name="Max Back", asset_type="credit_card", card_template_id="max_back", balance=50000, cashback_rate=0.015),
            ],
            arbitrage_offers=[
                ArbitrageOfferCandidate(
                    offer_id="htz_golf", club_id="hitechzone", club_name_he="הייטקזון",
                    card_template_id="golf_gift", template_name_he="גיפטקארד גולף",
                    discount_rate=0.20, min_amount=100, max_amount=800,
                )
            ],
        )
        res = solve_payment(req, self.cat)
        self.assertEqual(res.steps[0].asset_type, "arbitrage_voucher")
        self.assertAlmostEqual(res.total_direct_savings, 50.0, places=2)
        self.assertAlmostEqual(res.net_cash_out_of_pocket, 200.0, places=2)

    def test_dust_penalty_avoids_tiny_leftover(self):
        # Purchase 200 ILS; card has 205 ILS (would leave 5 ILS dust vs draining an exact 200 ILS card)
        req = OptimizationRequest(
            merchant_id="fox",
            amount=200.0,
            channel="physical",
            candidates=[
                AssetCandidate(id="gc_205", name="Dream 205", asset_type="gift_card", card_template_id="dream_card", balance=205, days_to_expiry=40),
                AssetCandidate(id="gc_200", name="Dream 200", asset_type="gift_card", card_template_id="dream_card", balance=200, days_to_expiry=40),
                AssetCandidate(id="cc1", name="Visa", asset_type="credit_card", card_template_id="regular_visa", balance=50000, cashback_rate=0.0),
            ],
        )
        res = solve_payment(req, self.cat)
        self.assertEqual(res.steps[0].asset_id, "gc_200")
        self.assertEqual(res.score_breakdown.dust_penalty, 0.0)

    def test_multi_period_lookahead(self):
        # Day 0: Fox (200) — accepts Dream Card & BuyMe ALL
        # Day 2: Landwer (200) — accepts ONLY BuyMe ALL (not Dream Card!)
        wallet = [
            AssetCandidate(id="gc_buyme", name="BuyMe ALL", asset_type="gift_card", card_template_id="buyme_all", balance=200, days_to_expiry=60),
            AssetCandidate(id="gc_dream", name="Dream Card", asset_type="gift_card", card_template_id="dream_card", balance=200, days_to_expiry=60),
            AssetCandidate(id="cc1", name="Regular", asset_type="credit_card", card_template_id="regular_visa", balance=50000, cashback_rate=0.0),
        ]
        req = LookaheadRequest(
            wallet_assets=wallet,
            purchases=[
                PlannedPurchase(purchase_id="p1", day_offset=0, merchant_id="fox", amount=200.0, valid_asset_ids=["gc_buyme", "gc_dream", "cc1"]),
                PlannedPurchase(purchase_id="p2", day_offset=2, merchant_id="landwer", amount=200.0, valid_asset_ids=["gc_buyme", "cc1"]),
            ],
        )
        res = solve_lookahead_plan(req, self.cat)
        self.assertEqual(res.status, "optimal")
        self.assertEqual(res.plans[0].steps[0].asset_id, "gc_dream")
        self.assertEqual(res.plans[1].steps[0].asset_id, "gc_buyme")


if __name__ == "__main__":
    unittest.main()
