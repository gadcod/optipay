"""Pydantic schemas for OptiPay Solver Engine (Student 1)."""
from __future__ import annotations

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class AssetCandidate(BaseModel):
    """A pre-filtered valid payment asset eligible for the current transaction."""
    id: str
    name: str
    asset_type: Literal["gift_card", "coupon", "credit_card"]
    card_template_id: Optional[str] = None
    single_merchant_id: Optional[str] = None
    balance: float = Field(..., ge=0.0)
    days_to_expiry: Optional[int] = None
    allows_partial: bool = True
    code: Optional[str] = None
    edge_note: str = ""

    # Coupon-specific fields
    discount_type: Optional[Literal["percent", "fixed"]] = None
    discount_value: float = 0.0
    min_spend: float = 0.0

    # Credit-card-specific fields
    cashback_rate: float = 0.0
    monthly_cap: Optional[float] = None
    monthly_spent: float = 0.0
    over_cap_rate: float = 0.0

    # Precomputed or computed liquidity score in [0, 1]
    liquidity_score: Optional[float] = None


class ArbitrageOfferCandidate(BaseModel):
    """A Just-in-Time voucher the user can purchase right now via a consumer club."""
    offer_id: str
    club_id: str
    club_name_he: str
    card_template_id: str
    template_name_he: str
    discount_rate: float = Field(..., gt=0.0, lt=1.0)
    min_amount: float = 0.0
    max_amount: float = 1000.0
    description: str = ""


class MutualExclusion(BaseModel):
    asset_id_a: str
    asset_id_b: str
    reason: str = ""


class SolverWeights(BaseModel):
    w_exp: float = 0.55          # Expiration urgency multiplier (per ILS)
    exp_lambda: float = 0.045    # Exponential decay rate (half-life ~15.4 days)
    w_liq: float = 0.08          # Liquidity preservation weight (per ILS)
    w_dust: float = 5.0          # Flat penalty for leaving unusable dust balance
    dust_threshold: float = 15.0 # Leftover <= 15 ILS considered "dust"
    w_split: float = 0.50        # Small friction penalty per additional payment instrument
    w_arbitrage_friction: float = 3.0  # Effort friction to buy a voucher on the spot
    personalized_alpha: float = 0.55   # Blend between personalized and global liquidity


class OptimizationRequest(BaseModel):
    merchant_id: str
    merchant_name_he: str = ""
    amount: float = Field(..., gt=0.0)
    channel: Literal["online", "physical"] = "physical"
    candidates: List[AssetCandidate] = Field(default_factory=list)
    arbitrage_offers: List[ArbitrageOfferCandidate] = Field(default_factory=list)
    exclusions: List[MutualExclusion] = Field(default_factory=list)
    user_history_counts: Dict[str, int] = Field(default_factory=dict)
    weights: SolverWeights = Field(default_factory=SolverWeights)
    include_runner_up: bool = True


class PaymentStep(BaseModel):
    step_order: int
    asset_id: str
    name: str
    asset_type: Literal["coupon", "gift_card", "arbitrage_voucher", "credit_card"]
    amount_applied: float
    direct_savings: float = 0.0
    cashback_earned: float = 0.0
    remaining_balance_after: Optional[float] = None
    days_to_expiry: Optional[int] = None
    liquidity_score: Optional[float] = None
    code: Optional[str] = None
    action_instruction: str = ""
    club_id: Optional[str] = None


class ScoreBreakdown(BaseModel):
    total_objective_score: float
    direct_savings_value: float
    cashback_value: float
    expiration_urgency_bonus: float
    liquidity_penalty: float
    dust_penalty: float
    split_penalty: float


class RunnerUpAlternative(BaseModel):
    steps_summary: List[str]
    total_objective_score: float
    score_gap: float
    direct_savings_and_cashback: float
    primary_asset_ids: List[str]


class OptimizationResponse(BaseModel):
    status: Literal["optimal", "feasible", "infeasible"]
    merchant_id: str
    merchant_name_he: str
    original_amount: float
    net_cash_out_of_pocket: float
    total_direct_savings: float
    total_cashback: float
    total_economic_benefit: float
    steps: List[PaymentStep]
    score_breakdown: ScoreBreakdown
    runner_up: Optional[RunnerUpAlternative] = None
    solve_time_ms: float
    explanation: Optional[str] = None
    cart_padding_alert: Optional[Dict] = None


class PlannedPurchase(BaseModel):
    purchase_id: str
    day_offset: int = Field(0, ge=0)
    merchant_id: str
    merchant_name_he: str = ""
    amount: float = Field(..., gt=0.0)
    channel: Literal["online", "physical"] = "physical"
    valid_asset_ids: List[str] = Field(default_factory=list)
    exclusions: List[MutualExclusion] = Field(default_factory=list)


class LookaheadRequest(BaseModel):
    purchases: List[PlannedPurchase]
    wallet_assets: List[AssetCandidate]
    user_history_counts: Dict[str, int] = Field(default_factory=dict)
    weights: SolverWeights = Field(default_factory=SolverWeights)


class LookaheadPurchasePlan(BaseModel):
    purchase_id: str
    day_offset: int
    merchant_id: str
    merchant_name_he: str
    amount: float
    steps: List[PaymentStep]
    total_direct_savings: float
    total_cashback: float


class LookaheadResponse(BaseModel):
    status: Literal["optimal", "feasible", "infeasible"]
    plans: List[LookaheadPurchasePlan]
    total_objective_score: float
    myopic_objective_score: float
    lookahead_advantage_score: float
    total_savings_and_cashback: float
    solve_time_ms: float
    summary_he: str = ""
