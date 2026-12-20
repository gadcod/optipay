"""Proof-of-Concept Scraper & Idempotent ETL Pipeline for Global Catalog (Student 3).

Demonstrates how OptiPay keeps the internal AcceptanceEdges catalog up-to-date
from voucher issuers' brand directories without asking users to enter merchant lists.
"""
from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Set, Tuple
from urllib.request import Request, urlopen

from data.catalog_loader import DEFAULT_CATALOG_PATH


class BrandDirectoryHTMLParser(HTMLParser):
    """Lightweight stdlib HTML parser extracting brand names from issuer directory pages."""

    def __init__(self, target_classes: Tuple[str, ...] = ("brand-name", "merchant-title", "store-item")):
        super().__init__()
        self.target_classes = target_classes
        self._capture = False
        self.brands: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, str | None]]) -> None:
        attr_dict = dict(attrs)
        cls = (attr_dict.get("class") or "").lower()
        if any(tc in cls for tc in self.target_classes) or attr_dict.get("data-merchant"):
            self._capture = True

    def handle_endtag(self, tag: str) -> None:
        self._capture = False

    def handle_data(self, data: str) -> None:
        if self._capture:
            cleaned = re.sub(r"\s+", " ", data).strip()
            if cleaned and len(cleaned) >= 2:
                self.brands.append(cleaned)


def normalize_name(name: str) -> str:
    return re.sub(r"[^\w\u0590-\u05ff]+", "", name.lower())


def match_brands_to_catalog(raw_brands: List[str], catalog: Dict) -> List[str]:
    """Resolve scraped brand strings against known merchants in Global Catalog."""
    lookup: Dict[str, str] = {}
    for m in catalog["merchants"]:
        for alias in [m["name_he"], m["name_en"], *m.get("aliases", [])]:
            lookup[normalize_name(alias)] = m["id"]

    matched_ids: Set[str] = set()
    for b in raw_brands:
        norm = normalize_name(b)
        if norm in lookup:
            matched_ids.add(lookup[norm])
    return sorted(matched_ids)


def upsert_edges_idempotent(
    catalog_path: Path,
    template_id: str,
    merchant_ids: List[str],
    valid_online: bool = True,
    valid_physical: bool = True,
    note: str = "עודכן אוטומטית ע״י ETL",
) -> Dict[str, int]:
    """Idempotently merge newly discovered edges into catalog_seed.json (no duplicates)."""
    with open(catalog_path, "r", encoding="utf-8") as f:
        catalog = json.load(f)

    existing_keys = {(e["card_template_id"], e["merchant_id"]) for e in catalog["acceptance_edges"]}
    added = 0
    for mid in merchant_ids:
        key = (template_id, mid)
        if key not in existing_keys:
            catalog["acceptance_edges"].append({
                "card_template_id": template_id,
                "merchant_id": mid,
                "valid_online": valid_online,
                "valid_physical": valid_physical,
                "note": note,
            })
            existing_keys.add(key)
            added += 1

    if added > 0:
        with open(catalog_path, "w", encoding="utf-8") as f:
            json.dump(catalog, f, ensure_ascii=False, indent=2)

    return {"matched": len(merchant_ids), "added": added, "total_edges": len(catalog["acceptance_edges"])}


def run_demo_etl(html_content: str, template_id: str = "buyme_all", dry_run: bool = True) -> Dict:
    """Parse an issuer HTML snippet and resolve brands against the catalog."""
    parser = BrandDirectoryHTMLParser()
    parser.feed(html_content)
    with open(DEFAULT_CATALOG_PATH, "r", encoding="utf-8") as f:
        catalog = json.load(f)
    matched = match_brands_to_catalog(parser.brands, catalog)
    if dry_run:
        return {"extracted_raw": parser.brands, "matched_merchant_ids": matched}
    stats = upsert_edges_idempotent(DEFAULT_CATALOG_PATH, template_id, matched)
    return {"extracted_raw": parser.brands, "matched_merchant_ids": matched, "db_stats": stats}


def fetch_url_html(url: str, timeout: int = 10) -> str:
    req = Request(url, headers={"User-Agent": "OptiPay-Catalog-ETL/1.0"})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


if __name__ == "__main__":
    sample_html = """
    <div class="brands-grid">
      <span class="brand-name">FOX</span>
      <span class="brand-name">קסטרו</span>
      <span class="brand-name">Terminal X</span>
      <span class="brand-name">קפה לנדוור</span>
      <span class="brand-name">סופר-פארם</span>
    </div>
    """
    res = run_demo_etl(sample_html, template_id="buyme_all", dry_run=True)
    print("ETL Dry-Run Result:", json.dumps(res, ensure_ascii=False, indent=2))
