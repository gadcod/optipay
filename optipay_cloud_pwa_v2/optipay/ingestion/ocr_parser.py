"""Image / Screenshot OCR Voucher Parser (Student 4).

Supports pytesseract (Hebrew + English) when installed locally, with a graceful
fallback message and hook for cloud Vision APIs.
"""
from __future__ import annotations

import io
from typing import Optional

from data.catalog_loader import CatalogGraph
from ingestion.sms_parser import IngestResponse, parse_voucher_text


def extract_text_from_image_bytes(image_bytes: bytes, lang: str = "heb+eng") -> tuple[str, str]:
    """Run OCR on raw image bytes. Returns (extracted_text, engine_name)."""
    try:
        from PIL import Image
        import pytesseract

        img = Image.open(io.BytesIO(image_bytes))
        text = pytesseract.image_to_string(img, lang=lang)
        return text.strip(), "tesseract_ocr"
    except ImportError:
        # Try reading raw UTF-8 text if a mock/test payload was uploaded during demo
        try:
            decoded = image_bytes.decode("utf-8", errors="ignore").strip()
            if len(decoded) >= 8 and any(ch.isdigit() for ch in decoded):
                return decoded, "ocr_text_fallback"
        except Exception:
            pass
        return "", "ocr_unavailable"
    except Exception:
        return "", "ocr_error"


def parse_voucher_image(
    image_bytes: bytes,
    catalog: Optional[CatalogGraph] = None,
    lang: str = "heb+eng",
) -> IngestResponse:
    """Extract text from voucher screenshot via OCR and parse into catalog-linked JSON."""
    text, engine = extract_text_from_image_bytes(image_bytes, lang=lang)
    if not text:
        return IngestResponse(
            asset_type="gift_card",
            suggested_name="נדרשת הזנה ידנית (OCR לא זמין)",
            confidence_scores={"entity": 0.0, "balance": 0.0, "expiry_date": 0.0, "code": 0.0},
            overall_confidence=0.0,
            needs_user_review=True,
            raw_text="",
            parser_source=engine,
        )

    res = parse_voucher_text(text, catalog=catalog)
    res.parser_source = engine
    # Slightly discount OCR confidence compared to direct digital SMS text
    res.confidence_scores = {k: round(v * 0.92, 2) for k, v in res.confidence_scores.items()}
    res.overall_confidence = round(res.overall_confidence * 0.92, 2)
    res.needs_user_review = True
    return res
