"""Explainable Optimization Module (Student 4).

Translates the MILP solver's mathematical score breakdown and runner-up comparison
into 1-3 crisp, human-readable Hebrew sentences for the user.
"""
from __future__ import annotations

from typing import List

from solver.models import OptimizationRequest, OptimizationResponse


def generate_explanation_he(req: OptimizationRequest, res: OptimizationResponse) -> str:
    """Build a transparent, natural-language Hebrew justification for the recommended plan."""
    if res.status == "infeasible" or not res.steps:
        return "לא נמצאה תוכנית תשלום תקפה עבור העסקה הזו."

    reasons: List[str] = []
    used_ids = {s.asset_id for s in res.steps}
    cand_by_id = {c.id: c for c in req.candidates}

    coupons_used = [s for s in res.steps if s.asset_type == "coupon"]
    gcs_used = [s for s in res.steps if s.asset_type == "gift_card"]
    arbs_used = [s for s in res.steps if s.asset_type == "arbitrage_voucher"]
    ccs_used = [s for s in res.steps if s.asset_type == "credit_card"]

    # 1. Coupon direct discount
    if coupons_used:
        c_sav = sum(s.direct_savings for s in coupons_used)
        reasons.append(f"הפעלנו קופון לחיסכון ישיר של {c_sav:.0f} ₪ לפני פיצול שאר הסכום.")

    # 2. Club Arbitrage highlight
    if arbs_used:
        a = arbs_used[0]
        reasons.append(
            f"זיהינו הטבת מועדון משתלמת במיוחד ({a.name}) שחוסכת {a.direct_savings:.2f} ₪ במזומן בקנייה מיידית."
        )

    # 3. Expiration urgency & Graph Liquidity trade-off among gift cards
    if gcs_used:
        primary_gc = gcs_used[0]
        unused_gcs = [c for c in req.candidates if c.asset_type == "gift_card" and c.id not in used_ids]

        gc_reasons = []
        if primary_gc.days_to_expiry is not None and primary_gc.days_to_expiry <= 21:
            gc_reasons.append(f"תוקפו של {primary_gc.name} פג בעוד {primary_gc.days_to_expiry} ימים בלבד")

        if unused_gcs and primary_gc.liquidity_score is not None:
            more_liquid = [
                u for u in unused_gcs
                if (u.liquidity_score or 0.5) > primary_gc.liquidity_score + 0.08
            ]
            if more_liquid:
                saved_card = max(more_liquid, key=lambda u: u.liquidity_score or 0.0)
                gc_reasons.append(
                    f"שמרנו את {saved_card.name} לקניות עתידיות כי הוא גמיש יותר ומכובד ביותר רשתות"
                )

        if primary_gc.remaining_balance_after == 0.0:
            gc_reasons.append(f"התשלום מאפס לחלוטין את {primary_gc.name} ומונע השארת זנב יתרה לא שמיש")

        if gc_reasons:
            reasons.append("בחרנו ב-" + primary_gc.name + " מאחר ש" + ", ו".join(gc_reasons) + ".")
        else:
            reasons.append(f"ניצלנו יתרה קיימת ב-{primary_gc.name} כדי להקטין את ההוצאה מהכיס.")

    # 4. Credit card cashback & cap handling
    if ccs_used:
        cc = ccs_used[0]
        cand = cand_by_id.get(cc.asset_id)
        if cc.cashback_earned > 0:
            if cand and cand.monthly_cap is not None and (cand.monthly_spent + cc.amount_applied) > cand.monthly_cap:
                reasons.append(
                    f"את היתרה פיצלנו תוך התחשבות בתקרת הקאשבק החודשית של {cc.name} (קאשבק של {cc.cashback_earned:.2f} ₪)."
                )
            else:
                reasons.append(f"את היתרה השלמנו ב-{cc.name} שמעניק את הקאשבק הגבוה ביותר לקטגוריה זו ({cc.cashback_earned:.2f} ₪).")

    # 5. Runner-up comparison
    if res.runner_up and res.runner_up.score_gap > 0.5:
        alt_str = " + ".join(res.runner_up.steps_summary[:2])
        reasons.append(
            f"תוכנית זו עדיפה ב-{res.runner_up.score_gap:.1f} נק׳ תועלת על פני החלופה השנייה בטיבה ({alt_str})."
        )

    return " ".join(reasons[:3])
