"""Tests for the transaction parser."""
from parser import parse


def test_chase_format():
    body = """Chase Alert

Your transaction of $45.67 at STARBUCKS #1234 CARD ending in 5678 has been processed.

Thank you for using Chase."""
    txn = parse(body, sender="chase@chase.com")
    assert txn is not None
    assert txn.amount == 45.67
    assert "STARBUCKS" in txn.merchant
    assert txn.card_last4 == "5678"
    assert txn.parse_confidence >= 0.85


def test_generic_format():
    body = "A charge of $12.99 at AMAZON.COM was made on your account."
    txn = parse(body, sender="alerts@bank.com")
    assert txn is not None
    assert txn.amount == 12.99
    assert "AMAZON" in txn.merchant


def test_capitalone_format():
    body = """Capital One

Transaction alert: $156.78 at BEST BUY on 06/20/2024. Card *9012"""
    txn = parse(body, sender="capitalone@capitalone.com")
    assert txn is not None
    assert txn.amount == 156.78
    assert txn.txn_date == "2024-06-20"
    assert txn.card_last4 == "9012"


def test_no_match():
    body = "Your statement is ready. View it online."
    txn = parse(body, sender="bank@bank.com")
    assert txn is None


def test_amount_with_comma():
    body = "Transaction of $1,234.56 at WALMART SUPERCENTER confirmed."
    txn = parse(body, sender="alerts@wellsfargo.com")
    assert txn is not None
    assert txn.amount == 1234.56


if __name__ == "__main__":
    test_chase_format()
    test_generic_format()
    test_capitalone_format()
    test_no_match()
    test_amount_with_comma()
    print("All parser tests passed.")
