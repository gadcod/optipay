"""OptiPay FastAPI Application Entry Point — Cloud & PWA Ready (Student 2)."""
from __future__ import annotations

import datetime as dt
import logging
import secrets
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from backend.auth import create_access_token, decode_access_token, hash_password, verify_password
from backend.config import (
    ALLOW_PUBLIC_DEMO_FALLBACK,
    ALLOWED_ORIGINS,
    DEMO_USER_EMAIL,
    ENVIRONMENT,
    IS_PRODUCTION,
    JWT_SECRET,
    RATE_LIMIT_AUTH_PER_MIN,
    RATE_LIMIT_OPTIMIZE_PER_MIN,
)
from backend.database import get_db
from backend.db_models import MonthlyCardUsage, Transaction, User, UserAsset, UserClub
from backend.rate_limit import extract_client_ip, rate_limiter
from backend.schemas import (
    AuthResponse,
    ClubUpdateRequest,
    ConfirmTransactionRequest,
    IngestTextRequest,
    LoginRequest,
    LookaheadAPIRequest,
    OptimizeAPIRequest,
    RegisterRequest,
    UserAssetCreate,
    UserAssetOut,
    UserAssetUpdate,
)
from backend.seed_db import init_and_seed, populate_sample_wallet_for_user
from backend.services.payment_orchestrator import (
    confirm_transaction_atomic,
    orchestrate_lookahead,
    orchestrate_optimize,
)
from backend.services.search_service import search_merchants, search_templates
from data.catalog_loader import get_catalog
from ingestion.ocr_parser import parse_voucher_image
from ingestion.sms_parser import parse_voucher_text
from solver.liquidity import compute_global_liquidity

logger = logging.getLogger("optipay")

app = FastAPI(
    title="OptiPay API — Combinatorial Payment Optimizer",
    version="2.0.0",
    description="MILP-powered Israeli payment optimization engine with Global Catalog, Smart Ingestion, Lookahead & PWA.",
)

if ALLOWED_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=ALLOWED_ORIGINS,
        allow_credentials=(ALLOWED_ORIGINS != ["*"]),
        allow_methods=["*"],
        allow_headers=["*"],
    )


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


def _enforce_rate_limit(request: Request, bucket: str, max_per_min: int) -> None:
    ip = extract_client_ip(dict(request.headers), request.client.host if request.client else None)
    allowed, retry_after = rate_limiter.check(f"{bucket}:{ip}", max_requests=max_per_min, window_seconds=60)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"בוצעו יותר מדי בקשות. נא לנסות שוב בעוד {retry_after} שניות.",
            headers={"Retry-After": str(retry_after)},
        )


def limit_optimize(request: Request) -> None:
    _enforce_rate_limit(request, "optimize", RATE_LIMIT_OPTIMIZE_PER_MIN)


def limit_auth(request: Request) -> None:
    _enforce_rate_limit(request, "auth", RATE_LIMIT_AUTH_PER_MIN)


@app.on_event("startup")
def on_startup() -> None:
    if IS_PRODUCTION and JWT_SECRET == "optipay-dev-secret-change-in-production":
        logger.warning("SECURITY WARNING: Default JWT_SECRET detected in production! Set JWT_SECRET env var.")
    init_and_seed()


def get_current_user(
    authorization: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    """
    Resolve authenticated user via Bearer JWT.
    - In development (ALLOW_PUBLIC_DEMO_FALLBACK=True): falls back to shared demo user for instant local demo.
    - In production (ALLOW_PUBLIC_DEMO_FALLBACK=False): strictly requires JWT (or POST /api/auth/guest for isolated sandbox).
    """
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        payload = decode_access_token(token)
        if not payload:
            raise HTTPException(status_code=401, detail="טוקן לא תקף או שפג תוקפו — יש להתחבר מחדש")
        user = db.query(User).filter(User.id == payload["sub"]).first()
        if not user:
            raise HTTPException(status_code=401, detail="משתמש לא נמצא")
        return user

    if not ALLOW_PUBLIC_DEMO_FALLBACK:
        raise HTTPException(
            status_code=401,
            detail="נדרשת התחברות (או כניסה כאורח עם ארנק מבודד)",
        )

    demo = db.query(User).filter(User.email == DEMO_USER_EMAIL).first()
    if not demo:
        init_and_seed()
        demo = db.query(User).filter(User.email == DEMO_USER_EMAIL).first()
    return demo


# =====================================================================
# STATIC FRONTEND & PWA ASSETS (/, /manifest.webmanifest, /sw.js, /icons/*)
# =====================================================================

STATIC_DIR = Path(__file__).resolve().parent.parent / "frontend" / "static_app"
STATIC_UI = STATIC_DIR / "index.html"


@app.get("/", include_in_schema=False)
def serve_frontend():
    if STATIC_UI.exists():
        return FileResponse(STATIC_UI, media_type="text/html; charset=utf-8")
    return {"message": "OptiPay API is running. Visit /docs for Swagger UI."}


@app.get("/manifest.webmanifest", include_in_schema=False)
def serve_manifest():
    manifest_path = STATIC_DIR / "manifest.webmanifest"
    if not manifest_path.exists():
        raise HTTPException(status_code=404, detail="Manifest not found")
    return FileResponse(manifest_path, media_type="application/manifest+json")


@app.get("/sw.js", include_in_schema=False)
def serve_service_worker():
    sw_path = STATIC_DIR / "sw.js"
    if not sw_path.exists():
        raise HTTPException(status_code=404, detail="Service Worker not found")
    return FileResponse(
        sw_path,
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/", "Cache-Control": "no-cache"},
    )


@app.get("/icons/{filename}", include_in_schema=False)
def serve_pwa_icon(filename: str):
    if "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    icon_path = STATIC_DIR / "icons" / filename
    if not icon_path.exists():
        raise HTTPException(status_code=404, detail="Icon not found")
    return FileResponse(icon_path, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/health")
def health():
    cat = get_catalog()
    return {
        "status": "ok",
        "environment": ENVIRONMENT,
        "auth_required": not ALLOW_PUBLIC_DEMO_FALLBACK,
        "merchants_count": len(cat.merchants),
        "templates_count": len(cat.templates),
        "edges_count": len(cat.edges),
    }


# =====================================================================
# AUTHENTICATION, ISOLATED GUEST SANDBOX & ACCOUNT DELETION
# =====================================================================

@app.post("/api/auth/register", response_model=AuthResponse, dependencies=[Depends(limit_auth)])
def register(body: RegisterRequest, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=400, detail="כתובת האימייל כבר רשומה במערכת")
    user = User(email=email, full_name=body.full_name.strip(), password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    db.refresh(user)
    token = create_access_token(user.id, user.email)
    return AuthResponse(access_token=token, user_id=user.id, email=user.email, full_name=user.full_name)


@app.post("/api/auth/login", response_model=AuthResponse, dependencies=[Depends(limit_auth)])
def login(body: LoginRequest, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="אימייל או סיסמה שגויים")
    token = create_access_token(user.id, user.email)
    return AuthResponse(access_token=token, user_id=user.id, email=user.email, full_name=user.full_name)


@app.post("/api/auth/guest", response_model=AuthResponse, dependencies=[Depends(limit_auth)])
def create_guest_sandbox(db: Session = Depends(get_db)):
    """
    Create an isolated guest user pre-loaded with the sample Israeli wallet.
    Safe for public internet deployments: each visitor gets their own sandboxed wallet!
    """
    short_id = uuid.uuid4().hex[:8]
    guest_email = f"guest_{short_id}@optipay.guest"
    user = User(
        email=guest_email,
        full_name=f"אורח דמו ({short_id[:4]})",
        password_hash=hash_password(secrets.token_urlsafe(16)),
    )
    db.add(user)
    db.flush()
    populate_sample_wallet_for_user(db, user)
    db.commit()
    db.refresh(user)
    token = create_access_token(user.id, user.email)
    return AuthResponse(access_token=token, user_id=user.id, email=user.email, full_name=user.full_name)


@app.get("/api/auth/me")
def get_me(user: User = Depends(get_current_user)):
    return {
        "user_id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "is_guest": user.email.endswith("@optipay.guest"),
        "environment": ENVIRONMENT,
    }


@app.delete("/api/auth/me")
def delete_my_account(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Delete current user and all personal wallet/transaction data (required by Apple App Store rules)."""
    if user.email == DEMO_USER_EMAIL and ALLOW_PUBLIC_DEMO_FALLBACK:
        raise HTTPException(status_code=400, detail="לא ניתן למחוק את חשבון הדמו המקומי")
    db.query(MonthlyCardUsage).filter(MonthlyCardUsage.user_id == user.id).delete()
    db.query(Transaction).filter(Transaction.user_id == user.id).delete()
    db.delete(user)
    db.commit()
    return {"deleted": True, "email": user.email}


# =====================================================================
# GLOBAL CATALOG & AUTOCOMPLETE SEARCH
# =====================================================================

@app.get("/api/catalog/merchants")
def api_search_merchants(q: str = Query(""), limit: int = Query(15, ge=1, le=120)):
    return {"items": search_merchants(q, limit=limit)}


@app.get("/api/catalog/templates")
def api_search_templates(q: str = Query(""), asset_type: Optional[str] = Query(None)):
    cat = get_catalog()
    items = search_templates(q, asset_type=asset_type)
    enriched = []
    for t in items:
        row = dict(t)
        row["merchant_count"] = len(cat.get_accepted_merchants(t["id"]))
        row["global_liquidity"] = compute_global_liquidity(t["asset_type"], t["id"], catalog=cat)
        enriched.append(row)
    return {"items": enriched}


@app.get("/api/catalog/clubs")
def api_list_clubs():
    cat = get_catalog()
    return {"clubs": list(cat.clubs.values()), "offers": cat.club_offers}


# =====================================================================
# USER WALLET & CLUBS CRUD
# =====================================================================

def _serialize_asset(a: UserAsset, usage_map: dict) -> UserAssetOut:
    cat = get_catalog()
    today = dt.date.today()
    days_left = (a.expiry_date - today).days if a.expiry_date is not None else None
    cap = cat.templates[a.card_template_id].get("monthly_cap") if a.card_template_id and a.card_template_id in cat.templates else None
    liq = compute_global_liquidity(a.asset_type, a.card_template_id, a.single_merchant_id, cat)
    return UserAssetOut(
        id=a.id,
        asset_type=a.asset_type,
        card_template_id=a.card_template_id,
        single_merchant_id=a.single_merchant_id,
        custom_name=a.custom_name,
        balance=round(a.balance, 2),
        expiry_date=a.expiry_date,
        days_to_expiry=days_left,
        allows_partial=a.allows_partial,
        code=a.code,
        discount_type=a.discount_type,
        discount_value=a.discount_value,
        min_spend=a.min_spend,
        is_active=a.is_active,
        monthly_spent=round(usage_map.get(a.id, 0.0), 2),
        monthly_cap=cap,
        liquidity_score=liq,
    )


@app.get("/api/wallet/assets", response_model=List[UserAssetOut])
def list_wallet_assets(
    include_inactive: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    q = db.query(UserAsset).filter(UserAsset.user_id == user.id)
    if not include_inactive:
        q = q.filter(UserAsset.is_active == True)  # noqa: E712
    assets = q.order_by(UserAsset.expiry_date.asc().nullslast()).all()
    ym = dt.date.today().strftime("%Y-%m")
    usage_rows = db.query(MonthlyCardUsage).filter(MonthlyCardUsage.user_id == user.id, MonthlyCardUsage.year_month == ym).all()
    usage_map = {r.asset_id: r.amount_spent for r in usage_rows}
    return [_serialize_asset(a, usage_map) for a in assets]


@app.post("/api/wallet/assets", response_model=UserAssetOut)
def create_wallet_asset(
    body: UserAssetCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    cat = get_catalog()
    name = body.custom_name
    if not name:
        if body.card_template_id and body.card_template_id in cat.templates:
            name = cat.templates[body.card_template_id]["name_he"]
        elif body.single_merchant_id and body.single_merchant_id in cat.merchants:
            prefix = "קופון " if body.asset_type == "coupon" else "זיכוי "
            name = prefix + cat.merchants[body.single_merchant_id]["name_he"]
        else:
            name = "אמצעי תשלום חדש"

    balance = 50000.0 if body.asset_type == "credit_card" and body.balance == 0 else body.balance
    asset = UserAsset(
        user_id=user.id,
        asset_type=body.asset_type,
        card_template_id=body.card_template_id,
        single_merchant_id=body.single_merchant_id,
        custom_name=name,
        balance=balance,
        expiry_date=body.expiry_date,
        allows_partial=body.allows_partial,
        code=body.code,
        discount_type=body.discount_type,
        discount_value=body.discount_value,
        min_spend=body.min_spend,
    )
    db.add(asset)
    db.commit()
    db.refresh(asset)
    return _serialize_asset(asset, {})


@app.patch("/api/wallet/assets/{asset_id}", response_model=UserAssetOut)
def update_wallet_asset(
    asset_id: str,
    body: UserAssetUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    asset = db.query(UserAsset).filter(UserAsset.id == asset_id, UserAsset.user_id == user.id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    for field, val in body.model_dump(exclude_unset=True).items():
        setattr(asset, field, val)
    db.commit()
    db.refresh(asset)
    return _serialize_asset(asset, {})


@app.delete("/api/wallet/assets/{asset_id}")
def delete_wallet_asset(
    asset_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    asset = db.query(UserAsset).filter(UserAsset.id == asset_id, UserAsset.user_id == user.id).first()
    if not asset:
        raise HTTPException(status_code=404, detail="Asset not found")
    db.delete(asset)
    db.commit()
    return {"deleted": asset_id}


@app.get("/api/wallet/clubs")
def get_user_clubs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    club_ids = [uc.club_id for uc in db.query(UserClub).filter(UserClub.user_id == user.id).all()]
    return {"club_ids": club_ids}


@app.put("/api/wallet/clubs")
def update_user_clubs(body: ClubUpdateRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.query(UserClub).filter(UserClub.user_id == user.id).delete()
    for cid in set(body.club_ids):
        db.add(UserClub(user_id=user.id, club_id=cid))
    db.commit()
    return {"club_ids": list(set(body.club_ids))}


# =====================================================================
# SMART INGESTION (Student 4: SMS & OCR)
# =====================================================================

@app.post("/api/ingest/text", dependencies=[Depends(limit_optimize)])
def ingest_sms_text(body: IngestTextRequest):
    return parse_voucher_text(body.text)


@app.post("/api/ingest/image", dependencies=[Depends(limit_optimize)])
async def ingest_voucher_image(file: UploadFile = File(...)):
    content = await file.read()
    if len(content) > 6 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="קובץ גדול מדי (מקסימום 6MB)")
    return parse_voucher_image(content)


# =====================================================================
# OPTIMIZATION & ATOMIC TRANSACTION CONFIRMATION (Student 1 + 2 + 4)
# =====================================================================

@app.post("/api/optimize", dependencies=[Depends(limit_optimize)])
def api_optimize(
    body: OptimizeAPIRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return orchestrate_optimize(db, user, body)


@app.post("/api/optimize/plan", dependencies=[Depends(limit_optimize)])
def api_optimize_plan(
    body: LookaheadAPIRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return orchestrate_lookahead(db, user, body)


@app.post("/api/transactions/confirm")
def api_confirm_transaction(
    body: ConfirmTransactionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return confirm_transaction_atomic(db, user, body)


# =====================================================================
# SAVINGS DASHBOARD & EXPIRING ALERTS
# =====================================================================

@app.get("/api/dashboard")
def api_dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    cat = get_catalog()
    today = dt.date.today()
    ym = today.strftime("%Y-%m")

    txs = (
        db.query(Transaction)
        .filter(Transaction.user_id == user.id)
        .order_by(Transaction.created_at.desc())
        .limit(30)
        .all()
    )
    total_direct = round(sum(t.direct_savings for t in txs), 2)
    total_cb = round(sum(t.cashback_earned for t in txs), 2)
    total_spent = round(sum(t.original_amount for t in txs), 2)

    assets = db.query(UserAsset).filter(UserAsset.user_id == user.id, UserAsset.is_active == True).all()  # noqa: E712
    usage_rows = db.query(MonthlyCardUsage).filter(MonthlyCardUsage.user_id == user.id, MonthlyCardUsage.year_month == ym).all()
    usage_map = {r.asset_id: r.amount_spent for r in usage_rows}

    expiring_soon = []
    cap_progress = []
    total_gift_balance = 0.0

    for a in assets:
        if a.asset_type == "gift_card":
            total_gift_balance += a.balance
        if a.expiry_date is not None:
            days_left = (a.expiry_date - today).days
            if days_left <= 30:
                expiring_soon.append({
                    "id": a.id,
                    "name": a.custom_name,
                    "balance": a.balance,
                    "days_to_expiry": days_left,
                    "severity": "critical" if days_left <= 14 else "warning",
                })
        if a.asset_type == "credit_card" and a.card_template_id in cat.templates:
            cap = cat.templates[a.card_template_id].get("monthly_cap")
            if cap:
                spent = usage_map.get(a.id, 0.0)
                cap_progress.append({
                    "id": a.id,
                    "name": a.custom_name,
                    "spent": round(spent, 2),
                    "cap": cap,
                    "percent": round(min(100.0, (spent / cap) * 100.0), 1),
                })

    return {
        "user": {"email": user.email, "full_name": user.full_name},
        "kpis": {
            "total_savings_and_cashback": round(total_direct + total_cb, 2),
            "total_direct_savings": total_direct,
            "total_cashback": total_cb,
            "total_purchase_volume": total_spent,
            "total_gift_card_balance": round(total_gift_balance, 2),
            "transactions_count": len(txs),
        },
        "expiring_soon": sorted(expiring_soon, key=lambda x: x["days_to_expiry"]),
        "credit_cap_progress": cap_progress,
        "recent_transactions": [
            {
                "id": t.id,
                "merchant_id": t.merchant_id,
                "merchant_name_he": cat.merchants.get(t.merchant_id, {}).get("name_he", t.merchant_id),
                "channel": t.channel,
                "original_amount": t.original_amount,
                "net_cash_paid": t.net_cash_paid,
                "direct_savings": t.direct_savings,
                "cashback_earned": t.cashback_earned,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in txs[:12]
        ],
    }
