"""Unit tests for Global Catalog bipartite graph & ETL scraper (Student 3)."""
import unittest

from data.catalog_loader import get_catalog
from data.scraper_etl import run_demo_etl
from data.synthetic_generator import generate_scenario


class TestCatalogAndETL(unittest.TestCase):
    def setUp(self):
        self.cat = get_catalog()

    def test_catalog_scale_and_integrity(self):
        self.assertGreaterEqual(len(self.cat.merchants), 100)
        self.assertGreaterEqual(len(self.cat.templates), 15)
        self.assertGreaterEqual(len(self.cat.edges), 500)
        self.assertGreaterEqual(len(self.cat.club_offers), 8)

    def test_channel_filtering_online_vs_physical(self):
        # Terminal X is online-only
        ok_online, _ = self.cat.is_accepted("dream_card", "terminal_x", "online")
        ok_phys, _ = self.cat.is_accepted("dream_card", "terminal_x", "physical")
        self.assertTrue(ok_online)
        self.assertFalse(ok_phys)

        # BuyMe ALL at Super-Pharm is physical-only
        ok_sp_phys, _ = self.cat.is_accepted("buyme_all", "super_pharm", "physical")
        ok_sp_online, _ = self.cat.is_accepted("buyme_all", "super_pharm", "online")
        self.assertTrue(ok_sp_phys)
        self.assertFalse(ok_sp_online)

    def test_mutual_exclusions_detected(self):
        cands = [
            {"id": "gc_hever", "asset_type": "gift_card", "card_template_id": "hever_keva"},
            {"id": "cpn_1", "asset_type": "coupon", "card_template_id": None},
            {"id": "cpn_2", "asset_type": "coupon", "card_template_id": None},
        ]
        pairs = self.cat.get_mutual_exclusions(cands)
        pair_sets = {frozenset((a, b)) for a, b, _ in pairs}
        self.assertIn(frozenset(("gc_hever", "cpn_1")), pair_sets)
        self.assertIn(frozenset(("cpn_1", "cpn_2")), pair_sets)

    def test_scraper_etl_demo(self):
        html = """
        <div class="brands">
          <span class="brand-name">FOX</span>
          <span class="brand-name">קסטרו</span>
          <span class="brand-name">Terminal X</span>
          <span class="brand-name">סופר-פארם</span>
        </div>
        """
        res = run_demo_etl(html, template_id="buyme_all", dry_run=True)
        self.assertEqual(set(res["matched_merchant_ids"]), {"fox", "castro", "terminal_x", "super_pharm"})

    def test_synthetic_generator_reproducible(self):
        s1 = generate_scenario(1, num_purchases=15, seed=42, catalog=self.cat)
        s2 = generate_scenario(1, num_purchases=15, seed=42, catalog=self.cat)
        self.assertEqual(len(s1.purchases), 15)
        self.assertEqual([p.merchant_id for p in s1.purchases], [p.merchant_id for p in s2.purchases])


if __name__ == "__main__":
    unittest.main()
