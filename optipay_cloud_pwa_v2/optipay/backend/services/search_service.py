"""Hebrew/English Fuzzy Autocomplete Search for Merchants & Card Templates (Student 2)."""
from __future__ import annotations

import difflib
from typing import Dict, List

from data.catalog_loader import CatalogGraph, get_catalog


def search_merchants(query: str, limit: int = 12, catalog: CatalogGraph | None = None) -> List[Dict]:
    cat = catalog or get_catalog()
    q = query.strip().lower()
    if not q:
        return list(cat.merchants.values())[:limit]

    scored = []
    for m in cat.merchants.values():
        candidates = [m["name_he"].lower(), m["name_en"].lower(), *(a.lower() for a in m.get("aliases", []))]
        best_score = 0.0
        for c in candidates:
            if c == q:
                best_score = max(best_score, 1.0)
            elif c.startswith(q):
                best_score = max(best_score, 0.95)
            elif q in c:
                best_score = max(best_score, 0.85)
            else:
                ratio = difflib.SequenceMatcher(None, q, c).ratio()
                if ratio >= 0.55:
                    best_score = max(best_score, ratio * 0.8)
        if best_score > 0:
            scored.append((best_score, m))

    scored.sort(key=lambda x: (-x[0], x[1]["name_he"]))
    return [item for _, item in scored[:limit]]


def search_templates(query: str = "", asset_type: str | None = None, limit: int = 25, catalog: CatalogGraph | None = None) -> List[Dict]:
    cat = catalog or get_catalog()
    q = query.strip().lower()
    results = []
    for tpl in cat.templates.values():
        if asset_type and tpl["asset_type"] != asset_type:
            continue
        if not q:
            results.append((1.0, tpl))
            continue
        names = [tpl["name_he"].lower(), tpl["name_en"].lower(), *(a.lower() for a in tpl.get("aliases", []))]
        score = 0.0
        for n in names:
            if q in n:
                score = max(score, 0.95 if n.startswith(q) else 0.85)
            else:
                r = difflib.SequenceMatcher(None, q, n).ratio()
                if r >= 0.55:
                    score = max(score, r * 0.8)
        if score > 0:
            results.append((score, tpl))

    results.sort(key=lambda x: (-x[0], x[1]["name_he"]))
    return [item for _, item in results[:limit]]
