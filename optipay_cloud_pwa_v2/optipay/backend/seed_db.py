"""Idempotent Database Seeder: Global Catalog + Reusable Sample Wallet Seeder (Student 2 & 3)."""
from __future__ import annotations

import datetime as dt
import json

from sqlalchemy.orm import Session

from backend.auth import hash_password
from backend.config import DEMO_USER_EMAIL, DEMO_USER_PASSWORD
from backend.database import Base, SessionLocal, engine
from backend.db_models import (
    AcceptanceEdge,
    CardTemplate,
    Club,
    ClubOffer,
    ExclusionRule,
    Merchant,
    MonthlyCardUsage,
    Transaction,
    User,
    UserAsset,
    UserClub,
)
from data.catalog_loader import DEFAULT_CATALOG_PATH


def seed_global_catalog(db: Session) -> None:
    if db.query(Merchant).count() > 0:
        return

    with open(DEFAULT_CATALOG_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    for m in data["merchants"]:
        db.add(Merchant(**m))
    for t in data["card_templates"]:
        db.add(CardTemplate(**t))
    for c in data.get("clubs", []):
        db.add(Club(**c))
    db.flush()

    for e in data["acceptance_edges"]:
        db.add(AcceptanceEdge(**e))
    for r in data.get("exclusion_rules", []):
        db.add(ExclusionRule(**r))
    for o in data.get("club_offers", []):
        db.add(ClubOffer(**o))

    db.commit()


def populate_sample_wallet_for_user(db: Session, user: User) -> None:
    """Seed a realistic Israeli demo wallet (gift cards, coupons, near-cap CC, clubs & history) for a user."""
    today = dt.date.today()
    ym = today.strftime("%Y-%m")

    for cid in ("hitechzone", "max_exec"):
        db.add(UserClub(user_id=user.id, club_id=cid))

    demo_assets = [
        UserAsset(
            user_id=user.id, asset_type="gift_card", card_template_id="buyme_all",
            custom_name="BuyMe ALL (מתנה מהעבודה)", balance=400.0,
            expiry_date=today + dt.timedelta(days=110), allows_partial=True, code="BM-994102",
        ),
        UserAsset(
            user_id=user.id, asset_type="gift_card", card_template_id="dream_card",
            custom_name="Dream Card (פג בקרוב!)", balance=200.0,
            expiry_date=today + dt.timedelta(days=9), allows_partial=True, code="DC-448219",
        ),
        UserAsset(
            user_id=user.id, asset_type="gift_card", card_template_id="tav_hazahav",
            custom_name="תו הזהב לחג", balance=350.0,
            expiry_date=today + dt.timedelta(days=45), allows_partial=True, code="4580-7712-9011",
        ),
        UserAsset(
            user_id=user.id, asset_type="gift_card", card_template_id="castro_gift",
            custom_name="גיפטקארד קסטרו-הודיס", balance=180.0,
            expiry_date=today + dt.timedelta(days=14), allows_partial=True, code="CS-551029",
        ),
        UserAsset(
            user_id=user.id, asset_type="gift_card", card_template_id="buyme_chef",
            custom_name="BuyMe Chef למסעדות", balance=250.0,
            expiry_date=today + dt.timedelta(days=25), allows_partial=True, code="BMC-110293",
        ),
        UserAsset(
            user_id=user.id, asset_type="coupon", single_merchant_id="terminal_x",
            custom_name="קופון Terminal X - 50 ₪ מעל 200 ₪", balance=50.0,
            expiry_date=today + dt.timedelta(days=12), discount_type="fixed",
            discount_value=50.0, min_spend=200.0, code="TX50WIN",
        ),
        UserAsset(
            user_id=user.id, asset_type="coupon", single_merchant_id="fox",
            custom_name="קופון 15% הנחה ב-FOX (מעל 150 ₪)", balance=15.0,
            expiry_date=today + dt.timedelta(days=18), discount_type="percent",
            discount_value=15.0, min_spend=150.0, code="FOX15",
        ),
        UserAsset(
            user_id=user.id, asset_type="credit_card", card_template_id="max_back",
            custom_name="Max Back Total", balance=50000.0,
        ),
        UserAsset(
            user_id=user.id, asset_type="credit_card", card_template_id="cal_fixback",
            custom_name="Cal FixBack (קרוב לתקרה)", balance=50000.0,
        ),
        UserAsset(
            user_id=user.id, asset_type="credit_card", card_template_id="isracard_cashback_plus",
            custom_name="ישראכרט CashBack+", balance=50000.0,
        ),
    ]
    for a in demo_assets:
        db.add(a)
    db.flush()

    for a in demo_assets:
        if a.card_template_id == "cal_fixback":
            db.add(MonthlyCardUsage(user_id=user.id, asset_id=a.id, year_month=ym, amount_spent=4820.0))
        elif a.card_template_id == "max_back":
            db.add(MonthlyCardUsage(user_id=user.id, asset_id=a.id, year_month=ym, amount_spent=3150.0))
        elif a.card_template_id == "isracard_cashback_plus":
            db.add(MonthlyCardUsage(user_id=user.id, asset_id=a.id, year_month=ym, amount_spent=1900.0))

    hist = [
        ("shufersal", "physical", 420.0, 220.0, 0.0, 4.40),
        ("terminal_x", "online", 310.0, 110.0, 45.0, 1.65),
        ("landwer", "physical", 165.0, 165.0, 0.0, 4.13),
        ("super_pharm", "physical", 190.0, 190.0, 0.0, 3.80),
        ("fox", "physical", 260.0, 60.0, 39.0, 0.90),
    ]
    for idx, (mid, ch, orig, net, sav, cb) in enumerate(hist):
        db.add(Transaction(
            user_id=user.id, merchant_id=mid, channel=ch,
            original_amount=orig, net_cash_paid=net,
            direct_savings=sav, cashback_earned=cb,
            steps_json=[], created_at=dt.datetime.utcnow() - dt.timedelta(days=idx * 3 + 1),
        ))


def seed_demo_user(db: Session) -> User:
    user = db.query(User).filter(User.email == DEMO_USER_EMAIL).first()
    if user:
        return user

    user = User(
        email=DEMO_USER_EMAIL,
        full_name="סטודנט דמו (OptiPay)",
        password_hash=hash_password(DEMO_USER_PASSWORD),
    )
    db.add(user)
    db.flush()
    populate_sample_wallet_for_user(db, user)
    db.commit()
    return user


def init_and_seed() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_global_catalog(db)
        seed_demo_user(db)
    finally:
        db.close()
