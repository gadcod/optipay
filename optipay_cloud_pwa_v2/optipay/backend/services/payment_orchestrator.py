"""Payment Orchestration Service: Connects DB, Global Catalog, Solver & Explainability (Student 2)."""
from __future__ import annotations

import datetime as dt
from collections import Counter
from typing import Dict, List

from sqlalchemy.orm import Session

from backend.db_models import MonthlyCardUsage, Transaction, User, UserAsset, UserClub
from backend.schemas import ConfirmTransactionRequest, LookaheadAPIRequest, OptimizeAPIRequest
from data.catalog_loader import CatalogGraph, get_catalog
from ingestion.cart_padding import analyze_cart_padding
from ingestion.explainability import generate_explanation_he
from solver.liquidity import compute_personalized_liquidity
from solver.lookahead_solver import solve_lookahead_plan
from solver.milp_solver import solve_payment
from solver.models import (
    ArbitrageOfferCandidate,
    AssetCandidate,
    LookaheadRequest,
    LookaheadResponse,
    MutualExclusion,
    OptimizationRequest,
    OptimizationResponse,
    PlannedPurchase,
)


def _current_year_month() -> str:
    return dt.date.today().strftime("%Y-%m")


def _get_user_history_counts(db: Session, user_id: str) -> Dict[str, int]:
    txs = db.query(Transaction.merchant_id).filter(Transaction.user_id == user_id).all()
    return dict(Counter(mid for (mid,) in txs))


def _get_monthly_usage_map(db: Session, user_id: str) -> Dict[str, float]:
    ym = _current_year_month()
    rows = (
        db.query(MonthlyCardUsage)
        .filter(MonthlyCardUsage.user_id == user_id, MonthlyCardUsage.year_month == ym)
        .all()
    )
    return {r.asset_id: float(r.amount_spent) for r in rows}


def _build_candidates_for_merchant(
    assets: List[UserAsset],
    usage_map: Dict[str, float],
    merchant_id: str,
    channel: str,
    cat: CatalogGraph,
    today: dt.date,
) -> tuple[List[AssetCandidate], List[MutualExclusion]]:
    cands: List[AssetCandidate] = []
    for a in assets:
        if not a.is_active:
            continue
        if a.expiry_date is not None and a.expiry_date < today:
            continue
        if a.asset_type in ("gift_card", "coupon") and a.balance <= 0.01:
            continue

        days_left = (a.expiry_date - today).days if a.expiry_date is not None else None

        if a.asset_type == "coupon":
            if a.single_merchant_id != merchant_id:
                continue
            cands.append(AssetCandidate(
                id=a.id, name=a.custom_name, asset_type="coupon",
                single_merchant_id=a.single_merchant_id, balance=a.balance,
                days_to_expiry=days_left, code=a.code,
                discount_type=a.discount_type, discount_value=a.discount_value, min_spend=a.min_spend,
            ))
        elif a.asset_type == "gift_card":
            edge_note = ""
            if a.card_template_id:
                ok, edge_note = cat.is_accepted(a.card_template_id, merchant_id, channel)
                if not ok:
                    continue
            elif a.single_merchant_id != merchant_id:
                continue
            cands.append(AssetCandidate(
                id=a.id, name=a.custom_name, asset_type="gift_card",
                card_template_id=a.card_template_id, single_merchant_id=a.single_merchant_id,
                balance=a.balance, days_to_expiry=days_left,
                allows_partial=a.allows_partial, code=a.code, edge_note=edge_note,
            ))
        elif a.asset_type == "credit_card":
            tid = a.card_template_id or "regular_visa"
            rate, cap, over_rate = cat.get_cashback_rate(tid, merchant_id)
            cands.append(AssetCandidate(
                id=a.id, name=a.custom_name, asset_type="credit_card",
                card_template_id=tid, balance=a.balance,
                cashback_rate=rate, monthly_cap=cap,
                monthly_spent=usage_map.get(a.id, 0.0), over_cap_rate=over_rate,
            ))

    excl_pairs = cat.get_mutual_exclusions([
        {"id": c.id, "asset_type": c.asset_type, "card_template_id": c.card_template_id}
        for c in cands
    ])
    exclusions = [MutualExclusion(asset_id_a=x, asset_id_b=y, reason=r) for x, y, r in excl_pairs]
    return cands, exclusions


def orchestrate_optimize(db: Session, user: User, body: OptimizeAPIRequest) -> OptimizationResponse:
    cat = get_catalog()
    today = dt.date.today()
    assets = db.query(UserAsset).filter(UserAsset.user_id == user.id, UserAsset.is_active == True).all()  # noqa: E712
    usage_map = _get_monthly_usage_map(db, user.id)
    history_counts = _get_user_history_counts(db, user.id)

    cands, exclusions = _build_candidates_for_merchant(assets, usage_map, body.merchant_id, body.channel, cat, today)

    # Pre-attach liquidity scores so Explainability has exact visibility
    for c in cands:
        c.liquidity_score = compute_personalized_liquidity(
            c.asset_type, c.card_template_id, c.single_merchant_id, history_counts, cat
        )

    arb_candidates: List[ArbitrageOfferCandidate] = []
    if body.include_arbitrage:
        user_clubs = [uc.club_id for uc in db.query(UserClub).filter(UserClub.user_id == user.id).all()]
        offers = cat.get_relevant_club_offers(user_clubs, body.merchant_id, body.channel)
        arb_candidates = [
            ArbitrageOfferCandidate(
                offer_id=o["id"], club_id=o["club_id"], club_name_he=o["club_name_he"],
                card_template_id=o["card_template_id"], template_name_he=o["template_name_he"],
                discount_rate=o["discount_rate"], min_amount=o["min_amount"],
                max_amount=o["max_amount"], description=o["description"],
            )
            for o in offers
        ]

    m_name = cat.merchants.get(body.merchant_id, {}).get("name_he", body.merchant_id)
    solver_req = OptimizationRequest(
        merchant_id=body.merchant_id,
        merchant_name_he=m_name,
        amount=body.amount,
        channel=body.channel,
        candidates=cands,
        arbitrage_offers=arb_candidates,
        exclusions=exclusions,
        user_history_counts=history_counts,
        include_runner_up=True,
    )

    res = solve_payment(solver_req, catalog=cat)
    res.cart_padding_alert = analyze_cart_padding(solver_req, res, catalog=cat)
    res.explanation = generate_explanation_he(solver_req, res)
    return res


def orchestrate_lookahead(db: Session, user: User, body: LookaheadAPIRequest) -> LookaheadResponse:
    cat = get_catalog()
    today = dt.date.today()
    assets = db.query(UserAsset).filter(UserAsset.user_id == user.id, UserAsset.is_active == True).all()  # noqa: E712
    usage_map = _get_monthly_usage_map(db, user.id)
    history_counts = _get_user_history_counts(db, user.id)

    wallet_cands: List[AssetCandidate] = []
    for a in assets:
        if a.expiry_date is not None and a.expiry_date < today:
            continue
        if a.asset_type in ("gift_card", "coupon") and a.balance <= 0.01:
            continue
        days_left = (a.expiry_date - today).days if a.expiry_date is not None else None
        tid = a.card_template_id
        cap = cat.templates[tid].get("monthly_cap") if tid and tid in cat.templates else None
        wallet_cands.append(AssetCandidate(
            id=a.id, name=a.custom_name, asset_type=a.asset_type,
            card_template_id=tid, single_merchant_id=a.single_merchant_id,
            balance=a.balance, days_to_expiry=days_left, allows_partial=a.allows_partial,
            discount_type=a.discount_type, discount_value=a.discount_value, min_spend=a.min_spend,
            monthly_cap=cap, monthly_spent=usage_map.get(a.id, 0.0),
        ))

    planned: List[PlannedPurchase] = []
    for idx, item in enumerate(body.purchases):
        valid_cands, exclusions = _build_candidates_for_merchant(
            assets, usage_map, item.merchant_id, item.channel, cat, today
        )
        m_name = cat.merchants.get(item.merchant_id, {}).get("name_he", item.merchant_id)
        planned.append(PlannedPurchase(
            purchase_id=f"plan_{idx + 1}",
            day_offset=item.day_offset,
            merchant_id=item.merchant_id,
            merchant_name_he=m_name,
            amount=item.amount,
            channel=item.channel,
            valid_asset_ids=[c.id for c in valid_cands],
            exclusions=exclusions,
        ))

    req = LookaheadRequest(
        purchases=planned,
        wallet_assets=wallet_cands,
        user_history_counts=history_counts,
    )
    return solve_lookahead_plan(req, catalog=cat)


def confirm_transaction_atomic(db: Session, user: User, body: ConfirmTransactionRequest) -> Dict:
    """Atomically deduct gift card balances, redeem coupons, update credit caps, and save history."""
    ym = _current_year_month()
    updated_assets = []

    for step in body.steps:
        if step.asset_type in ("arbitrage_voucher",) or step.asset_id == "fallback_cash":
            continue
        asset = db.query(UserAsset).filter(UserAsset.id == step.asset_id, UserAsset.user_id == user.id).first()
        if not asset:
            continue

        if asset.asset_type == "coupon":
            asset.balance = 0.0
            asset.is_active = False
            updated_assets.append({"id": asset.id, "name": asset.custom_name, "new_balance": 0.0})
        elif asset.asset_type == "gift_card":
            if not asset.allows_partial:
                asset.balance = 0.0
            else:
                asset.balance = round(max(0.0, asset.balance - step.amount_applied), 2)
            if asset.balance <= 0.01:
                asset.balance = 0.0
                asset.is_active = False
            updated_assets.append({"id": asset.id, "name": asset.custom_name, "new_balance": asset.balance})
        elif asset.asset_type == "credit_card":
            usage = (
                db.query(MonthlyCardUsage)
                .filter(MonthlyCardUsage.asset_id == asset.id, MonthlyCardUsage.year_month == ym)
                .first()
            )
            if not usage:
                usage = MonthlyCardUsage(user_id=user.id, asset_id=asset.id, year_month=ym, amount_spent=0.0)
                db.add(usage)
            usage.amount_spent = round(usage.amount_spent + step.amount_applied, 2)
            updated_assets.append({"id": asset.id, "name": asset.custom_name, "monthly_spent": usage.amount_spent})

    tx = Transaction(
        user_id=user.id,
        merchant_id=body.merchant_id,
        channel=body.channel,
        original_amount=body.original_amount,
        net_cash_paid=body.net_cash_paid,
        direct_savings=body.direct_savings,
        cashback_earned=body.cashback_earned,
        steps_json=[s.model_dump() for s in body.steps],
    )
    db.add(tx)
    db.commit()
    db.refresh(tx)
    return {"transaction_id": tx.id, "status": "confirmed", "updated_assets": updated_assets}
