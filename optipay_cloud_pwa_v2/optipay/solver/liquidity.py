"""Graph-Based Global and Personalized Liquidity Scoring (Student 1).

Computes liquidity L(i) in [0, 1] directly from the Global Catalog bipartite graph G = (C, M, E):
  - Global liquidity combines normalized merchant degree and category diversity.
  - Personalized liquidity weights covered merchants by the user's actual shopping history.
"""
from __future__ import annotations

import math
from typing import Dict, Optional

from data.catalog_loader import CatalogGraph, get_catalog


def compute_global_liquidity(
    asset_type: str,
    card_template_id: Optional[str],
    single_merchant_id: Optional[str] = None,
    catalog: Optional[CatalogGraph] = None,
) -> float:
    """Compute global versatility score L_global in [0, 1] from bipartite graph topology."""
    if asset_type == "credit_card":
        return 1.0  # Out-of-pocket cash / credit has maximum liquidity
    if asset_type == "coupon":
        return 0.02  # Single-use store coupon has minimal versatility

    cat = catalog or get_catalog()
    total_merchants = max(1, len(cat.merchants))
    total_categories = max(1, len(cat.all_categories))

    if card_template_id and card_template_id in cat.templates:
        covered_merchants = cat.get_accepted_merchants(card_template_id)
        covered_categories = cat.get_template_categories(card_template_id)
        # Concave log-scaled degree score so 60 stores vs 5 stores has clear separation
        degree_score = math.log1p(len(covered_merchants)) / math.log1p(total_merchants)
        category_score = len(covered_categories) / total_categories
        # Scale within [0.05, 0.85] so gift cards stay strictly below liquid cash (1.0)
        raw = 0.55 * degree_score + 0.45 * category_score
        return round(min(0.85, max(0.05, raw * 0.88)), 4)

    if single_merchant_id:
        return 0.04  # Single-store voucher: very low liquidity, prioritize burning it

    return 0.15


def compute_personalized_liquidity(
    asset_type: str,
    card_template_id: Optional[str],
    single_merchant_id: Optional[str],
    user_history_counts: Dict[str, int],
    catalog: Optional[CatalogGraph] = None,
    alpha: float = 0.55,
) -> float:
    """
    Blend global graph liquidity with user-specific shopping distribution.
    If a voucher covers 80 stores but the user only ever shops at 1 of them,
    its effective liquidity for this user drops significantly.
    """
    global_liq = compute_global_liquidity(asset_type, card_template_id, single_merchant_id, catalog)
    if asset_type in ("credit_card", "coupon") or not user_history_counts:
        return global_liq

    total_trips = sum(max(0, c) for c in user_history_counts.values())
    if total_trips <= 0:
        return global_liq

    cat = catalog or get_catalog()
    if card_template_id and card_template_id in cat.templates:
        covered = cat.get_accepted_merchants(card_template_id)
    elif single_merchant_id:
        covered = {single_merchant_id}
    else:
        return global_liq

    covered_trips = sum(max(0, cnt) for mid, cnt in user_history_counts.items() if mid in covered)
    covered_unique = sum(1 for mid, cnt in user_history_counts.items() if cnt > 0 and mid in covered)
    total_unique = max(1, sum(1 for cnt in user_history_counts.values() if cnt > 0))

    trip_share = covered_trips / total_trips
    unique_share = covered_unique / total_unique
    personal_liq = min(0.85, max(0.03, (0.6 * trip_share + 0.4 * unique_share) * 0.85))

    blended = (1.0 - alpha) * global_liq + alpha * personal_liq
    return round(min(0.88, max(0.03, blended)), 4)
