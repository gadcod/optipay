"""Hebrew/English Entity Resolution against the Global Catalog (Student 4)."""
from __future__ import annotations

import difflib
import re
from typing import Dict, Optional, Tuple

from data.catalog_loader import CatalogGraph, get_catalog


def _normalize(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[\"'״׳\-_.,!?()]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


class EntityResolver:
    """Resolves noisy Hebrew/English strings to canonical card_template_id or merchant_id."""

    def __init__(self, catalog: Optional[CatalogGraph] = None):
        self.catalog = catalog or get_catalog()
        self.template_aliases: Dict[str, str] = {}
        self.merchant_aliases: Dict[str, str] = {}
        self._build_indices()

    def _build_indices(self) -> None:
        for tid, tpl in self.catalog.templates.items():
            names = [tpl["name_he"], tpl["name_en"], tid, *tpl.get("aliases", [])]
            for n in names:
                norm = _normalize(n)
                if norm:
                    self.template_aliases[norm] = tid

        for mid, m in self.catalog.merchants.items():
            names = [m["name_he"], m["name_en"], mid, *m.get("aliases", [])]
            for n in names:
                norm = _normalize(n)
                if norm:
                    self.merchant_aliases[norm] = mid

    def resolve_template(self, text: str) -> Tuple[Optional[str], float]:
        """Match free text or issuer name to (card_template_id, confidence in [0, 1])."""
        norm = _normalize(text)
        if not norm:
            return None, 0.0

        # 1. Exact alias match
        if norm in self.template_aliases:
            return self.template_aliases[norm], 0.99

        # 2. Longest substring match (for full SMS bodies)
        best_sub: Optional[Tuple[str, int]] = None
        for alias, tid in self.template_aliases.items():
            if len(alias) >= 3 and alias in norm:
                if best_sub is None or len(alias) > best_sub[1]:
                    best_sub = (tid, len(alias))
        if best_sub:
            return best_sub[0], 0.93

        # 3. Fuzzy token match via difflib
        matches = difflib.get_close_matches(norm, list(self.template_aliases.keys()), n=1, cutoff=0.68)
        if matches:
            ratio = difflib.SequenceMatcher(None, norm, matches[0]).ratio()
            return self.template_aliases[matches[0]], round(ratio * 0.9, 2)

        return None, 0.0

    def resolve_merchant(self, text: str) -> Tuple[Optional[str], float]:
        """Match free text or store name to (merchant_id, confidence in [0, 1])."""
        norm = _normalize(text)
        if not norm:
            return None, 0.0

        if norm in self.merchant_aliases:
            return self.merchant_aliases[norm], 0.99

        best_sub: Optional[Tuple[str, int]] = None
        for alias, mid in self.merchant_aliases.items():
            if len(alias) >= 3 and alias in norm:
                if best_sub is None or len(alias) > best_sub[1]:
                    best_sub = (mid, len(alias))
        if best_sub:
            return best_sub[0], 0.91

        matches = difflib.get_close_matches(norm, list(self.merchant_aliases.keys()), n=1, cutoff=0.72)
        if matches:
            ratio = difflib.SequenceMatcher(None, norm, matches[0]).ratio()
            return self.merchant_aliases[matches[0]], round(ratio * 0.88, 2)

        return None, 0.0
