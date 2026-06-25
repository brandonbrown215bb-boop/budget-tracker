"""Test the matcher against realistic bank email merchant names."""
from matcher import match_transaction, match_transactions, fuzzy_score

# Your actual bills
bills = [
    {"id": 1, "name": "Mortgage"},
    {"id": 2, "name": "Trustage"},
    {"id": 3, "name": "Apple"},
    {"id": 4, "name": "Tidal"},
    {"id": 5, "name": "USAA Insurance"},
    {"id": 6, "name": "Sofi"},
    {"id": 7, "name": "Mississippi Power"},
    {"id": 8, "name": "SimpliSafe"},
    {"id": 9, "name": "Hannah's Car"},
    {"id": 10, "name": "Tanner's Car"},
    {"id": 11, "name": "CRS"},
    {"id": 12, "name": "Credit Card"},
    {"id": 13, "name": "Water"},
    {"id": 14, "name": "CSA"},
    {"id": 15, "name": "Wifi"},
]

# Realistic bank email merchant names
test_merchants = [
    "STARBUCKS STORE #1234",
    "MISS POWER 8730",
    "USAA INS PREM",
    "SOFI",
    "TIDAL",
    "APPLE.COM/BILL",
    "HANNAH'S CAR PAYMENT",
    "TANNER'S CAR",
    "SIMPLISAFE INC",
    "TRUSTAGE",
    "WATER DEPT CITY",
    "CRS SERVICES",
    "WF HOME MTG",  # Wells Fargo Mortgage
    "AMAZON.COM",
    "NETFLIX.COM",
    "WIFI SERVICES INC",
    "CHURCH DONATION",
]

print(f"{'Merchant':<30} {'Match':<25} {'Conf':>5}")
print("-" * 65)
for m in test_merchants:
    match = match_transaction(m, bills, threshold=0.35)
    if match:
        print(f"{m:<30} {match.bill_name:<25} {match.confidence:>2.0%}")
    else:
        print(f"{m:<30} {'—':<25}")

print("\n--- Score matrix for tricky ones ---")
tricky = [
    ("MISS POWER 8730", "Mississippi Power"),
    ("USAA INS PREM", "USAA Insurance"),
    ("WF HOME MTG", "Mortgage"),
    ("TANNER'S CAR", "Tanner's Car"),
    ("AMAZON.COM", "Apple"),
    ("NETFLIX.COM", "Wifi"),
]
for merchant, bill in tricky:
    score = fuzzy_score(merchant, bill)
    print(f"  {merchant:<25} vs {bill:<20} = {score:.2f}")
