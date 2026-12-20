"""Global Catalog loader and Bipartite Graph representation (Student 3)."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple, Any

DEFAULT_CATALOG_PATH = Path(__file__).resolve().parent / "catalog_seed.json"


class CatalogGraph:
    """In-memory bipartite graph G = (C, M, E) between CardTemplates and Merchants."""

    def __init__(self, data: Dict[str, Any]):
        self.version: str = data.get("version", "1.0.0")
        self.merchants: Dict[str, Dict[str, Any]] = {m["id"]: m for m in data["merchants"]}
        self.templates: Dict[str, Dict[str, Any]] = {t["id"]: t for t in data["card_templates"]}
        self.clubs: Dict[str, Dict[str, Any]] = {c["id"]: c for c in data.get("clubs", [])}
        self.club_offers: List[Dict[str, Any]] = data.get("club_offers", [])
        self.exclusion_rules: List[Dict[str, Any]] = data.get("exclusion_rules", [])

        # Bipartite adjacency structures
        self.edges: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self.template_to_merchants: Dict[str, Set[str]] = defaultdict(set)
        self.merchant_to_templates: Dict[str, Set[str]] = defaultdict(set)
        self.template_to_categories: Dict[str, Set[str]] = defaultdict(set)

        for edge in data["acceptance_edges"]:
            tid = edge["card_template_id"]
            mid = edge["merchant_id"]
            if tid in self.templates and mid in self.merchants:
                self.edges[(tid, mid)] = edge
                self.template_to_merchants[tid].add(mid)
                self.merchant_to_templates[mid].add(tid)
                self.template_to_categories[tid].add(self.merchants[mid]["category"])

        self.all_categories: Set[str] = {m["category"] for m in self.merchants.values()}

    @classmethod
    def from_file(cls, path: Optional[Path] = None) -> "CatalogGraph":
        p = Path(path) if path else DEFAULT_CATALOG_PATH
        with open(p, "r", encoding="utf-8") as f:
            return cls(json.load(f))

    def is_accepted(self, template_id: str, merchant_id: str, channel: str = "physical") -> Tuple[bool, str]:
        """Check if a card template is valid at a merchant for the given channel ('online'|'physical')."""
        edge = self.edges.get((template_id, merchant_id))
        if not edge:
            return False, "הכרטיס אינו מכובד ברשת זו"
        if channel == "online" and not edge.get("valid_online", False):
            return False, edge.get("note") or "הכרטיס תקף בסניפים פיזיים בלבד"
        if channel == "physical" and not edge.get("valid_physical", False):
            return False, edge.get("note") or "הכרטיס תקף לרכישה אונליין בלבד"
        return True, edge.get("note", "")

    def get_accepted_merchants(self, template_id: str) -> Set[str]:
        return set(self.template_to_merchants.get(template_id, set()))

    def get_template_categories(self, template_id: str) -> Set[str]:
        return set(self.template_to_categories.get(template_id, set()))

    def get_relevant_club_offers(
        self,
        user_clubs: List[str],
        merchant_id: str,
        channel: str = "physical",
    ) -> List[Dict[str, Any]]:
        """Return Just-in-Time arbitrage club offers valid at this merchant & channel."""
        club_set = set(user_clubs)
        valid_offers = []
        for offer in self.club_offers:
            if offer["club_id"] not in club_set:
                continue
            ok, note = self.is_accepted(offer["card_template_id"], merchant_id, channel)
            if ok:
                enriched = dict(offer)
                enriched["template_name_he"] = self.templates[offer["card_template_id"]]["name_he"]
                enriched["club_name_he"] = self.clubs.get(offer["club_id"], {}).get("name_he", offer["club_id"])
                enriched["edge_note"] = note
                valid_offers.append(enriched)
        return valid_offers

    def get_mutual_exclusions(self, candidates: List[Dict[str, Any]]) -> List[Tuple[str, str, str]]:
        """
        Given candidate assets (dicts with 'id', 'asset_type', 'card_template_id'),
        return list of incompatible pairs (id_a, id_b, reason).
        """
        pairs: List[Tuple[str, str, str]] = []
        seen: Set[Tuple[str, str]] = set()

        def matches(cand: Dict[str, Any], rule_token: str) -> bool:
            kind, val = rule_token.split(":", 1)
            if kind == "asset_type":
                return cand.get("asset_type") == val
            if kind == "template":
                return cand.get("card_template_id") == val
            return False

        n = len(candidates)
        for i in range(n):
            for j in range(i + 1, n):
                c1, c2 = candidates[i], candidates[j]
                for rule in self.exclusion_rules:
                    ta, tb = rule["type_a"], rule["type_b"]
                    if (matches(c1, ta) and matches(c2, tb)) or (matches(c1, tb) and matches(c2, ta)):
                        key = tuple(sorted((c1["id"], c2["id"])))
                        if key not in seen:
                            seen.add(key)
                            pairs.append((c1["id"], c2["id"], rule["reason"]))
                        break
        return pairs

    def get_cashback_rate(self, template_id: str, merchant_id: str) -> Tuple[float, Optional[float], float]:
        """Return (category_or_default_rate, monthly_cap, over_cap_rate) for a credit card template."""
        tpl = self.templates.get(template_id, {})
        cat = self.merchants.get(merchant_id, {}).get("category", "")
        cat_rates = tpl.get("category_rates", {})
        rate = float(cat_rates.get(cat, tpl.get("default_cashback_rate", 0.0)))
        cap = tpl.get("monthly_cap")
        over_cap = float(tpl.get("over_cap_rate", 0.0))
        return rate, (float(cap) if cap is not None else None), over_cap


_CACHED_GRAPH: Optional[CatalogGraph] = None


def get_catalog() -> CatalogGraph:
    global _CACHED_GRAPH
    if _CACHED_GRAPH is None:
        _CACHED_GRAPH = CatalogGraph.from_file()
    return _CACHED_GRAPH
