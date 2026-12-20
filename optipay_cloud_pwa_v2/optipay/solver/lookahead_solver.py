"""Multi-Period Lookahead Shopping Plan Optimizer (Student 1).

Jointly solves 2-5 planned upcoming purchases across time using a unified MILP
so the user does not burn a versatile gift card today when it is uniquely needed tomorrow.
"""
from __future__ import annotations

import copy
import time
from typing import Dict, List, Optional, Tuple

from ortools.linear_solver import pywraplp

from data.catalog_loader import CatalogGraph, get_catalog
from solver.liquidity import compute_personalized_liquidity
from solver.milp_solver import (
    _create_milp_solver,
    coupon_discount_amount,
    expiration_urgency,
    solve_payment,
)
from solver.models import (
    AssetCandidate,
    LookaheadPurchasePlan,
    LookaheadRequest,
    LookaheadResponse,
    OptimizationRequest,
    PaymentStep,
)


def solve_lookahead_plan(req: LookaheadRequest, catalog: Optional[CatalogGraph] = None) -> LookaheadResponse:
    """Jointly optimize a sequence of planned purchases over a single MILP."""
    t0 = time.perf_counter()
    cat = catalog or get_catalog()
    w = req.weights
    EPS = 0.01

    assets_by_id: Dict[str, AssetCandidate] = {a.id: a for a in req.wallet_assets}
    liquidities: Dict[str, float] = {
        a.id: (
            a.liquidity_score
            if a.liquidity_score is not None
            else compute_personalized_liquidity(
                a.asset_type, a.card_template_id, a.single_merchant_id, req.user_history_counts, cat, w.personalized_alpha
            )
        )
        for a in req.wallet_assets
    }

    solver = _create_milp_solver()
    T = len(req.purchases)

    y_vars: Dict[Tuple[int, str], pywraplp.Variable] = {}
    x_vars: Dict[Tuple[int, str], pywraplp.Variable] = {}
    cc_in_vars: Dict[Tuple[int, str], pywraplp.Variable] = {}
    cc_over_vars: Dict[Tuple[int, str], pywraplp.Variable] = {}
    fallback_vars: Dict[int, pywraplp.Variable] = {}
    coupon_discs: Dict[Tuple[int, str], float] = {}

    obj_terms = []

    for t, purch in enumerate(req.purchases):
        P_t = float(purch.amount)
        valid_set = set(purch.valid_asset_ids) if purch.valid_asset_ids else set(assets_by_id.keys())
        cov_terms = []
        has_cc = False

        for aid, a in assets_by_id.items():
            if aid not in valid_set:
                continue
            # Check expiration at day_offset
            if a.days_to_expiry is not None and a.days_to_expiry < purch.day_offset:
                continue

            rem_days = None if a.days_to_expiry is None else (a.days_to_expiry - purch.day_offset)

            if a.asset_type == "coupon":
                disc = coupon_discount_amount(a, P_t)
                if disc <= 0:
                    continue
                coupon_discs[(t, aid)] = disc
                y = solver.BoolVar(f"y_{t}_{aid}")
                y_vars[(t, aid)] = y
                cov_terms.append(disc * y)
                u_c = expiration_urgency(rem_days, w.exp_lambda)
                obj_terms.append((disc + w.w_exp * 0.25 * u_c * disc - w.w_split) * y)

            elif a.asset_type == "gift_card" and a.balance > EPS:
                max_a = min(P_t, a.balance)
                y = solver.BoolVar(f"y_{t}_{aid}")
                x = solver.NumVar(0.0, max_a, f"x_{t}_{aid}")
                y_vars[(t, aid)] = y
                x_vars[(t, aid)] = x
                if not a.allows_partial:
                    solver.Add(x == max_a * y)
                else:
                    solver.Add(x <= max_a * y)
                    solver.Add(x >= min(1.0, max_a) * y)
                cov_terms.append(x)
                u_g = expiration_urgency(rem_days, w.exp_lambda)
                obj_terms.append((w.w_exp * u_g - w.w_liq * liquidities[aid]) * x)
                obj_terms.append(-w.w_split * y)

            elif a.asset_type == "credit_card":
                has_cc = True
                y = solver.BoolVar(f"y_{t}_{aid}")
                rem_cap = P_t if a.monthly_cap is None else max(0.0, a.monthly_cap - a.monthly_spent)
                x_in = solver.NumVar(0.0, min(P_t, rem_cap), f"xin_{t}_{aid}")
                x_ov = solver.NumVar(0.0, P_t, f"xov_{t}_{aid}")
                y_vars[(t, aid)] = y
                cc_in_vars[(t, aid)] = x_in
                cc_over_vars[(t, aid)] = x_ov
                solver.Add(x_in + x_ov <= P_t * y)
                solver.Add(x_in + x_ov >= EPS * y)
                cov_terms.append(x_in + x_ov)
                rate, _, over_rate = (
                    cat.get_cashback_rate(a.card_template_id, purch.merchant_id)
                    if a.card_template_id
                    else (a.cashback_rate, a.monthly_cap, a.over_cap_rate)
                )
                obj_terms.append((rate - w.w_liq) * x_in + (over_rate - w.w_liq) * x_ov - w.w_split * y)

        if not has_cc:
            fb = solver.NumVar(0.0, P_t, f"fb_{t}")
            fallback_vars[t] = fb
            cov_terms.append(fb)
            obj_terms.append(-w.w_liq * fb)

        solver.Add(solver.Sum(cov_terms) == P_t)

        # Period-level mutual exclusions
        for excl in purch.exclusions:
            if (t, excl.asset_id_a) in y_vars and (t, excl.asset_id_b) in y_vars:
                solver.Add(y_vars[(t, excl.asset_id_a)] + y_vars[(t, excl.asset_id_b)] <= 1)

    # Cross-period shared resource constraints
    for aid, a in assets_by_id.items():
        if a.asset_type == "gift_card":
            used_xs = [x_vars[(t, aid)] for t in range(T) if (t, aid) in x_vars]
            if used_xs:
                solver.Add(solver.Sum(used_xs) <= a.balance)
                if not a.allows_partial:
                    used_ys = [y_vars[(t, aid)] for t in range(T) if (t, aid) in y_vars]
                    solver.Add(solver.Sum(used_ys) <= 1)
        elif a.asset_type == "coupon":
            used_ys = [y_vars[(t, aid)] for t in range(T) if (t, aid) in y_vars]
            if used_ys:
                solver.Add(solver.Sum(used_ys) <= 1)
        elif a.asset_type == "credit_card" and a.monthly_cap is not None:
            rem_cap = max(0.0, a.monthly_cap - a.monthly_spent)
            used_ins = [cc_in_vars[(t, aid)] for t in range(T) if (t, aid) in cc_in_vars]
            if used_ins:
                solver.Add(solver.Sum(used_ins) <= rem_cap)

    solver.Maximize(solver.Sum(obj_terms))
    status = solver.Solve()
    if status not in (pywraplp.Solver.OPTIMAL, pywraplp.Solver.FEASIBLE):
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        return LookaheadResponse(
            status="infeasible",
            plans=[],
            total_objective_score=0.0,
            myopic_objective_score=0.0,
            lookahead_advantage_score=0.0,
            total_savings_and_cashback=0.0,
            solve_time_ms=elapsed,
            summary_he="לא נמצא פתרון חוקי לתוכנית הקניות.",
        )

    joint_obj = round(solver.Objective().Value(), 3)
    running_balances = {a.id: a.balance for a in req.wallet_assets}
    plans: List[LookaheadPurchasePlan] = []
    total_sav_cb = 0.0

    for t, purch in enumerate(req.purchases):
        steps: List[PaymentStep] = []
        s_ord = 1
        p_sav = 0.0
        p_cb = 0.0

        for aid, a in assets_by_id.items():
            if (t, aid) not in y_vars or y_vars[(t, aid)].solution_value() <= 0.5:
                continue
            if a.asset_type == "coupon":
                disc = coupon_discs[(t, aid)]
                p_sav += disc
                steps.append(PaymentStep(
                    step_order=s_ord, asset_id=aid, name=a.name, asset_type="coupon",
                    amount_applied=round(disc, 2), direct_savings=round(disc, 2),
                    remaining_balance_after=0.0, action_instruction=f"הפעל קופון {a.name} (-{disc:.0f} ₪)"
                ))
                s_ord += 1
            elif a.asset_type == "gift_card":
                amt = round(x_vars[(t, aid)].solution_value(), 2)
                if amt <= EPS:
                    continue
                running_balances[aid] = round(max(0.0, running_balances[aid] - amt), 2)
                steps.append(PaymentStep(
                    step_order=s_ord, asset_id=aid, name=a.name, asset_type="gift_card",
                    amount_applied=amt, remaining_balance_after=running_balances[aid],
                    days_to_expiry=a.days_to_expiry, liquidity_score=liquidities[aid],
                    action_instruction=f"שלם {amt:.2f} ₪ ב-{a.name} (יתרה אחרי: {running_balances[aid]:.2f} ₪)"
                ))
                s_ord += 1
            elif a.asset_type == "credit_card":
                amt_in = round(cc_in_vars[(t, aid)].solution_value(), 2)
                amt_ov = round(cc_over_vars[(t, aid)].solution_value(), 2)
                amt = round(amt_in + amt_ov, 2)
                if amt <= EPS:
                    continue
                rate, _, over_rate = (
                    cat.get_cashback_rate(a.card_template_id, purch.merchant_id)
                    if a.card_template_id
                    else (a.cashback_rate, a.monthly_cap, a.over_cap_rate)
                )
                cb = round(amt_in * rate + amt_ov * over_rate, 2)
                p_cb += cb
                steps.append(PaymentStep(
                    step_order=s_ord, asset_id=aid, name=a.name, asset_type="credit_card",
                    amount_applied=amt, cashback_earned=cb, liquidity_score=1.0,
                    action_instruction=f"השלם {amt:.2f} ₪ ב-{a.name} (קאשבק {cb:.2f} ₪)"
                ))
                s_ord += 1

        if t in fallback_vars and fallback_vars[t].solution_value() > EPS:
            amt = round(fallback_vars[t].solution_value(), 2)
            steps.append(PaymentStep(
                step_order=s_ord, asset_id="fallback_cash", name="מזומן / אשראי רגיל",
                asset_type="credit_card", amount_applied=amt, action_instruction=f"השלם {amt:.2f} ₪ באשראי רגיל"
            ))

        total_sav_cb += p_sav + p_cb
        m_name = purch.merchant_name_he or cat.merchants.get(purch.merchant_id, {}).get("name_he", purch.merchant_id)
        plans.append(LookaheadPurchasePlan(
            purchase_id=purch.purchase_id,
            day_offset=purch.day_offset,
            merchant_id=purch.merchant_id,
            merchant_name_he=m_name,
            amount=purch.amount,
            steps=steps,
            total_direct_savings=round(p_sav, 2),
            total_cashback=round(p_cb, 2),
        ))

    # Compute Myopic (step-by-step) baseline score for comparison
    myopic_wallet = copy.deepcopy(req.wallet_assets)
    myopic_obj = 0.0
    for purch in req.purchases:
        valid_set = set(purch.valid_asset_ids) if purch.valid_asset_ids else {a.id for a in myopic_wallet}
        cands = []
        for a in myopic_wallet:
            if a.id not in valid_set:
                continue
            if a.days_to_expiry is not None and a.days_to_expiry < purch.day_offset:
                continue
            if a.asset_type in ("gift_card", "coupon") and a.balance <= EPS:
                continue
            a_copy = a.model_copy()
            if a_copy.days_to_expiry is not None:
                a_copy.days_to_expiry -= purch.day_offset
            if a_copy.asset_type == "credit_card" and a_copy.card_template_id:
                r, cap, ov = cat.get_cashback_rate(a_copy.card_template_id, purch.merchant_id)
                a_copy.cashback_rate, a_copy.monthly_cap, a_copy.over_cap_rate = r, cap, ov
            cands.append(a_copy)

        res = solve_payment(
            OptimizationRequest(
                merchant_id=purch.merchant_id,
                merchant_name_he=purch.merchant_name_he,
                amount=purch.amount,
                channel=purch.channel,
                candidates=cands,
                exclusions=purch.exclusions,
                user_history_counts=req.user_history_counts,
                weights=w,
                include_runner_up=False,
            ),
            catalog=cat,
        )
        myopic_obj += res.score_breakdown.total_objective_score
        # Update myopic wallet balances
        for st in res.steps:
            for a in myopic_wallet:
                if a.id == st.asset_id:
                    if a.asset_type == "coupon":
                        a.balance = 0.0
                    elif a.asset_type == "gift_card":
                        a.balance = max(0.0, a.balance - st.amount_applied)
                    elif a.asset_type == "credit_card":
                        a.monthly_spent += st.amount_applied

    adv = round(max(0.0, joint_obj - myopic_obj), 3)
    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
    summary_he = (
        f"תכנון משותף ל-{T} קניות הושלם ב-{elapsed:.0f}ms. "
        f"חיסכון וקאשבק ישירים: {total_sav_cb:.2f} ₪."
        + (f" אופטימיזציית Lookahead שיפרה את ציון התועלת הכולל ב-+{adv:.2f} נק׳ לעומת החלטה נקודתית." if adv > 0.1 else "")
    )

    return LookaheadResponse(
        status="optimal",
        plans=plans,
        total_objective_score=joint_obj,
        myopic_objective_score=round(myopic_obj, 3),
        lookahead_advantage_score=adv,
        total_savings_and_cashback=round(total_sav_cb, 2),
        solve_time_ms=elapsed,
        summary_he=summary_he,
    )
