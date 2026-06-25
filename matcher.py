"""Matcher — fuzzy-match email transactions against known bill names."""
import re
from dataclasses import dataclass

# Common bank email abbreviations → expansions
ABBREVIATIONS = {
    "miss": "mississippi",
    "usaa": "usaa",
    "ins": "insurance",
    "prem": "premium",
    "dept": "department",
    "svc": "service",
    "svcs": "services",
    "mgmt": "management",
    "grp": "group",
    "hosp": "hospital",
    "univ": "university",
    "fed": "federal",
    "mtg": "mortgage",
    "ltd": "limited",
    "intl": "international",
    "natl": "national",
    "acct": "account",
    "pmt": "payment",
    "tx": "texas",
    "ca": "california",
    "ny": "new york",
    "fl": "florida",
}


@dataclass
class BillMatch:
    transaction_merchant: str
    bill_name: str
    bill_id: int
    confidence: float  # 0-1


def normalize(name: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace."""
    name = name.lower()
    name = re.sub(r"[^\w\s]", " ", name)  # remove punctuation
    name = re.sub(r"\s+", " ", name).strip()
    return name


def tokenize(name: str) -> set[str]:
    """Split into meaningful tokens, dropping common noise words."""
    stop_words = {"the", "of", "in", "on", "and", "co", "llc", "inc", "corp", "com"}
    tokens = normalize(name).split()
    expanded = set()
    for t in tokens:
        if t not in stop_words and len(t) >= 2:
            expanded.add(t)
            if t in ABBREVIATIONS:
                expanded.add(ABBREVIATIONS[t])
    return expanded


def fuzzy_score(merchant: str, bill_name: str) -> float:
    """Score how similar two names are. 0 = no match, 1 = perfect."""
    m_norm = normalize(merchant)
    b_norm = normalize(bill_name)

    # Exact match after normalization
    if m_norm == b_norm:
        return 1.0

    # Substring match (one contains the other)
    if m_norm in b_norm or b_norm in m_norm:
        shorter = min(len(m_norm), len(b_norm))
        longer = max(len(m_norm), len(b_norm))
        return shorter / longer * 0.9  # high but not perfect

    # Token overlap (Jaccard similarity)
    m_tokens = tokenize(merchant)
    b_tokens = tokenize(bill_name)
    if not m_tokens or not b_tokens:
        return 0.0

    intersection = m_tokens & b_tokens
    union = m_tokens | b_tokens
    jaccard = len(intersection) / len(union)

    # Boost if significant tokens match (e.g., 2+ keyword matches)
    if len(intersection) >= 2:
        return min(1.0, jaccard + 0.2)

    return jaccard


def match_transaction(merchant: str, bills: list[dict], threshold: float = 0.4) -> BillMatch | None:
    """Find the best matching bill for a transaction. Returns None if below threshold."""
    best = None
    best_score = 0.0

    for bill in bills:
        score = fuzzy_score(merchant, bill["name"])
        if score > best_score:
            best_score = score
            best = BillMatch(
                transaction_merchant=merchant,
                bill_name=bill["name"],
                bill_id=bill["id"],
                confidence=score,
            )

    if best and best.confidence >= threshold:
        return best
    return None


def match_transactions(merchant: str, bills: list[dict], threshold: float = 0.4) -> list[BillMatch]:
    """Return all matches above threshold (a transaction could theoretically match multiple bills)."""
    matches = []
    for bill in bills:
        score = fuzzy_score(merchant, bill["name"])
        if score >= threshold:
            matches.append(BillMatch(
                transaction_merchant=merchant,
                bill_name=bill["name"],
                bill_id=bill["id"],
                confidence=score,
            ))
    matches.sort(key=lambda m: m.confidence, reverse=True)
    return matches
