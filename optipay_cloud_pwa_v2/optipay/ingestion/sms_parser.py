"""Hybrid Regex + Optional LLM SMS Voucher & Coupon Parser (Student 4)."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field

from data.catalog_loader import CatalogGraph, get_catalog
from ingestion.entity_resolution import EntityResolver


class IngestResponse(BaseModel):
    asset_type: str = "gift_card"  # 'gift_card' | 'coupon'
    card_template_id: Optional[str] = None
    template_name_he: Optional[str] = None
    single_merchant_id: Optional[str] = None
    merchant_name_he: Optional[str] = None
    suggested_name: str = ""
    balance: Optional[float] = None
    expiry_date: Optional[str] = None  # ISO YYYY-MM-DD
    code: Optional[str] = None
    discount_type: Optional[str] = None
    discount_value: Optional[float] = None
    min_spend: Optional[float] = None
    confidence_scores: Dict[str, float] = Field(default_factory=dict)
    overall_confidence: float = 0.0
    needs_user_review: bool = False
    raw_text: str = ""
    parser_source: str = "regex_hybrid"


# Regex patterns tuned for Israeli SMS voucher formats
AMOUNT_PATTERNS = [
    re.compile(r"(?:בסכום|בשווי|יתרה|ע״ס|על סך|סכום)\s*(?:של\s*)?(\d{1,5}(?:[.,]\d{1,2})?)\s*(?:₪|ש[\"״׳']?ח|שקל|ILS)?", re.I),
    re.compile(r"(\d{1,5}(?:[.,]\d{1,2})?)\s*(?:₪|ש[\"״׳']?ח|שקלים|ILS)", re.I),
    re.compile(r"(?:₪|NIS|ILS)\s*(\d{1,5}(?:[.,]\d{1,2})?)", re.I),
]

PERCENT_PATTERN = re.compile(r"(\d{1,2})\s*%\s*(?:הנחה|off|discount)?", re.I)
MIN_SPEND_PATTERN = re.compile(r"(?:בקני[יה]ה?\s*מעל|מעל|מינימום\s*הזמנה|החל\s*מ[- ]?)\s*(\d{2,5})\s*(?:₪|ש[\"״׳']?ח)?", re.I)

DATE_PATTERNS = [
    # DD/MM/YYYY or DD.MM.YYYY or DD-MM-YYYY
    re.compile(r"(?:בתוקף\s*עד|תוקף|עד\s*(?:תאריך\s*)?|תאריך\s*תפוגה|valid\s*until|exp(?:iry)?)\s*[:\-]?\s*(\d{1,2})[./\-](\d{1,2})[./\-](\d{2,4})", re.I),
    re.compile(r"\b(\d{1,2})[./\-](\d{1,2})[./\-](20\d{2}|\d{2})\b"),
    # YYYY-MM-DD
    re.compile(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b"),
]

CODE_PATTERNS = [
    re.compile(r"(?:קוד\s*(?:שובר|קופון|מימוש|מתנה)?|מספר\s*שובר|voucher\s*code|code)\s*[:\-]?\s*([A-Z0-9\-]{4,22})", re.I),
    re.compile(r"\b([A-Z]{2,5}[0-9]{3,10}|[0-9]{4}[-\s]?[0-9]{4}[-\s]?[0-9]{4,8})\b"),
]

COUPON_KEYWORDS = ("קופון", "הנחה", "coupon", "promo", "בקנייה מעל", "בקניה מעל", "% הנחה", "קוד הטבה")


def _parse_date(text: str) -> tuple[Optional[str], float]:
    for idx, pat in enumerate(DATE_PATTERNS):
        m = pat.search(text)
        if not m:
            continue
        g = m.groups()
        try:
            if idx == 2:  # YYYY-MM-DD
                y, mo, d = int(g[0]), int(g[1]), int(g[2])
            else:
                d, mo, y = int(g[0]), int(g[1]), int(g[2])
                if y < 100:
                    y += 2000
            parsed = dt.date(y, mo, d)
            conf = 0.96 if idx == 0 else 0.85
            return parsed.isoformat(), conf
        except ValueError:
            continue
    return None, 0.0


def _parse_amount(text: str) -> tuple[Optional[float], float]:
    # Avoid matching min_spend numbers as voucher balance
    cleaned = MIN_SPEND_PATTERN.sub(" ", text)
    for idx, pat in enumerate(AMOUNT_PATTERNS):
        m = pat.search(cleaned)
        if m:
            val = float(m.group(1).replace(",", "."))
            if 5.0 <= val <= 20000.0:
                return round(val, 2), (0.95 if idx < 2 else 0.85)
    return None, 0.0


def _parse_code(text: str) -> tuple[Optional[str], float]:
    for idx, pat in enumerate(CODE_PATTERNS):
        m = pat.search(text)
        if m:
            code = re.sub(r"\s+", "", m.group(1)).strip("-")
            if len(code) >= 4 and not re.fullmatch(r"20\d{2}", code):
                return code, (0.94 if idx == 0 else 0.78)
    return None, 0.0


def _optional_llm_fallback(text: str) -> Optional[Dict[str, Any]]:
    """Optional hook to call an LLM API if OPENAI_API_KEY is configured and regex confidence is low."""
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return None
    try:
        from urllib.request import Request, urlopen
        payload = {
            "model": os.getenv("OPTIPAY_LLM_MODEL", "gpt-4o-mini"),
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "Extract Israeli voucher/coupon details into JSON with keys: "
                        "asset_type ('gift_card'|'coupon'), issuer_name, balance (number|null), "
                        "expiry_date (YYYY-MM-DD|null), code (string|null), discount_type ('percent'|'fixed'|null), "
                        "discount_value (number|null), min_spend (number|null)."
                    ),
                },
                {"role": "user", "content": text},
            ],
        }
        req = Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        with urlopen(req, timeout=8) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return json.loads(body["choices"][0]["message"]["content"])
    except Exception:
        return None


def parse_voucher_text(text: str, catalog: Optional[CatalogGraph] = None) -> IngestResponse:
    """Parse an Israeli voucher SMS or coupon text into a catalog-linked IngestResponse."""
    cat = catalog or get_catalog()
    resolver = EntityResolver(cat)

    lower_txt = text.lower()
    pct_match = PERCENT_PATTERN.search(text)
    min_spend_match = MIN_SPEND_PATTERN.search(text)
    has_coupon_kw = any(kw in lower_txt for kw in COUPON_KEYWORDS)

    # Resolve template & merchant entities
    tid, tid_conf = resolver.resolve_template(text)
    mid, mid_conf = resolver.resolve_merchant(text)

    # Determine whether this is a coupon or gift card
    is_coupon = bool(pct_match or min_spend_match or (has_coupon_kw and tid is None))
    asset_type = "coupon" if is_coupon else "gift_card"

    amount, amt_conf = _parse_amount(text)
    expiry, exp_conf = _parse_date(text)
    code, code_conf = _parse_code(text)

    discount_type: Optional[str] = None
    discount_value: Optional[float] = None
    min_spend: Optional[float] = float(min_spend_match.group(1)) if min_spend_match else None

    if is_coupon:
        if pct_match:
            discount_type = "percent"
            discount_value = float(pct_match.group(1))
            amt_conf = max(amt_conf, 0.94)
            balance = discount_value
        else:
            discount_type = "fixed"
            discount_value = amount
            balance = amount
    else:
        balance = amount

    parser_source = "regex_hybrid"
    # Optional LLM fallback if critical fields are missing and API key exists
    if (balance is None or (tid is None and mid is None)) and os.getenv("OPENAI_API_KEY"):
        llm_data = _optional_llm_fallback(text)
        if llm_data:
            parser_source = "llm_fallback"
            if balance is None and llm_data.get("balance") is not None:
                balance = float(llm_data["balance"])
                amt_conf = 0.82
            if expiry is None and llm_data.get("expiry_date"):
                expiry = llm_data["expiry_date"]
                exp_conf = 0.80
            if code is None and llm_data.get("code"):
                code = str(llm_data["code"])
                code_conf = 0.82
            if tid is None and llm_data.get("issuer_name"):
                tid, tid_conf = resolver.resolve_template(str(llm_data["issuer_name"]))
            if mid is None and llm_data.get("issuer_name"):
                mid, mid_conf = resolver.resolve_merchant(str(llm_data["issuer_name"]))

    tpl_name = cat.templates[tid]["name_he"] if tid and tid in cat.templates else None
    m_name = cat.merchants[mid]["name_he"] if mid and mid in cat.merchants else None

    if asset_type == "coupon":
        suffix = f"{int(discount_value)}%" if discount_type == "percent" and discount_value else (f"{int(discount_value)} ₪" if discount_value else "")
        suggested_name = f"קופון {m_name or tpl_name or 'כללי'} {suffix}".strip()
        tid = None  # Coupons attach to merchants rather than gift card templates
    else:
        suggested_name = tpl_name or (f"זיכוי {m_name}" if m_name else "שובר חדש")

    entity_conf = tid_conf if (asset_type == "gift_card" and tid) else mid_conf
    confs = {
        "entity": round(entity_conf, 2),
        "balance": round(amt_conf, 2),
        "expiry_date": round(exp_conf, 2),
        "code": round(code_conf, 2),
    }
    key_confs = [confs["entity"], confs["balance"]]
    overall = round(sum(key_confs) / len(key_confs), 2)
    needs_review = any(v < 0.75 for v in (confs["entity"], confs["balance"], confs["expiry_date"]))

    return IngestResponse(
        asset_type=asset_type,
        card_template_id=tid,
        template_name_he=tpl_name,
        single_merchant_id=mid if (asset_type == "coupon" or tid is None) else None,
        merchant_name_he=m_name,
        suggested_name=suggested_name,
        balance=balance,
        expiry_date=expiry,
        code=code,
        discount_type=discount_type,
        discount_value=discount_value,
        min_spend=min_spend,
        confidence_scores=confs,
        overall_confidence=overall,
        needs_user_review=needs_review,
        raw_text=text,
        parser_source=parser_source,
    )
