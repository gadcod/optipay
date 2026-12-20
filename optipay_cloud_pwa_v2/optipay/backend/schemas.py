"""API Request/Response Pydantic Contracts (Student 2)."""
from __future__ import annotations

import datetime as dt
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from solver.models import PaymentStep


class RegisterRequest(BaseModel):
    email: str
    full_name: str
    password: str = Field(..., min_length=4)


class LoginRequest(BaseModel):
    email: str
    password: str


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    email: str
    full_name: str


class UserAssetCreate(BaseModel):
    asset_type: Literal["gift_card", "coupon", "credit_card"]
    card_template_id: Optional[str] = None
    single_merchant_id: Optional[str] = None
    custom_name: Optional[str] = None
    balance: float = Field(0.0, ge=0.0)
    expiry_date: Optional[dt.date] = None
    allows_partial: bool = True
    code: Optional[str] = None
    discount_type: Optional[Literal["percent", "fixed"]] = None
    discount_value: float = 0.0
    min_spend: float = 0.0


class UserAssetUpdate(BaseModel):
    custom_name: Optional[str] = None
    balance: Optional[float] = Field(None, ge=0.0)
    expiry_date: Optional[dt.date] = None
    code: Optional[str] = None
    is_active: Optional[bool] = None


class UserAssetOut(BaseModel):
    id: str
    asset_type: str
    card_template_id: Optional[str]
    single_merchant_id: Optional[str]
    custom_name: str
    balance: float
    expiry_date: Optional[dt.date]
    days_to_expiry: Optional[int] = None
    allows_partial: bool
    code: Optional[str]
    discount_type: Optional[str]
    discount_value: float
    min_spend: float
    is_active: bool
    monthly_spent: float = 0.0
    monthly_cap: Optional[float] = None
    liquidity_score: Optional[float] = None


class ClubUpdateRequest(BaseModel):
    club_ids: List[str]


class OptimizeAPIRequest(BaseModel):
    merchant_id: str
    amount: float = Field(..., gt=0.0)
    channel: Literal["online", "physical"] = "physical"
    include_arbitrage: bool = True


class PlannedItemInput(BaseModel):
    merchant_id: str
    amount: float = Field(..., gt=0.0)
    channel: Literal["online", "physical"] = "physical"
    day_offset: int = Field(0, ge=0)


class LookaheadAPIRequest(BaseModel):
    purchases: List[PlannedItemInput] = Field(..., min_length=1, max_length=8)


class ConfirmTransactionRequest(BaseModel):
    merchant_id: str
    channel: Literal["online", "physical"] = "physical"
    original_amount: float = Field(..., gt=0.0)
    net_cash_paid: float = Field(..., ge=0.0)
    direct_savings: float = Field(0.0, ge=0.0)
    cashback_earned: float = Field(0.0, ge=0.0)
    steps: List[PaymentStep]


class IngestTextRequest(BaseModel):
    text: str = Field(..., min_length=3)
