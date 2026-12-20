"""Quantitative Benchmark Suite: OptiPay MILP vs Greedy vs FIFO-Expiry vs Baseline (Student 1).

Simulates full 30-day shopping trajectories on synthetic Israeli wallets and measures:
  - Total economic value preserved (Direct Savings + Cashback - Expired Voucher Losses)
  - Expired voucher value lost (ILS)
  - Unusable "Dust" leftover balances (0 < balance <= 15 ILS)
  - Average solve latency (ms)
"""
from __future__ import annotations

import copy
import json
import statistics
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from data.catalog_loader import CatalogGraph, get_catalog
from data.synthetic_generator import SyntheticAsset, SyntheticPurchase, SyntheticScenario, generate_benchmark_suite
from solver.milp_solver import coupon_discount_amount, solve_payment
from solver.models import (
    ArbitrageOfferCandidate,
    AssetCandidate,
    MutualExclusion,
    OptimizationRequest,
)


def _filter_candidates(
    wallet: List[SyntheticAsset],
    purch: SyntheticPurchase,
    cat: CatalogGraph,
) -> Tuple[List[AssetCandidate], List[MutualExclusion]]:
    cands: List[AssetCandidate] = []
    for a in wallet:
        if a.days_to_expiry is not None and a.days_to_expiry < purch.day:
            continue
        if a.asset_type in ("gift_card", "coupon") and a.balance <= 0.01:
            continue

        if a.asset_type == "coupon":
            if a.single_merchant_id != purch.merchant_id:
                continue
            cands.append(AssetCandidate(
                id=a.id, name=a.name, asset_type="coupon", balance=a.balance,
                days_to_expiry=(a.days_to_expiry - purch.day) if a.days_to_expiry is not None else None,
                single_merchant_id=a.single_merchant_id, discount_type=a.discount_type,
                discount_value=a.discount_value, min_spend=a.min_spend,
            ))
        elif a.asset_type == "gift_card":
            if a.card_template_id:
                ok, note = cat.is_accepted(a.card_template_id, purch.merchant_id, purch.channel)
                if not ok:
                    continue
            elif a.single_merchant_id != purch.merchant_id:
                continue
            else:
                note = ""
            cands.append(AssetCandidate(
                id=a.id, name=a.name, asset_type="gift_card", card_template_id=a.card_template_id,
                single_merchant_id=a.single_merchant_id, balance=a.balance,
                days_to_expiry=(a.days_to_expiry - purch.day) if a.days_to_expiry is not None else None,
                allows_partial=a.allows_partial, edge_note=note,
            ))
        elif a.asset_type == "credit_card":
            r, cap, ov = cat.get_cashback_rate(a.card_template_id or "regular_visa", purch.merchant_id)
            cands.append(AssetCandidate(
                id=a.id, name=a.name, asset_type="credit_card", card_template_id=a.card_template_id,
                balance=a.balance, cashback_rate=r, monthly_cap=cap, monthly_spent=a.monthly_spent, over_cap_rate=ov,
            ))

    excl_pairs = cat.get_mutual_exclusions([
        {"id": c.id, "asset_type": c.asset_type, "card_template_id": c.card_template_id}
        for c in cands
    ])
    exclusions = [MutualExclusion(asset_id_a=a, asset_id_b=b, reason=r) for a, b, r in excl_pairs]
    return cands, exclusions


def _simulate_strategy(scenario: SyntheticScenario, strategy: str, cat: CatalogGraph) -> Dict[str, float]:
    wallet = copy.deepcopy(scenario.wallet)
    wallet_map = {a.id: a for a in wallet}
    total_direct_savings = 0.0
    total_cashback = 0.0
    latencies_ms: List[float] = []

    for purch in scenario.purchases:
        cands, exclusions = _filter_candidates(wallet, purch, cat)
        t0 = time.perf_counter()

        if strategy == "optipay_milp":
            raw_offers = cat.get_relevant_club_offers(scenario.user_clubs, purch.merchant_id, purch.channel)
            arb = [
                ArbitrageOfferCandidate(
                    offer_id=o["id"], club_id=o["club_id"], club_name_he=o["club_name_he"],
                    card_template_id=o["card_template_id"], template_name_he=o["template_name_he"],
                    discount_rate=o["discount_rate"], min_amount=o["min_amount"],
                    max_amount=o["max_amount"], description=o["description"],
                )
                for o in raw_offers
            ]
            res = solve_payment(
                OptimizationRequest(
                    merchant_id=purch.merchant_id,
                    amount=purch.amount,
                    channel=purch.channel,
                    candidates=cands,
                    arbitrage_offers=arb,
                    exclusions=exclusions,
                    user_history_counts=scenario.purchase_history_counts,
                    include_runner_up=False,
                ),
                catalog=cat,
            )
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            total_direct_savings += res.total_direct_savings
            total_cashback += res.total_cashback
            for st in res.steps:
                if st.asset_id in wallet_map:
                    a = wallet_map[st.asset_id]
                    if a.asset_type == "coupon":
                        a.balance = 0.0
                    elif a.asset_type == "gift_card":
                        a.balance = 0.0 if not a.allows_partial else max(0.0, a.balance - st.amount_applied)
                    elif a.asset_type == "credit_card":
                        a.monthly_spent += st.amount_applied

        elif strategy == "greedy_discount":
            # Greedy: best eligible coupon -> highest-balance gift card (ignoring expiry/liquidity/dust) -> best cashback CC
            rem = purch.amount
            used_ids = set()
            excl_map: Dict[str, set] = {}
            for e in exclusions:
                excl_map.setdefault(e.asset_id_a, set()).add(e.asset_id_b)
                excl_map.setdefault(e.asset_id_b, set()).add(e.asset_id_a)

            coupons = sorted(
                [c for c in cands if c.asset_type == "coupon" and coupon_discount_amount(c, purch.amount) > 0],
                key=lambda c: coupon_discount_amount(c, purch.amount),
                reverse=True,
            )
            if coupons:
                best_c = coupons[0]
                d = coupon_discount_amount(best_c, purch.amount)
                rem -= d
                total_direct_savings += d
                wallet_map[best_c.id].balance = 0.0
                used_ids.add(best_c.id)

            gcs = sorted(
                [c for c in cands if c.asset_type == "gift_card" and not (excl_map.get(c.id, set()) & used_ids)],
                key=lambda c: c.balance,
                reverse=True,
            )
            for g in gcs:
                if rem <= 0.01:
                    break
                if not g.allows_partial and g.balance > rem * 1.1:
                    continue
                use = min(rem, g.balance)
                rem -= use
                wallet_map[g.id].balance = 0.0 if not g.allows_partial else max(0.0, wallet_map[g.id].balance - use)
                used_ids.add(g.id)

            if rem > 0.01:
                ccs = sorted([c for c in cands if c.asset_type == "credit_card"], key=lambda c: c.cashback_rate, reverse=True)
                if ccs:
                    k = ccs[0]
                    rem_cap = rem if k.monthly_cap is None else max(0.0, k.monthly_cap - k.monthly_spent)
                    in_cap = min(rem, rem_cap)
                    total_cashback += in_cap * k.cashback_rate + (rem - in_cap) * k.over_cap_rate
                    wallet_map[k.id].monthly_spent += rem
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        elif strategy == "fifo_expiry":
            # FIFO: blindly burns soonest-expiring gift card first, ignores coupons & club arbitrage
            rem = purch.amount
            gcs = sorted(
                [c for c in cands if c.asset_type == "gift_card"],
                key=lambda c: c.days_to_expiry if c.days_to_expiry is not None else 9999,
            )
            for g in gcs:
                if rem <= 0.01:
                    break
                use = min(rem, g.balance)
                rem -= use
                wallet_map[g.id].balance = 0.0 if not g.allows_partial else max(0.0, wallet_map[g.id].balance - use)

            if rem > 0.01:
                ccs = [c for c in cands if c.asset_type == "credit_card"]
                if ccs:
                    k = ccs[0]
                    rem_cap = rem if k.monthly_cap is None else max(0.0, k.monthly_cap - k.monthly_spent)
                    in_cap = min(rem, rem_cap)
                    total_cashback += in_cap * k.cashback_rate + (rem - in_cap) * k.over_cap_rate
                    wallet_map[k.id].monthly_spent += rem
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

        elif strategy == "default_credit_card":
            # Baseline: always pays with regular_visa (0% cashback)
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

    # End-of-month accounting (day 30)
    expired_loss = sum(
        a.balance for a in wallet
        if a.asset_type == "gift_card" and a.days_to_expiry is not None and a.days_to_expiry <= 30 and a.balance > 0.01
    )
    dust_leftover = sum(
        a.balance for a in wallet
        if a.asset_type == "gift_card" and 0.01 < a.balance <= 15.0 and (a.days_to_expiry is None or a.days_to_expiry > 30)
    )
    net_economic_gain = total_direct_savings + total_cashback - expired_loss - 0.5 * dust_leftover

    return {
        "direct_savings": round(total_direct_savings, 2),
        "cashback": round(total_cashback, 2),
        "expired_loss": round(expired_loss, 2),
        "dust_leftover": round(dust_leftover, 2),
        "net_economic_gain": round(net_economic_gain, 2),
        "avg_latency_ms": round(statistics.mean(latencies_ms) if latencies_ms else 0.0, 2),
    }


def run_benchmarks(num_scenarios: int = 50, purchases_per_scenario: int = 20, save_chart_path: Optional[str] = None) -> Dict:
    cat = get_catalog()
    suite = generate_benchmark_suite(num_scenarios=num_scenarios, purchases_per_scenario=purchases_per_scenario)
    strategies = ["optipay_milp", "greedy_discount", "fifo_expiry", "default_credit_card"]
    agg: Dict[str, Dict[str, float]] = {}

    for strat in strategies:
        rows = [_simulate_strategy(sc, strat, cat) for sc in suite]
        agg[strat] = {
            k: round(statistics.mean(r[k] for r in rows), 2)
            for k in rows[0].keys()
        }

    if save_chart_path:
        try:
            import matplotlib.pyplot as plt
            labels = ["OptiPay MILP", "Greedy Discount", "FIFO Expiry", "Default Card"]
            net_gains = [agg[s]["net_economic_gain"] for s in strategies]
            exp_losses = [agg[s]["expired_loss"] for s in strategies]

            fig, axes = plt.subplots(1, 2, figsize=(11, 4.5))
            colors = ["#2563eb", "#64748b", "#f59e0b", "#cbd5e1"]
            axes[0].bar(labels, net_gains, color=colors)
            axes[0].set_title("Net Monthly Economic Gain (ILS)")
            axes[0].set_ylabel("ILS / Month")
            axes[0].axhline(0, color="black", linewidth=0.8)

            axes[1].bar(labels, exp_losses, color=["#16a34a", "#dc2626", "#f59e0b", "#991b1b"])
            axes[1].set_title("Expired Voucher Value Lost (ILS - Lower is Better)")
            axes[1].set_ylabel("ILS Lost / Month")

            for ax in axes:
                ax.tick_params(axis="x", rotation=15)
            plt.tight_layout()
            Path(save_chart_path).parent.mkdir(parents=True, exist_ok=True)
            plt.savefig(save_chart_path, dpi=150)
            plt.close(fig)
        except Exception as exc:
            agg["chart_warning"] = str(exc)

    return {"num_scenarios": num_scenarios, "purchases_per_scenario": purchases_per_scenario, "results": agg}


if __name__ == "__main__":
    summary = run_benchmarks(num_scenarios=30, purchases_per_scenario=20)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
