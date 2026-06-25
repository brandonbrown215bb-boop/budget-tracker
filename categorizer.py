"""Categorizer — auto-assign spending categories to unmatched transactions."""
from db import DB


def auto_categorize(merchant: str, categories: list[dict]) -> int | None:
    """Find the best category for a merchant based on keyword matching."""
    if not merchant:
        return None

    merchant_lower = merchant.lower()

    # Direct keyword match
    for cat in categories:
        keywords = (cat.get("keywords") or "").lower().split(",")
        keywords = [k.strip() for k in keywords if k.strip()]
        for kw in keywords:
            if kw in merchant_lower:
                return cat["id"]

    # Fuzzy category-name-in-merchant
    for cat in categories:
        cat_name = cat["name"].lower().replace(" & ", " ").replace("&", " ")
        if cat_name in merchant_lower:
            return cat["id"]

    return None
