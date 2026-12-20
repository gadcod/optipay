"""Synthetic Wallet & Shopping Sequence Generator for Benchmarks (Student 3).

Generates realistic multi-month Israeli shopper wallets and transaction sequences
with expiration pressure, competing gift cards, monthly credit caps, and coupons.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from data.catalog_loader import CatalogGraph, get_catalog


@dataclass
class SyntheticAsset:
    id: str
    asset_type: str  # 'gift_card' | 'coupon' | 'credit_card'
    card_template_id: Optional[str]
    name: str
    balance: float
    days_to_expiry: Optional[int] = None
    allows_partial: bool = True
    single_merchant_id: Optional[str] = None
    # Coupon fields
    discount_type: Optional[str] = None  # 'percent' | 'fixed'
    discount_value: float = 0.0
    min_spend: float = 0.0
    # Credit card fields
    monthly_spent: float = 0.0


@dataclass
class SyntheticPurchase:
    day: int
    merchant_id: str
    amount: float
    channel: str  # 'online' | 'physical'


@dataclass
class SyntheticScenario:
    scenario_id: int
    wallet: List[SyntheticAsset]
    user_clubs: List[str]
    purchases: List[SyntheticPurchase]
    purchase_history_counts: Dict[str, int] = field(default_factory=dict)


GIFT_TEMPLATES_POOL = [
    ("buyme_all", (150, 500)),
    ("dream_card", (150, 400)),
    ("tav_hazahav", (200, 600)),
    ("golf_gift", (150, 350)),
    ("castro_gift", (150, 350)),
    ("azrieli_gift", (200, 500)),
    ("nofshonit", (150, 300)),
    ("buyme_chef", (150, 350)),
    ("wolt_gift", (100, 250)),
    ("hever_keva", (200, 500)),
]

CREDIT_TEMPLATES_POOL = [
    "max_back",
    "cal_fixback",
    "isracard_cashback_plus",
    "flycard_elal",
    "shufersal_credit",
]

CLUBS_POOL = ["hitechzone", "hever", "behazdaa", "max_exec", "poalim_wonder"]


def generate_scenario(
    scenario_id: int,
    num_purchases: int = 25,
    seed: Optional[int] = None,
    catalog: Optional[CatalogGraph] = None,
) -> SyntheticScenario:
    rng = random.Random(seed if seed is not None else scenario_id * 9973)
    cat = catalog or get_catalog()
    wallet: List[SyntheticAsset] = []

    # 1. Generate 4-7 gift cards with diverse expiry horizons (5 to 120 days)
    chosen_gifts = rng.sample(GIFT_TEMPLATES_POOL, k=rng.randint(4, 7))
    for idx, (tid, (lo, hi)) in enumerate(chosen_gifts):
        tpl = cat.templates[tid]
        # Force at least two cards to have urgent expiry (4-20 days) so expiration logic matters
        if idx < 2:
            dte = rng.randint(4, 22)
        else:
            dte = rng.randint(25, 150)
        bal = float(rng.choice(range(lo, hi + 1, 25)))
        wallet.append(SyntheticAsset(
            id=f"gc_{scenario_id}_{idx}",
            asset_type="gift_card",
            card_template_id=tid,
            name=tpl["name_he"],
            balance=bal,
            days_to_expiry=dte,
            allows_partial=bool(tpl.get("allows_partial", True)),
        ))

    # Add 1 single-store voucher with short expiry (classic liquidity vs expiry case)
    single_store_id = rng.choice(["fox", "castro", "golf", "super_pharm", "aroma", "landwer", "zara"])
    wallet.append(SyntheticAsset(
        id=f"gc_single_{scenario_id}",
        asset_type="gift_card",
        card_template_id=None,
        name=f"זיכוי חנות - {cat.merchants[single_store_id]['name_he']}",
        balance=float(rng.choice([100, 150, 200])),
        days_to_expiry=rng.randint(5, 30),
        allows_partial=rng.choice([True, False]),
        single_merchant_id=single_store_id,
    ))

    # 2. Generate 2-3 credit cards with varied monthly_spent (some near cap!)
    chosen_cc = rng.sample(CREDIT_TEMPLATES_POOL, k=rng.randint(2, 3))
    for idx, tid in enumerate(chosen_cc):
        tpl = cat.templates[tid]
        cap = tpl.get("monthly_cap") or 10000.0
        # 40% chance card is close to monthly cap
        if rng.random() < 0.4:
            spent = round(cap * rng.uniform(0.88, 0.99), 2)
        else:
            spent = round(cap * rng.uniform(0.1, 0.6), 2)
        wallet.append(SyntheticAsset(
            id=f"cc_{scenario_id}_{idx}",
            asset_type="credit_card",
            card_template_id=tid,
            name=tpl["name_he"],
            balance=100000.0,
            monthly_spent=spent,
        ))

    # Always include fallback regular credit card
    wallet.append(SyntheticAsset(
        id=f"cc_base_{scenario_id}",
        asset_type="credit_card",
        card_template_id="regular_visa",
        name=cat.templates["regular_visa"]["name_he"],
        balance=100000.0,
        monthly_spent=0.0,
    ))

    # 3. Generate 2-4 store coupons with min_spend thresholds
    popular_merchants = [
        "fox", "terminal_x", "castro", "golf", "zara", "super_pharm",
        "shufersal", "wolt", "landwer", "aroma", "ksp", "nike", "hoodies",
    ]
    for idx in range(rng.randint(2, 4)):
        mid = rng.choice(popular_merchants)
        is_pct = rng.random() < 0.5
        val = float(rng.choice([10, 15, 20])) if is_pct else float(rng.choice([30, 50, 75]))
        min_sp = float(rng.choice([150, 200, 250, 300]))
        wallet.append(SyntheticAsset(
            id=f"cpn_{scenario_id}_{idx}",
            asset_type="coupon",
            card_template_id=None,
            name=f"קופון {cat.merchants[mid]['name_he']} ({int(val)}{'%' if is_pct else ' ₪'})",
            balance=val,
            days_to_expiry=rng.randint(3, 35),
            single_merchant_id=mid,
            discount_type="percent" if is_pct else "fixed",
            discount_value=val,
            min_spend=min_sp,
        ))

    # 4. User clubs (1-2 clubs)
    user_clubs = rng.sample(CLUBS_POOL, k=rng.randint(1, 2))

    # 5. Purchase history & upcoming 30-day purchase sequence
    # Concentrate purchases on a realistic user subset of 14 merchants
    fav_merchants = list(set([single_store_id] + rng.sample(popular_merchants, k=8) + rng.sample(list(cat.merchants.keys()), k=5)))
    history_counts = {m: rng.randint(1, 12) for m in fav_merchants}

    purchases: List[SyntheticPurchase] = []
    for step in range(num_purchases):
        day = int((step / max(1, num_purchases - 1)) * 28)
        mid = rng.choice(fav_merchants)
        m_cat = cat.merchants[mid]["category"]
        if m_cat == "supermarket":
            amt = float(rng.choice(range(120, 550, 10)))
        elif m_cat == "restaurants":
            amt = float(rng.choice(range(60, 320, 10)))
        elif m_cat == "electronics":
            amt = float(rng.choice(range(200, 900, 20)))
        else:
            amt = float(rng.choice(range(100, 480, 10)))

        if mid in ("terminal_x", "wolt", "wolt_market"):
            channel = "online"
        else:
            channel = "online" if rng.random() < 0.25 else "physical"

        purchases.append(SyntheticPurchase(day=day, merchant_id=mid, amount=amt, channel=channel))

    return SyntheticScenario(
        scenario_id=scenario_id,
        wallet=wallet,
        user_clubs=user_clubs,
        purchases=purchases,
        purchase_history_counts=history_counts,
    )


def generate_benchmark_suite(num_scenarios: int = 100, purchases_per_scenario: int = 20) -> List[SyntheticScenario]:
    cat = get_catalog()
    return [
        generate_scenario(i, num_purchases=purchases_per_scenario, seed=2026 + i, catalog=cat)
        for i in range(num_scenarios)
    ]
