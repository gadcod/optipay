"""SQLAlchemy ORM Models: Separated Global Catalog & User Wallet Layers (Student 2)."""
from __future__ import annotations

import datetime as dt
import uuid

from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from backend.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


# =====================================================================
# LAYER 1: GLOBAL CATALOG (Shared across all users)
# =====================================================================

class Merchant(Base):
    __tablename__ = "merchants"

    id = Column(String(64), primary_key=True)
    name_he = Column(String(120), nullable=False, index=True)
    name_en = Column(String(120), nullable=False, index=True)
    aliases = Column(JSON, default=list)
    category = Column(String(64), nullable=False, index=True)
    retail_group = Column(String(64), nullable=False, default="independent")


class CardTemplate(Base):
    __tablename__ = "card_templates"

    id = Column(String(64), primary_key=True)
    name_he = Column(String(140), nullable=False, index=True)
    name_en = Column(String(140), nullable=False, index=True)
    aliases = Column(JSON, default=list)
    asset_type = Column(String(32), nullable=False)  # 'gift_card' | 'credit_card'
    allows_partial = Column(Boolean, default=True)
    default_cashback_rate = Column(Float, default=0.0)
    monthly_cap = Column(Float, nullable=True)
    over_cap_rate = Column(Float, default=0.0)
    category_rates = Column(JSON, default=dict)
    description = Column(Text, default="")


class AcceptanceEdge(Base):
    __tablename__ = "acceptance_edges"

    id = Column(Integer, primary_key=True, autoincrement=True)
    card_template_id = Column(String(64), ForeignKey("card_templates.id"), nullable=False, index=True)
    merchant_id = Column(String(64), ForeignKey("merchants.id"), nullable=False, index=True)
    valid_online = Column(Boolean, default=True)
    valid_physical = Column(Boolean, default=True)
    note = Column(String(255), default="")

    __table_args__ = (
        UniqueConstraint("card_template_id", "merchant_id", name="uq_acceptance_edge"),
    )


class ExclusionRule(Base):
    __tablename__ = "exclusion_rules"

    id = Column(String(64), primary_key=True)
    type_a = Column(String(96), nullable=False)
    type_b = Column(String(96), nullable=False)
    reason = Column(String(255), default="")


class Club(Base):
    __tablename__ = "clubs"

    id = Column(String(64), primary_key=True)
    name_he = Column(String(120), nullable=False)
    name_en = Column(String(120), nullable=False)


class ClubOffer(Base):
    __tablename__ = "club_offers"

    id = Column(String(64), primary_key=True)
    club_id = Column(String(64), ForeignKey("clubs.id"), nullable=False, index=True)
    card_template_id = Column(String(64), ForeignKey("card_templates.id"), nullable=False)
    discount_rate = Column(Float, nullable=False)
    min_amount = Column(Float, default=0.0)
    max_amount = Column(Float, default=1000.0)
    description = Column(String(255), default="")


# =====================================================================
# LAYER 2: USER WALLET & TRANSACTIONS (Personal per user)
# =====================================================================

class User(Base):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True, default=_uuid)
    email = Column(String(160), unique=True, nullable=False, index=True)
    full_name = Column(String(120), nullable=False)
    password_hash = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=dt.datetime.utcnow)

    assets = relationship("UserAsset", back_populates="user", cascade="all, delete-orphan")
    clubs = relationship("UserClub", back_populates="user", cascade="all, delete-orphan")


class UserClub(Base):
    __tablename__ = "user_clubs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    club_id = Column(String(64), ForeignKey("clubs.id"), nullable=False)

    user = relationship("User", back_populates="clubs")
    __table_args__ = (UniqueConstraint("user_id", "club_id", name="uq_user_club"),)


class UserAsset(Base):
    __tablename__ = "user_assets"

    id = Column(String(36), primary_key=True, default=_uuid)
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    asset_type = Column(String(32), nullable=False)  # 'gift_card' | 'coupon' | 'credit_card'
    card_template_id = Column(String(64), ForeignKey("card_templates.id"), nullable=True)
    single_merchant_id = Column(String(64), ForeignKey("merchants.id"), nullable=True)

    custom_name = Column(String(140), nullable=False)
    balance = Column(Float, nullable=False, default=0.0)
    expiry_date = Column(Date, nullable=True)
    allows_partial = Column(Boolean, default=True)
    code = Column(String(120), nullable=True)

    # Coupon fields
    discount_type = Column(String(16), nullable=True)  # 'percent' | 'fixed'
    discount_value = Column(Float, default=0.0)
    min_spend = Column(Float, default=0.0)

    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=dt.datetime.utcnow)

    user = relationship("User", back_populates="assets")


class MonthlyCardUsage(Base):
    __tablename__ = "monthly_card_usage"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    asset_id = Column(String(36), ForeignKey("user_assets.id"), nullable=False, index=True)
    year_month = Column(String(7), nullable=False)  # e.g. '2026-12'
    amount_spent = Column(Float, default=0.0)

    __table_args__ = (UniqueConstraint("asset_id", "year_month", name="uq_asset_month"),)


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(String(36), primary_key=True, default=_uuid)
    user_id = Column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    merchant_id = Column(String(64), ForeignKey("merchants.id"), nullable=False)
    channel = Column(String(16), default="physical")
    original_amount = Column(Float, nullable=False)
    net_cash_paid = Column(Float, nullable=False)
    direct_savings = Column(Float, default=0.0)
    cashback_earned = Column(Float, default=0.0)
    steps_json = Column(JSON, default=list)
    created_at = Column(DateTime, default=dt.datetime.utcnow)
