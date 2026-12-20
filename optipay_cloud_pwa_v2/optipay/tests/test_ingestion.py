"""Unit tests for SMS/OCR Parser, Entity Resolution, Cart-Padding & Explainability (Student 4)."""
import unittest

from ingestion.cart_padding import analyze_cart_padding
from ingestion.entity_resolution import EntityResolver
from ingestion.explainability import generate_explanation_he
from ingestion.ocr_parser import parse_voucher_image
from ingestion.sms_parser import parse_voucher_text
from solver.milp_solver import solve_payment
from solver.models import AssetCandidate, OptimizationRequest


class TestIngestionAndExplainability(unittest.TestCase):
    def test_entity_resolution_hebrew_english(self):
        resolver = EntityResolver()
        tid1, c1 = resolver.resolve_template("שובר ביימי אול חדש")
        self.assertEqual(tid1, "buyme_all")
        self.assertGreaterEqual(c1, 0.85)

        mid1, c2 = resolver.resolve_merchant("קנייה באתר TerminalX")
        self.assertEqual(mid1, "terminal_x")
        self.assertGreaterEqual(c2, 0.85)

    def test_israeli_sms_samples(self):
        cases = [
            (
                "קיבלת מתנה! שובר BuyMe ALL בסכום 250 ₪. קוד שובר: BM-882914. בתוקף עד 15/06/2027",
                "gift_card", "buyme_all", 250.0, "2027-06-15", "BM-882914",
            ),
            (
                "שלום! מצורף תו הזהב על סך 400 ש״ח למימוש בשופרסל. קוד: 4580-1122-3344 תוקף 31.12.2026",
                "gift_card", "tav_hazahav", 400.0, "2026-12-31", "4580-1122-3344",
            ),
            (
                "הטבה בלעדית ל-Terminal X! קופון 50 ש״ח בקנייה מעל 200 ש״ח. קוד קופון: TX50OFF עד 20/01/2027",
                "coupon", None, 50.0, "2027-01-20", "TX50OFF",
            ),
            (
                "Dream Card מתנה בשווי 300₪ מחכה לך! קוד מימוש: DR993012 בתוקף עד 01/03/2027",
                "gift_card", "dream_card", 300.0, "2027-03-01", "DR993012",
            ),
            (
                "קופון 20% הנחה ברשת FOX בקנייה מעל 150 ₪! קוד: FOX20SAVE בתוקף עד 10/05/2027",
                "coupon", None, 20.0, "2027-05-10", "FOX20SAVE",
            ),
        ]
        for text, exp_type, exp_tpl, exp_bal, exp_date, exp_code in cases:
            r = parse_voucher_text(text)
            self.assertEqual(r.asset_type, exp_type, msg=text)
            self.assertEqual(r.card_template_id, exp_tpl, msg=text)
            self.assertEqual(r.balance, exp_bal, msg=text)
            self.assertEqual(r.expiry_date, exp_date, msg=text)
            self.assertEqual(r.code, exp_code, msg=text)

    def test_ocr_fallback_handles_utf8_mock(self):
        payload = "שובר BuyMe ALL בסכום 180 ₪ קוד BM102030 תוקף 01/08/2027".encode("utf-8")
        res = parse_voucher_image(payload)
        self.assertEqual(res.card_template_id, "buyme_all")
        self.assertEqual(res.balance, 180.0)
        self.assertTrue(res.needs_user_review)

    def test_cart_padding_triggers_on_net_cost_drop(self):
        req = OptimizationRequest(
            merchant_id="terminal_x",
            amount=185.0,
            channel="online",
            candidates=[
                AssetCandidate(id="cpn", name="קופון 50 ש״ח מעל 200", asset_type="coupon", balance=50, discount_type="fixed", discount_value=50, min_spend=200, days_to_expiry=10),
                AssetCandidate(id="gc", name="Dream Card", asset_type="gift_card", card_template_id="dream_card", balance=250, days_to_expiry=10),
                AssetCandidate(id="cc", name="Max Back", asset_type="credit_card", card_template_id="max_back", balance=50000, cashback_rate=0.015),
            ],
        )
        base_res = solve_payment(req)
        alert = analyze_cart_padding(req, base_res)
        self.assertIsNotNone(alert)
        self.assertTrue(alert["triggered"])
        self.assertAlmostEqual(alert["add_amount"], 15.0, places=2)
        self.assertAlmostEqual(alert["net_savings_after_adding"], 35.0, places=2)

    def test_explainability_returns_hebrew_justification(self):
        req = OptimizationRequest(
            merchant_id="fox",
            amount=180.0,
            channel="physical",
            candidates=[
                AssetCandidate(id="gc_exp", name="Dream Card", asset_type="gift_card", card_template_id="dream_card", balance=200, days_to_expiry=6),
                AssetCandidate(id="gc_liq", name="BuyMe ALL", asset_type="gift_card", card_template_id="buyme_all", balance=300, days_to_expiry=120),
                AssetCandidate(id="cc", name="Max Back", asset_type="credit_card", card_template_id="max_back", balance=50000, cashback_rate=0.015),
            ],
        )
        res = solve_payment(req)
        exp = generate_explanation_he(req, res)
        self.assertIn("Dream Card", exp)
        self.assertGreater(len(exp), 30)


if __name__ == "__main__":
    unittest.main()
