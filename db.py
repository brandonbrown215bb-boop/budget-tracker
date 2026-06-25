"""Database layer — SQLite schema and queries for the budget tracker."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS bills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    day INTEGER NOT NULL,           -- day of month (1-31)
    amount REAL NOT NULL,           -- expected amount
    notes TEXT DEFAULT '',
    category_id INTEGER,            -- spending category when unmatched
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    color TEXT DEFAULT '#8b5cf6',   -- hex color for UI
    keywords TEXT DEFAULT '',       -- comma-separated keywords for auto-assignment
    is_active INTEGER DEFAULT 1,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email_uid TEXT UNIQUE NOT NULL,
    account_email TEXT,
    txn_date TEXT NOT NULL,
    amount REAL NOT NULL,
    merchant TEXT,
    card_last4 TEXT,
    raw_snippet TEXT,
    source TEXT DEFAULT 'email',
    -- Matching fields
    matched_bill_id INTEGER,
    matched_confidence REAL DEFAULT 0.0,
    category_id INTEGER,
    -- User override
    status TEXT DEFAULT 'pending',  -- pending, applied, rejected, paid
    applied_to_bill INTEGER,        -- bill.id if marked as paid
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS email_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    imap_server TEXT NOT NULL,
    imap_port INTEGER DEFAULT 993,
    user TEXT,
    token_env_var TEXT,
    label TEXT,
    sender_filter TEXT,
    is_active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS bill_overrides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bill_id INTEGER NOT NULL,
    month TEXT NOT NULL,            -- YYYY-MM
    included INTEGER DEFAULT 1,     -- 0=paid/skipped, 1=included
    source TEXT DEFAULT 'manual',   -- manual, email_auto
    UNIQUE(bill_id, month)
);

CREATE TABLE IF NOT EXISTS pay_period (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    start_day INTEGER DEFAULT 19,
    next_check_day INTEGER DEFAULT 3
);

CREATE TABLE IF NOT EXISTS check_amounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label TEXT UNIQUE NOT NULL,     -- 'tanner', 'hannah'
    amount REAL NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_txn_status ON transactions(status);
CREATE INDEX IF NOT EXISTS idx_txn_date ON transactions(txn_date);
CREATE INDEX IF NOT EXISTS idx_txn_matched ON transactions(matched_bill_id);
CREATE INDEX IF NOT EXISTS idx_bill_overrides_month ON bill_overrides(month);
"""




class DB:
    def __init__(self, path: str = "budget.db"):
        self.path = path
        self._connection = sqlite3.connect(path)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._init()

    def _init(self):
        self._connection.executescript(SCHEMA)
        self._connection.commit()

    @contextmanager
    def _conn(self):
        yield self._connection

    def close(self):
        if self._connection:
            self._connection.close()
            self._connection = None

    # ---- Bills ----
    def upsert_bill(self, *, bill_id=None, name, day=None, amount=None, notes=None, category_id=None):
        with self._conn() as conn:
            if bill_id:
                existing = conn.execute("SELECT id FROM bills WHERE id = ?", (bill_id,)).fetchone()
                if existing:
                    conn.execute(
                        """UPDATE bills SET name=?, day=?, amount=?, notes=?, category_id=?
                           WHERE id=?""",
                        (name, day, amount, notes, category_id, bill_id),
                    )
                    return bill_id
            row = conn.execute(
                "INSERT INTO bills (name, day, amount, notes, category_id) VALUES (?, ?, ?, ?, ?)",
                (name, day, amount, notes, category_id or None),
            )
            return row.lastrowid

    def get_bills(self) -> list[dict]:
        with self._conn() as conn:
            cur = conn.execute("SELECT * FROM bills ORDER BY day, name")
            return [dict(r) for r in cur.fetchall()]

    def get_bill(self, bill_id: int) -> dict | None:
        with self._conn() as conn:
            cur = conn.execute("SELECT * FROM bills WHERE id = ?", (bill_id,))
            row = cur.fetchone()
            return dict(row) if row else None

    def delete_bill(self, bill_id: int):
        with self._conn() as conn:
            conn.execute("DELETE FROM bills WHERE id = ?", (bill_id,))

    # ---- Categories ----
    def upsert_category(self, *, cat_id=None, name, color=None, keywords=None, is_active=None):
        with self._conn() as conn:
            if cat_id:
                existing = conn.execute("SELECT id FROM categories WHERE id = ?", (cat_id,)).fetchone()
                if existing:
                    parts = ["name = ?"]
                    params = [name]
                    if color is not None:
                        parts.append("color = ?")
                        params.append(color)
                    if keywords is not None:
                        parts.append("keywords = ?")
                        params.append(keywords)
                    if is_active is not None:
                        parts.append("is_active = ?")
                        params.append(is_active)
                    params.append(cat_id)
                    conn.execute(
                        f"UPDATE categories SET {', '.join(parts)} WHERE id = ?",
                        params,
                    )
                    return cat_id
            row = conn.execute(
                "INSERT INTO categories (name, color, keywords) VALUES (?, ?, ?)",
                (name, color or '#8b5cf6', keywords or ''),
            )
            return row.lastrowid

    def get_categories(self, active_only=True) -> list[dict]:
        with self._conn() as conn:
            sql = "SELECT * FROM categories"
            if active_only:
                sql += " WHERE is_active = 1"
            sql += " ORDER BY name"
            cur = conn.execute(sql)
            return [dict(r) for r in cur.fetchall()]

    # ---- Transactions ----
    def insert_transaction(self, *, email_uid, account_email, txn_date, amount,
                           merchant=None, card_last4=None, raw_snippet=None,
                           matched_bill_id=None, matched_confidence=0.0,
                           category_id=None) -> tuple[int, bool]:
        """Insert or update. Returns (id, is_new)."""
        with self._conn() as conn:
            existing = conn.execute(
                "SELECT id FROM transactions WHERE email_uid = ?", (email_uid,)
            ).fetchone()
            if existing:
                return existing["id"], False
            cur = conn.execute(
                """INSERT INTO transactions
                   (email_uid, account_email, txn_date, amount, merchant, card_last4,
                    raw_snippet, matched_bill_id, matched_confidence, category_id)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (email_uid, account_email, txn_date, amount, merchant, card_last4,
                 raw_snippet, matched_bill_id, matched_confidence, category_id),
            )
            new_id = cur.lastrowid
            assert new_id is not None
            return new_id, True

    def update_transaction(self, txn_id: int, **kwargs):
        allowed = {"status", "applied_to_bill", "matched_bill_id",
                   "matched_confidence", "category_id"}
        fields = {k: v for k, v in kwargs.items() if k in allowed}
        if not fields:
            return
        fields["updated_at"] = "now"
        with self._conn() as conn:
            set_clause = ", ".join(f"{k} = ?" for k in fields)
            values = list(fields.values()) + [txn_id]
            conn.execute(f"UPDATE transactions SET {set_clause} WHERE id = ?", values)

    def get_transactions(self, status: str | None = None, limit: int = 100) -> list[dict]:
        with self._conn() as conn:
            sql = "SELECT * FROM transactions"
            params = []
            if status:
                sql += " WHERE status = ?"
                params.append(status)
            sql += " ORDER BY txn_date DESC, created_at DESC LIMIT ?"
            params.append(limit)
            cur = conn.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]

    # ---- Bill overrides ----
    def set_bill_override(self, bill_id: int, month: str, included: bool, source: str = "manual"):
        with self._conn() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO bill_overrides (bill_id, month, included, source)
                   VALUES (?, ?, ?, ?)""",
                (bill_id, month, 1 if included else 0, source),
            )

    def get_overrides_for_month(self, month: str) -> dict[int, bool]:
        with self._conn() as conn:
            cur = conn.execute(
                "SELECT bill_id, included FROM bill_overrides WHERE month = ?", (month,)
            )
            return {r["bill_id"]: bool(r["included"]) for r in cur.fetchall()}

    # ---- Pay period + checks ----
    def get_pay_period(self) -> dict:
        with self._conn() as conn:
            cur = conn.execute("SELECT * FROM pay_period ORDER BY id DESC LIMIT 1")
            row = cur.fetchone()
            if row:
                return dict(row)
            conn.execute("INSERT INTO pay_period DEFAULT VALUES")
            return self.get_pay_period()

    def update_pay_period(self, start_day: int, next_check_day: int):
        with self._conn() as conn:
            conn.execute(
                "UPDATE pay_period SET start_day = ?, next_check_day = ? WHERE id = (SELECT id FROM pay_period ORDER BY id DESC LIMIT 1)",
                (start_day, next_check_day),
            )

    def get_checks(self) -> list[dict]:
        with self._conn() as conn:
            cur = conn.execute("SELECT * FROM check_amounts ORDER BY label")
            rows = [dict(r) for r in cur.fetchall()]
            # Ensure default entries exist
            if not rows:
                conn.execute("INSERT INTO check_amounts (label, amount) VALUES ('tanner', 1639.81)")
                conn.execute("INSERT INTO check_amounts (label, amount) VALUES ('hannah', 965.84)")
                return self.get_checks()
            return rows

    def update_check(self, label: str, amount: float):
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO check_amounts (label, amount) VALUES (?, ?)",
                (label, amount),
            )

    # ---- Email accounts ----
    def get_email_accounts(self, active_only=True) -> list[dict]:
        with self._conn() as conn:
            sql = "SELECT * FROM email_accounts"
            if active_only:
                sql += " WHERE is_active = 1"
            cur = conn.execute(sql)
            return [dict(r) for r in cur.fetchall()]
