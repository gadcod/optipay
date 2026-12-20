"""Cart-Padding Sensitivity Analysis Module (Student 4).

Checks whether adding a small item (delta <= 20% of P) unlocks a coupon or club arbitrage
min-spend threshold such that the user's NET cost actually drops!
"""
from __future__ import annotations

from typing import Dict, Optional

from data.catalog_loader import CatalogGraph, get_catalog
from solver.milp_solver import solve_payment
from solver.models import OptimizationRequest, OptimizationResponse


def analyze_cart_padding(
    req: OptimizationRequest,
    base_result: OptimizationResponse,
    catalog: Optional[CatalogGraph] = None,
    max_delta_ratio: float = 0.22,
    max_delta_abs: float = 60.0,
) -> Optional[Dict]:
    """
    Inspect coupons and club offers whose min_spend is slightly above req.amount.
    Re-run the MILP solver at P + delta to verify whether net cost (amount - direct_savings - cashback) drops.
    """
    P = req.amount
    max_delta = min(max_delta_abs, P * max_delta_ratio)
    base_net_cost = P - base_result.total_direct_savings - base_result.total_cashback

    # Collect candidate threshold bumps from currently locked coupons & arbitrage offers
    candidate_thresholds = []
    for c in req.candidates:
        if c.asset_type == "coupon" and P < c.min_spend <= P + max_delta:
            candidate_thresholds.append((c.min_spend, c.name))
    for a in req.arbitrage_offers:
        if P < a.min_amount <= P + max_delta:
            candidate_thresholds.append((a.min_amount, f"{a.template_name_he} ({a.club_name_he})"))

    if not candidate_thresholds:
        return None

    best_alert: Optional[Dict] = None
    best_net_gain = 1.0  # Require at least 1 ILS genuine net cost drop

    seen_targets = set()
    for target_p, trigger_name in sorted(candidate_thresholds, key=lambda x: x[0]):
        if target_p in seen_targets:
            continue
        seen_targets.add(target_p)
        delta = round(target_p - P, 2)

        probe_req = req.model_copy(update={"amount": target_p, "include_runner_up": False})
        probe_res = solve_payment(probe_req, catalog=catalog or get_catalog())
        if probe_res.status == "infeasible":
            continue

        probe_net_cost = target_p - probe_res.total_direct_savings - probe_res.total_cashback
        net_savings_gain = round(base_net_cost - probe_net_cost, 2)

        if net_savings_gain > best_net_gain:
            best_net_gain = net_savings_gain
            best_alert = {
                "triggered": True,
                "trigger_name": trigger_name,
                "current_amount": round(P, 2),
                "target_amount": round(target_p, 2),
                "add_amount": delta,
                "net_savings_after_adding": net_savings_gain,
                "new_net_cost": round(probe_net_cost, 2),
                "message_he": (
                    f"טיפ להשלמת סל: אם תוסיף פריט ב-{delta:.0f} ₪ (להגעה ל-{target_p:.0f} ₪), "
                    f"תפעיל את '{trigger_name}' ותשלם בפועל {net_savings_gain:.0f} ₪ פחות!"
                ),
            }

    return best_alert
