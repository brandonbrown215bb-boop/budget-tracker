#!/usr/bin/env python3
"""Budget Tracker — HTTP API server."""
import json
import os
import sys
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, str(Path(__file__).parent))
from db import DB
from mail_fetcher import fetch_new_emails
from parser import parse
from matcher import match_transaction
from categorizer import auto_categorize

PORT = int(os.environ.get("BUDGET_PORT", 8080))
DB_PATH = os.environ.get("BUDGET_DB", "budget.db")
STATIC_DIR = Path(__file__).parent / "static"
CONFIG_PATH = Path(__file__).parent / "config.json"

db = DB(DB_PATH)


def load_config() -> dict:
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text())
    return {}


def save_config(config: dict):
    CONFIG_PATH.write_text(json.dumps(config, indent=2))


def init_from_config():
    """Seed DB from config.json on first run."""
    config = load_config()
    existing_bills = db.get_bills()
    if not existing_bills:
        for b in config.get("bills", []):
            db.upsert_bill(name=b["name"], day=b["day"], amount=b["amount"],
                          notes=b.get("notes", ""), category_id=b.get("category_id"))
    existing_cats = db.get_categories(active_only=False)
    if not existing_cats:
        for c in config.get("categories", []):
            db.upsert_category(name=c["name"], color=c.get("color", "#8b5cf6"),
                               keywords=c.get("keywords", ""))
    pp = config.get("pay_period", {})
    if pp:
        db.update_pay_period(pp.get("start_day", 19), pp.get("next_check_day", 3))
    for chk in config.get("checks", []):
        db.update_check(chk["label"], chk["amount"])


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"

        routes = {
            "/": lambda: self._serve_static("index.html"),
            "/health": lambda: self._json({"ok": True}),
            "/api/bills": lambda: self._json(db.get_bills()),
            "/api/categories": lambda: self._json(db.get_categories()),
            "/api/transactions": lambda: self._get_transactions(parsed),
            "/api/pay-period": lambda: self._json(db.get_pay_period()),
            "/api/checks": lambda: self._json(db.get_checks()),
            "/api/poll": lambda: self._poll_emails(),
            "/api/summary": lambda: self._get_summary(),
        }

        handler = routes.get(path)
        if handler:
            handler()
        else:
            self.send_error(404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")

        if path == "/api/bills":
            self._upsert_bill()
        elif path == "/api/bills/delete":
            self._delete_bill()
        elif path == "/api/categories":
            self._upsert_category()
        elif path == "/api/pay-period":
            self._update_pay_period()
        elif path == "/api/checks":
            self._update_check()
        elif path == "/api/transactions/apply":
            self._apply_transaction()
        elif path == "/api/poll":
            self._poll_emails()
        else:
            self.send_error(404)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        if path.startswith("/api/bills/"):
            try:
                bill_id = int(path.split("/")[-1])
                db.delete_bill(bill_id)
                self._json({"ok": True})
            except ValueError:
                self.send_error(400)
        else:
            self.send_error(404)

    # ---- Helpers ----
    def _json(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_static(self, filename):
        filepath = STATIC_DIR / filename
        if not filepath.exists():
            self.send_error(404)
            return
        content = filepath.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        return json.loads(self.rfile.read(length))

    # ---- Endpoints ----
    def _get_transactions(self, parsed):
        params = parse_qs(parsed.query)
        status = params.get("status", [None])[0]
        limit = int(params.get("limit", ["100"])[0])
        self._json(db.get_transactions(status=status, limit=limit))

    def _upsert_bill(self):
        body = self._read_body()
        bill_id = body.get("id")
        new_id = db.upsert_bill(
            bill_id=bill_id,
            name=body["name"],
            day=body.get("day", 1),
            amount=body.get("amount", 0),
            notes=body.get("notes", ""),
            category_id=body.get("category_id"),
        )
        self._json({"id": new_id, "ok": True})

    def _delete_bill(self):
        body = self._read_body()
        db.delete_bill(body["id"])
        self._json({"ok": True})

    def _upsert_category(self):
        body = self._read_body()
        cat_id = body.get("id")
        new_id = db.upsert_category(
            cat_id=cat_id,
            name=body["name"],
            color=body.get("color"),
            keywords=body.get("keywords"),
        )
        self._json({"id": new_id, "ok": True})

    def _update_pay_period(self):
        body = self._read_body()
        db.update_pay_period(body["start_day"], body["next_check_day"])
        self._json({"ok": True})

    def _update_check(self):
        body = self._read_body()
        db.update_check(body["label"], body["amount"])
        self._json({"ok": True})

    def _apply_transaction(self):
        """Apply a transaction: mark bill as paid or add as expenditure."""
        body = self._read_body()
        txn_id = body["id"]
        action = body.get("action", "apply")  # apply, reject, unmark

        txn = None
        for t in db.get_transactions(limit=1000):
            if t["id"] == txn_id:
                txn = t
                break

        if not txn:
            self.send_error(404)
            return

        if action == "apply" and txn.get("matched_bill_id"):
            # Mark bill as paid for this month
            month = txn["txn_date"][:7]  # YYYY-MM
            db.set_bill_override(txn["matched_bill_id"], month, False, "email_auto")
            db.update_transaction(txn_id, status="paid", applied_to_bill=txn["matched_bill_id"])
        elif action == "reject":
            db.update_transaction(txn_id, status="rejected")
        elif action == "unmark":
            if txn.get("applied_to_bill"):
                month = txn["txn_date"][:7]
                db.set_bill_override(txn["applied_to_bill"], month, True, "manual")
            db.update_transaction(txn_id, status="pending", applied_to_bill=None)

        self._json({"ok": True})

    def _poll_emails(self):
        """Poll all active email accounts, parse, match, categorize, store."""
        accounts = db.get_email_accounts()
        new_count = 0
        for acc in accounts:
            try:
                emails = fetch_new_emails(acc)
                for em in emails:
                    txn = parse(em["body"], em["from"])
                    if not txn:
                        continue

                    # Match against bills
                    bills = db.get_bills()
                    match = match_transaction(txn.merchant or "", bills, threshold=0.45)

                    # Auto-categorize
                    categories = db.get_categories()
                    cat_id = auto_categorize(txn.merchant or "", categories)

                    matched_bill_id = match.bill_id if match else None
                    matched_confidence = match.confidence if match else 0.0

                    txn_id, is_new = db.insert_transaction(
                        email_uid=em["uid"],
                        account_email=acc["email"],
                        txn_date=txn.txn_date,
                        amount=txn.amount,
                        merchant=txn.merchant,
                        card_last4=txn.card_last4,
                        raw_snippet=txn.raw_snippet,
                        matched_bill_id=matched_bill_id,
                        matched_confidence=matched_confidence,
                        category_id=cat_id,
                    )

                    if is_new:
                        new_count += 1
                        # Auto-apply high-confidence matches
                        if matched_bill_id and matched_confidence >= 0.55:
                            month = txn.txn_date[:7]
                            db.set_bill_override(matched_bill_id, month, False, "email_auto")
                            db.update_transaction(txn_id, status="paid", applied_to_bill=matched_bill_id)
                        else:
                            db.update_transaction(txn_id, status="pending")

            except Exception as e:
                print(f"Error polling {acc['email']}: {e}")

        self._json({"new_transactions": new_count})

    def _get_summary(self):
        """Compute dashboard summary."""
        bills = db.get_bills()
        categories = db.get_categories()
        pay_period = db.get_pay_period()
        checks = db.get_checks()
        month = "2024-06"  # TODO: dynamic
        overrides = db.get_overrides_for_month(month)

        total_bills = sum(b["amount"] for b in bills)
        total_income = sum(c["amount"] for c in checks)

        # Period bills
        start = pay_period["start_day"]
        end = pay_period["next_check_day"]
        period_bills = []
        period_total = 0
        for b in bills:
            in_period = b["day"] >= start or b["day"] <= end if start > end else start <= b["day"] <= end
            included = overrides.get(b["id"], in_period)
            if included:
                period_bills.append(b)
                period_total += b["amount"]

        # Expenditures (unmatched transactions this period)
        txns = db.get_transactions(status="pending", limit=500)
        expenditure_total = sum(t["amount"] for t in txns)

        leftover = total_income - period_total - expenditure_total

        self._json({
            "total_monthly_bills": total_bills,
            "total_income": total_income,
            "period_bills_total": period_total,
            "period_bills_count": len(period_bills),
            "expenditure_total": expenditure_total,
            "leftover": leftover,
            "bills": bills,
            "categories": categories,
            "pay_period": pay_period,
            "checks": checks,
            "overrides": overrides,
        })

    def log_message(self, format, *args):
        pass


def main():
    init_from_config()
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    print(f"Budget Tracker running on http://localhost:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        server.shutdown()


if __name__ == "__main__":
    main()
