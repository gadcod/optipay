"""End-to-End FastAPI API Tests (Student 2). Run with: pytest tests/test_api_e2e.py"""
import os
import tempfile
import unittest

# Use an isolated temporary SQLite DB for tests
_tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp_db.name}"

try:
    from fastapi.testclient import TestClient
    from backend.main import app
    from backend.seed_db import init_and_seed
    HAS_FASTAPI = True
except ImportError:
    HAS_FASTAPI = False


@unittest.skipUnless(HAS_FASTAPI, "FastAPI / SQLAlchemy / httpx required for E2E API tests")
class TestOptiPayAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        init_and_seed()
        cls.client = TestClient(app)

    def test_health_and_catalog_autocomplete(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertGreaterEqual(r.json()["merchants_count"], 100)

        r2 = self.client.get("/api/catalog/merchants?q=טרמינל")
        self.assertEqual(r2.status_code, 200)
        ids = [m["id"] for m in r2.json()["items"]]
        self.assertIn("terminal_x", ids)

    def test_ingest_wallet_optimize_and_confirm_atomic(self):
        # 1. Smart Ingest SMS
        sms = "קיבלת מתנה! שובר BuyMe ALL בסכום 250 ₪. קוד שובר: BM-777111. בתוקף עד 01/09/2027"
        ing = self.client.post("/api/ingest/text", json={"text": sms})
        self.assertEqual(ing.status_code, 200)
        self.assertEqual(ing.json()["card_template_id"], "buyme_all")

        # 2. Optimize Terminal X (185 ILS -> triggers Cart-Padding alert!)
        opt = self.client.post("/api/optimize", json={"merchant_id": "terminal_x", "amount": 185, "channel": "online"})
        self.assertEqual(opt.status_code, 200)
        body = opt.json()
        self.assertEqual(body["status"], "optimal")
        self.assertIsNotNone(body["cart_padding_alert"])
        self.assertTrue(body["explanation"])

        # 3. Confirm payment atomically
        conf = self.client.post("/api/transactions/confirm", json={
            "merchant_id": body["merchant_id"],
            "channel": "online",
            "original_amount": body["original_amount"],
            "net_cash_paid": body["net_cash_out_of_pocket"],
            "direct_savings": body["total_direct_savings"],
            "cashback_earned": body["total_cashback"],
            "steps": body["steps"],
        })
        self.assertEqual(conf.status_code, 200)
        self.assertEqual(conf.json()["status"], "confirmed")

        # 4. Dashboard reflects transaction
        dash = self.client.get("/api/dashboard")
        self.assertEqual(dash.status_code, 200)
        self.assertGreaterEqual(dash.json()["kpis"]["transactions_count"], 6)

    def test_lookahead_endpoint(self):
        r = self.client.post("/api/optimize/plan", json={
            "purchases": [
                {"merchant_id": "fox", "amount": 200, "channel": "physical", "day_offset": 0},
                {"merchant_id": "landwer", "amount": 180, "channel": "physical", "day_offset": 2},
            ]
        })
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.json()["plans"]), 2)


if __name__ == "__main__":
    unittest.main()
