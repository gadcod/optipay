"""Core Mixed-Integer Linear Programming (MILP) Payment Optimizer (Student 1).

Formulates single-transaction combinatorial payment optimization using Google OR-Tools (SCIP/CBC):
  max  sum_i [ V_direct(x_i, y_i) + w_exp * U(t_i) * x_i - w_liq * L(i) * x_i - w_dust * z_i ] - w_split * split_count

Handles:
  1. Exponential expiration urgency U(t) = exp(-lambda * t)
  2. Graph-based & personalized liquidity L(i)
  3. Split payments across coupons + gift cards + club arbitrage + credit cards
  4. Exact MILP Dust Penalty (avoids leaving unusable leftover balances in (0, dust_threshold])
  5. Mutual exclusion graph (no double-dipping constraints y_i + y_j <= 1)
  6. Coupon minimum-spend thresholds
  7. Tiered monthly credit card cashback caps (within-cap vs over-cap variables)
  8. Just-in-Time Club Arbitrage virtual vouchers
  9. Runner-up alternative extraction via no-good cut (for Explainability)
"""
from __future__ import annotations

import math
import time
from typing import Dict, List, Optional, Set, Tuple

from ortools.linear_solver import pywraplp

from data.catalog_loader import CatalogGraph, get_catalog
from solver.liquidity import compute_personalized_liquidity
from solver.models import (
    ArbitrageOfferCandidate,
    AssetCandidate,
    OptimizationRequest,
    OptimizationResponse,
    PaymentStep,
    RunnerUpAlternative,
    ScoreBreakdown,
    SolverWeights,
)


def expiration_urgency(days_to_expiry: Optional[int], decay_lambda: float) -> float:
    """Non-linear expiration urgency U(t) = exp(-lambda * max(0, t))."""
    if days_to_expiry is None:
        return 0.0
    t = max(0, days_to_expiry)
    return math.exp(-decay_lambda * t)


def coupon_discount_amount(coupon: AssetCandidate, purchase_amount: float) -> float:
    """Exact ILS discount of a coupon if min_spend threshold is satisfied."""
    if purchase_amount < coupon.min_spend:
        return 0.0
    if coupon.discount_type == "percent":
        return round(min(purchase_amount, purchase_amount * (coupon.discount_value / 100.0)), 2)
    return round(min(purchase_amount, coupon.discount_value), 2)


def _create_milp_solver() -> pywraplp.Solver:
    solver = pywraplp.Solver.CreateSolver("SCIP")
    if solver is None:
        solver = pywraplp.Solver.CreateSolver("CBC")
    if solver is None:
        raise RuntimeError("No MILP solver backend (SCIP/CBC) available in OR-Tools.")
    solver.SetTimeLimit(2000)  # 2 seconds safety cap
    return solver


def _solve_core(
    req: OptimizationRequest,
    catalog: CatalogGraph,
    liquidities: Dict[str, float],
    forbidden_signature: Optional[Set[str]] = None,
) -> Optional[Tuple[List[PaymentStep], ScoreBreakdown, float, float, float, Set[str]]]:
    """Build and solve the MILP instance. Optionally apply a no-good cut to exclude a signature."""
    solver = _create_milp_solver()
    P = float(req.amount)
    w: SolverWeights = req.weights
    EPS = 0.01

    coupons = [c for c in req.candidates if c.asset_type == "coupon" and P >= c.min_spend and coupon_discount_amount(c, P) > 0]
    gift_cards = [c for c in req.candidates if c.asset_type == "gift_card" and c.balance > EPS]
    credit_cards = [c for c in req.candidates if c.asset_type == "credit_card"]
    arb_offers = [a for a in req.arbitrage_offers if P >= a.min_amount and a.max_amount >= a.min_amount]

    # Always guarantee feasibility with a virtual fallback cash/credit instrument if user has no credit cards
    use_fallback_cash = len(credit_cards) == 0

    y_vars: Dict[str, pywraplp.Variable] = {}
    x_vars: Dict[str, pywraplp.Variable] = {}
    cc_in_vars: Dict[str, pywraplp.Variable] = {}
    cc_over_vars: Dict[str, pywraplp.Variable] = {}
    dust_vars: Dict[str, pywraplp.Variable] = {}

    # 1. Coupon variables
    coupon_discounts: Dict[str, float] = {}
    for c in coupons:
        disc = coupon_discount_amount(c, P)
        coupon_discounts[c.id] = disc
        y_vars[c.id] = solver.BoolVar(f"y_cpn_{c.id}")

    # 2. Gift Card variables + exact Dust Penalty linearization
    for g in gift_cards:
        max_apply = min(P, g.balance)
        y = solver.BoolVar(f"y_gc_{g.id}")
        x = solver.NumVar(0.0, max_apply, f"x_gc_{g.id}")
        y_vars[g.id] = y
        x_vars[g.id] = x

        if not g.allows_partial:
            # Must redeem full card (up to P; if balance > P, remaining balance is forfeited)
            solver.Add(x == max_apply * y)
        else:
            solver.Add(x <= max_apply * y)
            solver.Add(x >= min(5.0, max_apply) * y)

            # Exact Dust Penalty linearization:
            # leftover r = balance - x. Dust iff y=1 and 0 < r < dust_threshold.
            if g.balance > w.dust_threshold:
                f_full = solver.BoolVar(f"f_full_{g.id}")      # 1 => r == 0
                h_healthy = solver.BoolVar(f"h_hlth_{g.id}")   # 1 => r >= dust_threshold
                z_dust = solver.BoolVar(f"z_dust_{g.id}")      # 1 => dust penalty incurred
                dust_vars[g.id] = z_dust

                solver.Add(g.balance - x <= g.balance * (1.0 - f_full))
                solver.Add(g.balance - x >= w.dust_threshold * h_healthy)
                solver.Add(f_full + h_healthy + z_dust >= y)
            elif g.balance > EPS:
                # Card balance itself is already <= dust_threshold: if used and not drained, dust penalty!
                f_full = solver.BoolVar(f"f_full_{g.id}")
                z_dust = solver.BoolVar(f"z_dust_{g.id}")
                dust_vars[g.id] = z_dust
                solver.Add(g.balance - x <= g.balance * (1.0 - f_full))
                solver.Add(f_full + z_dust >= y)

    # 3. Just-in-Time Club Arbitrage virtual vouchers
    for a in arb_offers:
        max_apply = min(P, a.max_amount)
        y = solver.BoolVar(f"y_arb_{a.offer_id}")
        x = solver.NumVar(0.0, max_apply, f"x_arb_{a.offer_id}")
        y_vars[a.offer_id] = y
        x_vars[a.offer_id] = x
        solver.Add(x <= max_apply * y)
        solver.Add(x >= a.min_amount * y)

    # 4. Credit Cards with Tiered Monthly Cashback Cap
    for k in credit_cards:
        y = solver.BoolVar(f"y_cc_{k.id}")
        rem_cap = P if k.monthly_cap is None else max(0.0, k.monthly_cap - k.monthly_spent)
        in_cap_ub = min(P, rem_cap)
        x_in = solver.NumVar(0.0, in_cap_ub, f"x_ccin_{k.id}")
        x_over = solver.NumVar(0.0, P, f"x_ccov_{k.id}")
        y_vars[k.id] = y
        cc_in_vars[k.id] = x_in
        cc_over_vars[k.id] = x_over
        solver.Add(x_in + x_over <= P * y)
        solver.Add(x_in + x_over >= min(5.0, P) * y)

    fallback_x = solver.NumVar(0.0, P, "x_fallback_cash") if use_fallback_cash else None

    # 5. Payment Coverage Constraint: sum(coupon_disc) + sum(x_gc) + sum(x_arb) + sum(x_cc) == P
    coverage_terms = []
    for c in coupons:
        coverage_terms.append(coupon_discounts[c.id] * y_vars[c.id])
    for g in gift_cards:
        coverage_terms.append(x_vars[g.id])
    for a in arb_offers:
        coverage_terms.append(x_vars[a.offer_id])
    for k in credit_cards:
        coverage_terms.append(cc_in_vars[k.id] + cc_over_vars[k.id])
    if fallback_x is not None:
        coverage_terms.append(fallback_x)

    solver.Add(solver.Sum(coverage_terms) == P)

    # 6. Mutual Exclusion Constraints (No Double-Dipping Graph)
    for excl in req.exclusions:
        if excl.asset_id_a in y_vars and excl.asset_id_b in y_vars:
            solver.Add(y_vars[excl.asset_id_a] + y_vars[excl.asset_id_b] <= 1)

    # Also enforce exclusion rules involving arbitrage vouchers (matched via template_id)
    if arb_offers:
        all_rule_cands = [
            {"id": c.id, "asset_type": c.asset_type, "card_template_id": c.card_template_id}
            for c in (coupons + gift_cards)
        ] + [
            {"id": a.offer_id, "asset_type": "gift_card", "card_template_id": a.card_template_id}
            for a in arb_offers
        ]
        for id_a, id_b, _ in catalog.get_mutual_exclusions(all_rule_cands):
            if id_a in y_vars and id_b in y_vars:
                solver.Add(y_vars[id_a] + y_vars[id_b] <= 1)

    # 7. Optional No-Good Cut for Runner-Up Extraction
    if forbidden_signature is not None:
        # Force the runner-up to drop at least one asset from the optimal solution (genuinely different strategy)
        sig_vars = [y_vars[i] for i in forbidden_signature if i in y_vars]
        if sig_vars:
            solver.Add(solver.Sum(sig_vars) <= len(sig_vars) - 1)

    # 8. Objective Function:
    # max DirectSavings + Cashback + ExpirationUrgency - LiquidityPenalty - DustPenalty - SplitPenalty - ArbitrageFriction
    obj_terms = []

    for c in coupons:
        disc = coupon_discounts[c.id]
        u_c = expiration_urgency(c.days_to_expiry, w.exp_lambda)
        # Coupon directly saves `disc` ILS of money + small expiry priority tie-breaker
        obj_terms.append((disc + w.w_exp * 0.25 * u_c * disc - w.w_split) * y_vars[c.id])

    for g in gift_cards:
        u_g = expiration_urgency(g.days_to_expiry, w.exp_lambda)
        liq_g = liquidities[g.id]
        # Per-ILS net economic value of spending owned gift card vs holding it
        rate = w.w_exp * u_g - w.w_liq * liq_g
        obj_terms.append(rate * x_vars[g.id])
        # Non-partial card forfeiture penalty if balance > P
        if not g.allows_partial and g.balance > P:
            forfeiture = g.balance - P
            obj_terms.append(-forfeiture * y_vars[g.id])
        # Dust penalty
        if g.id in dust_vars:
            obj_terms.append(-w.w_dust * dust_vars[g.id])
        obj_terms.append(-w.w_split * y_vars[g.id])

    for a in arb_offers:
        # Direct discount delta*x, paid with cash (1 - delta)*x having cash liquidity 1.0
        net_rate = a.discount_rate - w.w_liq * (1.0 - a.discount_rate)
        obj_terms.append(net_rate * x_vars[a.offer_id])
        obj_terms.append(-(w.w_arbitrage_friction + w.w_split) * y_vars[a.offer_id])

    for k in credit_cards:
        # Cashback earned minus cash liquidity cost (L = 1.0)
        obj_terms.append((k.cashback_rate - w.w_liq * 1.0) * cc_in_vars[k.id])
        obj_terms.append((k.over_cap_rate - w.w_liq * 1.0) * cc_over_vars[k.id])
        obj_terms.append(-w.w_split * y_vars[k.id])

    if fallback_x is not None:
        obj_terms.append((-w.w_liq * 1.0) * fallback_x)

    solver.Maximize(solver.Sum(obj_terms))
    status = solver.Solve()
    if status not in (pywraplp.Solver.OPTIMAL, pywraplp.Solver.FEASIBLE):
        return None

    # Extract Solution & Detailed Breakdown
    steps: List[PaymentStep] = []
    active_signature: Set[str] = set()
    direct_savings_total = 0.0
    cashback_total = 0.0
    exp_bonus_total = 0.0
    liq_penalty_total = 0.0
    dust_penalty_total = 0.0
    split_penalty_total = 0.0
    cash_out_of_pocket = 0.0

    # Step ordering: 1. Coupons -> 2. Gift Cards -> 3. Arbitrage Vouchers -> 4. Credit Cards
    step_num = 1

    for c in coupons:
        if y_vars[c.id].solution_value() > 0.5:
            active_signature.add(c.id)
            disc = coupon_discounts[c.id]
            u_c = expiration_urgency(c.days_to_expiry, w.exp_lambda)
            direct_savings_total += disc
            exp_bonus_total += w.w_exp * 0.25 * u_c * disc
            split_penalty_total += w.w_split
            steps.append(PaymentStep(
                step_order=step_num,
                asset_id=c.id,
                name=c.name,
                asset_type="coupon",
                amount_applied=round(disc, 2),
                direct_savings=round(disc, 2),
                remaining_balance_after=0.0,
                days_to_expiry=c.days_to_expiry,
                liquidity_score=liquidities[c.id],
                code=c.code,
                action_instruction=f"הפעל קופון '{c.name}' להנחה מיידית של {disc:.2f} ₪",
            ))
            step_num += 1

    for g in gift_cards:
        if y_vars[g.id].solution_value() > 0.5:
            amt = round(x_vars[g.id].solution_value(), 2)
            if amt <= EPS:
                continue
            active_signature.add(g.id)
            u_g = expiration_urgency(g.days_to_expiry, w.exp_lambda)
            liq_g = liquidities[g.id]
            rem = 0.0 if not g.allows_partial else round(max(0.0, g.balance - amt), 2)
            exp_bonus_total += w.w_exp * u_g * amt
            liq_penalty_total += w.w_liq * liq_g * amt
            if g.id in dust_vars and dust_vars[g.id].solution_value() > 0.5:
                dust_penalty_total += w.w_dust
            split_penalty_total += w.w_split
            note_suffix = f" ({g.edge_note})" if g.edge_note else ""
            steps.append(PaymentStep(
                step_order=step_num,
                asset_id=g.id,
                name=g.name,
                asset_type="gift_card",
                amount_applied=amt,
                remaining_balance_after=rem,
                days_to_expiry=g.days_to_expiry,
                liquidity_score=liq_g,
                code=g.code,
                action_instruction=f"שלם {amt:.2f} ₪ באמצעות {g.name} (יתרה נותרת: {rem:.2f} ₪){note_suffix}",
            ))
            step_num += 1

    for a in arb_offers:
        if y_vars[a.offer_id].solution_value() > 0.5:
            amt = round(x_vars[a.offer_id].solution_value(), 2)
            if amt <= EPS:
                continue
            active_signature.add(a.offer_id)
            disc = round(amt * a.discount_rate, 2)
            cost_paid = round(amt - disc, 2)
            direct_savings_total += disc
            cash_out_of_pocket += cost_paid
            liq_penalty_total += w.w_liq * cost_paid
            split_penalty_total += (w.w_split + w.w_arbitrage_friction)
            steps.append(PaymentStep(
                step_order=step_num,
                asset_id=a.offer_id,
                name=f"{a.template_name_he} דרך {a.club_name_he}",
                asset_type="arbitrage_voucher",
                amount_applied=amt,
                direct_savings=disc,
                remaining_balance_after=0.0,
                club_id=a.club_id,
                action_instruction=(
                    f"קנה עכשיו שובר {a.template_name_he} בערך {amt:.2f} ₪ דרך {a.club_name_he} "
                    f"ב-{int(round(a.discount_rate * 100))}% הנחה (תשלם {cost_paid:.2f} ₪, חיסכון מיידי {disc:.2f} ₪)"
                ),
            ))
            step_num += 1

    for k in credit_cards:
        if y_vars[k.id].solution_value() > 0.5:
            amt_in = round(cc_in_vars[k.id].solution_value(), 2)
            amt_over = round(cc_over_vars[k.id].solution_value(), 2)
            amt = round(amt_in + amt_over, 2)
            if amt <= EPS:
                continue
            active_signature.add(k.id)
            cb = round(amt_in * k.cashback_rate + amt_over * k.over_cap_rate, 2)
            cashback_total += cb
            cash_out_of_pocket += amt
            liq_penalty_total += w.w_liq * amt
            split_penalty_total += w.w_split
            cap_note = ""
            if amt_over > EPS and k.monthly_cap is not None:
                cap_note = f" (מתוכם {amt_in:.2f} ₪ בתוך תקרת הקאשבק)"
            steps.append(PaymentStep(
                step_order=step_num,
                asset_id=k.id,
                name=k.name,
                asset_type="credit_card",
                amount_applied=amt,
                cashback_earned=cb,
                liquidity_score=1.0,
                action_instruction=f"השלם {amt:.2f} ₪ בכרטיס {k.name} (קאשבק צפוי: {cb:.2f} ₪){cap_note}",
            ))
            step_num += 1

    if fallback_x is not None and fallback_x.solution_value() > EPS:
        amt = round(fallback_x.solution_value(), 2)
        cash_out_of_pocket += amt
        liq_penalty_total += w.w_liq * amt
        steps.append(PaymentStep(
            step_order=step_num,
            asset_id="fallback_cash",
            name="מזומן / אשראי רגיל",
            asset_type="credit_card",
            amount_applied=amt,
            cashback_earned=0.0,
            liquidity_score=1.0,
            action_instruction=f"השלם יתרה של {amt:.2f} ₪ במזומן או בכרטיס אשראי רגיל",
        ))

    breakdown = ScoreBreakdown(
        total_objective_score=round(solver.Objective().Value(), 3),
        direct_savings_value=round(direct_savings_total, 2),
        cashback_value=round(cashback_total, 2),
        expiration_urgency_bonus=round(exp_bonus_total, 3),
        liquidity_penalty=round(liq_penalty_total, 3),
        dust_penalty=round(dust_penalty_total, 3),
        split_penalty=round(split_penalty_total, 3),
    )
    return steps, breakdown, round(cash_out_of_pocket, 2), round(direct_savings_total, 2), round(cashback_total, 2), active_signature


def solve_payment(req: OptimizationRequest, catalog: Optional[CatalogGraph] = None) -> OptimizationResponse:
    """Main entry point: optimize payment split for a single transaction."""
    t0 = time.perf_counter()
    cat = catalog or get_catalog()

    # Precompute graph-based & personalized liquidity for every candidate
    liquidities: Dict[str, float] = {}
    for c in req.candidates:
        if c.liquidity_score is not None:
            liquidities[c.id] = c.liquidity_score
        else:
            liquidities[c.id] = compute_personalized_liquidity(
                asset_type=c.asset_type,
                card_template_id=c.card_template_id,
                single_merchant_id=c.single_merchant_id,
                user_history_counts=req.user_history_counts,
                catalog=cat,
                alpha=req.weights.personalized_alpha,
            )

    best = _solve_core(req, cat, liquidities, forbidden_signature=None)
    if best is None:
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        return OptimizationResponse(
            status="infeasible",
            merchant_id=req.merchant_id,
            merchant_name_he=req.merchant_name_he or cat.merchants.get(req.merchant_id, {}).get("name_he", req.merchant_id),
            original_amount=req.amount,
            net_cash_out_of_pocket=req.amount,
            total_direct_savings=0.0,
            total_cashback=0.0,
            total_economic_benefit=0.0,
            steps=[],
            score_breakdown=ScoreBreakdown(
                total_objective_score=0.0,
                direct_savings_value=0.0,
                cashback_value=0.0,
                expiration_urgency_bonus=0.0,
                liquidity_penalty=0.0,
                dust_penalty=0.0,
                split_penalty=0.0,
            ),
            solve_time_ms=elapsed,
        )

    steps, breakdown, cash_oop, direct_sav, cb_total, best_sig = best

    # Extract runner-up alternative for Explainability
    runner_up: Optional[RunnerUpAlternative] = None
    if req.include_runner_up and best_sig:
        alt = _solve_core(req, cat, liquidities, forbidden_signature=best_sig)
        if alt is not None:
            alt_steps, alt_bd, _, alt_dir, alt_cb, alt_sig = alt
            runner_up = RunnerUpAlternative(
                steps_summary=[f"{s.name} ({s.amount_applied:.0f} ₪)" for s in alt_steps],
                total_objective_score=alt_bd.total_objective_score,
                score_gap=round(breakdown.total_objective_score - alt_bd.total_objective_score, 3),
                direct_savings_and_cashback=round(alt_dir + alt_cb, 2),
                primary_asset_ids=sorted(list(alt_sig)),
            )

    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
    m_name = req.merchant_name_he or cat.merchants.get(req.merchant_id, {}).get("name_he", req.merchant_id)

    return OptimizationResponse(
        status="optimal",
        merchant_id=req.merchant_id,
        merchant_name_he=m_name,
        original_amount=round(req.amount, 2),
        net_cash_out_of_pocket=cash_oop,
        total_direct_savings=direct_sav,
        total_cashback=cb_total,
        total_economic_benefit=round(direct_sav + cb_total, 2),
        steps=steps,
        score_breakdown=breakdown,
        runner_up=runner_up,
        solve_time_ms=elapsed,
    )
