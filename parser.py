"""Transaction parser — extract amount/merchant/date from bank email text."""
import re
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Transaction:
    amount: float
    txn_date: str  # ISO format YYYY-MM-DD
    merchant: str = ""
    card_last4: str = ""
    raw_snippet: str = ""
    parse_confidence: float = 0.0  # 0-1, how sure we are


# Bank email templates — add one dict per sender/format
# Each template has: regex groups for amount, merchant, date, card
TEMPLATES = [
    {
        # "Chase: Your transaction of $45.67 at STARBUCKS CARD ending in 1234"
        "sender_regex": r"chase",
        "pattern": re.compile(
            r"transaction\s+of\s+\$(\d+[\.,]\d{2})\s+at\s+(.+?)\s+(?:card\s+)?ending\s+in\s+(\d{4})",
            re.IGNORECASE,
        ),
        "date_from": "email_date",  # fallback to email date if no date in body
        "confidence": 0.9,
    },
    {
        # "Transaction alert: $123.45 at MERCHANT NAME on 06/25/2024. Card *5678"
        "sender_regex": r"(?:bank|wellsfargo|capitalone|usbank)",
        "pattern": re.compile(
            r"\$(\d+[\.,]\d{2})\s+at\s+(.+?)\s+on\s+(\d{2}/\d{2}/\d{4})\.\s*(?:Card\s+)?[*•](\d{4})",
            re.IGNORECASE,
        ),
        "date_format": "%m/%d/%Y",
        "confidence": 0.85,
    },
    {
        # Generic: "A charge of $XX.XX at MERCHANT was made on your account."
        "sender_regex": r".*",
        "pattern": re.compile(
            r"(?:charge|transaction|payment)\s+of\s+\$(\d[\d,]*[\.,]\d{2})\s+at\s+(.+?)(?:\s+on\s+|\.|\n|$)",
            re.IGNORECASE,
        ),
        "date_from": "email_date",
        "confidence": 0.5,
    },
]


def clean_merchant(name: str) -> str:
    """Normalize merchant name."""
    name = name.strip().rstrip(".")
    name = re.sub(r"\s+", " ", name)
    # Remove common suffixes
    name = re.sub(r"\s+#\d+$", "", name)  # store numbers
    name = re.sub(r"\s+LLC$|\s+INC$|\s+LTD$", "", name, flags=re.IGNORECASE)
    return name.strip()


def parse_amount(raw: str) -> float:
    """Parse '$1,234.56' → 1234.56."""
    cleaned = raw.replace(",", "").replace("$", "")
    return float(cleaned)


def parse(body: str, sender: str = "", email_date: str | None = None) -> Transaction | None:
    """Try to extract a transaction from email body."""
    for tmpl in TEMPLATES:
        if not re.search(tmpl["sender_regex"], sender, re.IGNORECASE):
            continue

        match = tmpl["pattern"].search(body)
        if not match:
            continue

        groups = match.groups()
        amount_raw = groups[0]
        merchant_raw = groups[1]

        amount = parse_amount(amount_raw)
        merchant = clean_merchant(merchant_raw)

        # Date
        txn_date = email_date or datetime.now().strftime("%Y-%m-%d")
        if "date_format" in tmpl:
            try:
                txn_date = datetime.strptime(groups[2], tmpl["date_format"]).strftime("%Y-%m-%d")
            except (ValueError, IndexError):
                pass

        # Card — last group if it's 4 digits
        card_last4 = ""
        last = groups[-1] if groups else ""
        if last.isdigit() and len(last) == 4:
            card_last4 = last

        snippet = body[:200].replace("\n", " ")

        return Transaction(
            amount=amount,
            txn_date=txn_date,
            merchant=merchant,
            card_last4=card_last4,
            raw_snippet=snippet,
            parse_confidence=tmpl["confidence"],
        )

    return None
