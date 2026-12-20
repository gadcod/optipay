"""Application Configuration — Development & Cloud Production Ready (Student 2)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import List

BASE_DIR = Path(__file__).resolve().parent.parent

ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development").strip().lower()
IS_PRODUCTION: bool = ENVIRONMENT in ("production", "prod")


def normalize_database_url(raw_url: str) -> str:
    """Normalize legacy postgres:// URLs (Render/Fly/Heroku) for SQLAlchemy 2.x."""
    if raw_url.startswith("postgres://"):
        return "postgresql://" + raw_url[len("postgres://"):]
    return raw_url


_DEFAULT_DB = f"sqlite:///{BASE_DIR / 'optipay.db'}"
DATABASE_URL: str = normalize_database_url(os.getenv("DATABASE_URL", _DEFAULT_DB))

JWT_SECRET: str = os.getenv("JWT_SECRET", "optipay-dev-secret-change-in-production")
JWT_EXPIRY_HOURS: int = int(os.getenv("JWT_EXPIRY_HOURS", "168"))

# In development: fallback to demo user when no Bearer header is sent (zero-friction workshop setup).
# In production: enforce strict JWT auth (visitors can still click "Guest Demo" -> isolated wallet).
_default_demo_fallback = "false" if IS_PRODUCTION else "true"
ALLOW_PUBLIC_DEMO_FALLBACK: bool = (
    os.getenv("ALLOW_PUBLIC_DEMO_FALLBACK", _default_demo_fallback).strip().lower()
    in ("1", "true", "yes")
)

# Comma-separated origins for CORS. Example: "https://optipay.onrender.com,https://optipay.co.il"
_raw_origins = os.getenv("ALLOWED_ORIGINS", "*" if not IS_PRODUCTION else "").strip()
ALLOWED_ORIGINS: List[str] = (
    [o.strip() for o in _raw_origins.split(",") if o.strip()]
    if _raw_origins
    else (["*"] if not IS_PRODUCTION else [])
)

# Sliding-window rate limits (requests per minute per client IP)
RATE_LIMIT_OPTIMIZE_PER_MIN: int = int(os.getenv("RATE_LIMIT_OPTIMIZE_PER_MIN", "30"))
RATE_LIMIT_AUTH_PER_MIN: int = int(os.getenv("RATE_LIMIT_AUTH_PER_MIN", "20"))

DEMO_USER_EMAIL: str = "demo@optipay.co.il"
DEMO_USER_PASSWORD: str = "optipay123"
