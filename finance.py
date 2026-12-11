import calendar
import csv
import hashlib
import io
import math
import os
import sqlite3
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from flask import Blueprint, jsonify, make_response, request


CURRENCY_CODE = os.environ.get("CURRENCY_CODE", "PHP").strip().upper()
if len(CURRENCY_CODE) != 3 or not CURRENCY_CODE.isascii() or not CURRENCY_CODE.isalpha():
    raise RuntimeError("CURRENCY_CODE must be a three-letter ISO currency code.")
CENT = Decimal("0.01")
THRESHOLDS = (75, 90, 100)
PAYMENT_METHODS = (
    "Cash", "GCash", "Maya", "Bank Transfer", "Debit Card", "Credit Card", "Other"
)
FREQUENCIES = ("daily", "weekly", "monthly", "yearly")


class FinanceError(ValueError):
    pass


def amount_to_cents(value):
    if isinstance(value, bool):
        raise FinanceError("Enter a valid amount.")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise FinanceError("Enter a valid amount.")
    if not amount.is_finite() or amount <= 0:
        raise FinanceError("Amount must be greater than zero.")
    if amount != amount.quantize(CENT, rounding=ROUND_HALF_UP):
        raise FinanceError("Use no more than two decimal places.")
    return int(amount * 100)


def cents_to_decimal(cents):
    return format(Decimal(cents) / 100, ".2f")


def _month(value):
    if not isinstance(value, str):
        raise FinanceError("Choose a valid month.")
    try:
        parsed = datetime.strptime(value, "%Y-%m")
    except ValueError:
        raise FinanceError("Choose a valid month.")
    if parsed.strftime("%Y-%m") != value:
        raise FinanceError("Choose a valid month.")
    return value


def _iso_date(value, label="date"):
    if not isinstance(value, str):
        raise FinanceError(f"Choose a valid {label}.")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise FinanceError(f"Choose a valid {label}.")
    if parsed.isoformat() != value:
        raise FinanceError(f"Choose a valid {label}.")
    return value


def _text(payload, key, label, default=None, maximum=120, required=False):
    value = payload.get(key, default)
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise FinanceError(f"Enter a valid {label}.")
    value = value.strip()
    if required and not value:
        raise FinanceError(f"Enter a {label}.")
    if len(value) > maximum:
        raise FinanceError(f"{label.capitalize()} must be {maximum} characters or fewer.")
    return value


def _json_object():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise FinanceError("Invalid request data.")
    return payload


def _create_transaction_table(con):
    con.execute(
        """CREATE TABLE budget_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL CHECK(kind IN ('income', 'expense')),
            title TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'General',
            amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
            transaction_date TEXT NOT NULL,
            payment_method TEXT NOT NULL DEFAULT 'Other',
            wallet_id INTEGER REFERENCES wallets(id) ON DELETE SET NULL,
            notes TEXT NOT NULL DEFAULT '',
            recurring_id INTEGER REFERENCES recurring_transactions(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            related_tracker TEXT NOT NULL DEFAULT '',
            related_reference TEXT NOT NULL DEFAULT ''
        )"""
    )


def _migrate_transactions(con):
    table = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='budget_transactions'"
    ).fetchone()
    if not table:
        _create_transaction_table(con)
        return

    columns = {row["name"] for row in con.execute("PRAGMA table_info(budget_transactions)")}
    if "amount_cents" in columns:
        return

    legacy_rows = con.execute("SELECT * FROM budget_transactions ORDER BY id").fetchall()
    con.execute("ALTER TABLE budget_transactions RENAME TO budget_transactions_legacy")
    _create_transaction_table(con)
    for row in legacy_rows:
        cents = amount_to_cents(row["amount"])
        con.execute(
            """INSERT INTO budget_transactions
            (id,kind,title,category,amount_cents,transaction_date,payment_method,
             wallet_id,notes,created_at)
            VALUES(?,?,?,?,?,?, 'Other', NULL, '', CURRENT_TIMESTAMP)""",
            (
                row["id"], row["kind"], row["title"], row["category"] or "General",
                cents, row["transaction_date"]
            )
        )
    con.execute("DROP TABLE budget_transactions_legacy")


def init_finance_db(db_factory):
    with db_factory() as con:
        con.execute(
            """CREATE TABLE IF NOT EXISTS wallets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                opening_balance_cents INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        con.execute(
            """CREATE TABLE IF NOT EXISTS recurring_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL CHECK(kind IN ('income','expense')),
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'General',
                amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
                payment_method TEXT NOT NULL DEFAULT 'Other',
                wallet_id INTEGER REFERENCES wallets(id) ON DELETE SET NULL,
                frequency TEXT NOT NULL CHECK(frequency IN ('daily','weekly','monthly','yearly')),
                start_date TEXT NOT NULL,
                end_date TEXT,
                next_run_date TEXT NOT NULL,
                anchor_day INTEGER NOT NULL,
                anchor_month INTEGER NOT NULL,
                active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        _migrate_transactions(con)
        transaction_columns = {
            row["name"] for row in con.execute("PRAGMA table_info(budget_transactions)")
        }
        for column, definition in {
            "related_tracker": "TEXT NOT NULL DEFAULT ''",
            "related_reference": "TEXT NOT NULL DEFAULT ''",
        }.items():
            if column not in transaction_columns:
                con.execute(
                    f"ALTER TABLE budget_transactions ADD COLUMN {column} {definition}"
                )
        con.execute(
            """CREATE TABLE IF NOT EXISTS monthly_budgets (
                month TEXT PRIMARY KEY,
                amount_cents INTEGER NOT NULL CHECK(amount_cents >= 0),
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        con.execute(
            """CREATE TABLE IF NOT EXISTS category_budgets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                month TEXT NOT NULL,
                category TEXT NOT NULL COLLATE NOCASE,
                amount_cents INTEGER NOT NULL CHECK(amount_cents >= 0),
                UNIQUE(month, category)
            )"""
        )
        con.execute(
            """CREATE TABLE IF NOT EXISTS savings_goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                target_cents INTEGER NOT NULL CHECK(target_cents > 0),
                target_date TEXT,
                archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        con.execute(
            """CREATE TABLE IF NOT EXISTS savings_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                goal_id INTEGER NOT NULL REFERENCES savings_goals(id) ON DELETE CASCADE,
                wallet_id INTEGER REFERENCES wallets(id) ON DELETE SET NULL,
                kind TEXT NOT NULL CHECK(kind IN ('contribution','withdrawal')),
                amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
                entry_date TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        con.execute(
            """CREATE TABLE IF NOT EXISTS wallet_transfers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                from_wallet_id INTEGER NOT NULL REFERENCES wallets(id) ON DELETE RESTRICT,
                to_wallet_id INTEGER NOT NULL REFERENCES wallets(id) ON DELETE RESTRICT,
                amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
                transfer_date TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK(from_wallet_id != to_wallet_id)
            )"""
        )
        con.execute(
            """CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                entity_type TEXT,
                entity_id INTEGER,
                dedupe_key TEXT UNIQUE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                read_at TEXT
            )"""
        )
        con.execute("CREATE INDEX IF NOT EXISTS idx_budget_tx_date ON budget_transactions(transaction_date)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_budget_tx_category_date ON budget_transactions(category,transaction_date)")
        con.execute(
            """CREATE UNIQUE INDEX IF NOT EXISTS idx_budget_recurring_occurrence
            ON budget_transactions(recurring_id,transaction_date) WHERE recurring_id IS NOT NULL"""
        )
        con.execute("CREATE INDEX IF NOT EXISTS idx_savings_entries_goal_date ON savings_entries(goal_id,entry_date)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_transfers_date ON wallet_transfers(transfer_date)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_notifications_created ON notifications(created_at)")
        if con.execute("SELECT COUNT(*) FROM wallets").fetchone()[0] == 0:
            con.execute("INSERT INTO wallets(name) VALUES('Cash')")


def transaction_json(row):
    item = dict(row)
    item["amount"] = cents_to_decimal(item["amount_cents"])
    return item


def _transaction_reference(payload, existing=None):
    tracker = payload.get(
        "related_tracker", existing["related_tracker"] if existing is not None else ""
    )
    if tracker not in ("", "savings", "debt", "subscription"):
        raise FinanceError("Choose a valid related tracker.")
    reference = _text(
        payload,
        "related_reference",
        "related record",
        existing["related_reference"] if existing is not None else "",
        maximum=120,
    )
    if tracker and not reference:
        raise FinanceError("Enter the related record reference.")
    if not tracker and reference:
        raise FinanceError("Choose a related tracker for this reference.")
    return tracker, reference


def insert_transaction(db_factory, payload):
    if not isinstance(payload, dict):
        raise FinanceError("Invalid transaction data.")
    kind = payload.get("kind")
    if kind not in ("income", "expense"):
        raise FinanceError("Choose income or expense.")
    title = _text(payload, "title", "description", required=True)
    category = _text(payload, "category", "category", "General", maximum=60) or "General"
    payment_method = _text(payload, "payment_method", "payment method", "Other", maximum=40) or "Other"
    if payment_method not in PAYMENT_METHODS:
        raise FinanceError("Choose a valid payment method.")
    amount_cents = amount_to_cents(payload.get("amount"))
    transaction_date = _iso_date(payload.get("transaction_date"), "transaction date")
    notes = _text(payload, "notes", "notes", "", maximum=1000)
    related_tracker, related_reference = _transaction_reference(payload)
    wallet_id = payload.get("wallet_id")
    if wallet_id in ("", None):
        wallet_id = None
    elif isinstance(wallet_id, bool) or not str(wallet_id).isdigit():
        raise FinanceError("Choose a valid wallet.")
    else:
        wallet_id = int(wallet_id)

    with db_factory() as con:
        if wallet_id is not None and not con.execute(
            "SELECT 1 FROM wallets WHERE id=?", (wallet_id,)
        ).fetchone():
            raise FinanceError("The selected wallet no longer exists.")
        cursor = con.execute(
            """INSERT INTO budget_transactions
            (kind,title,category,amount_cents,transaction_date,payment_method,wallet_id,notes,
             related_tracker,related_reference)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (kind,title,category,amount_cents,transaction_date,payment_method,wallet_id,notes,
             related_tracker,related_reference)
        )
        transaction_id = cursor.lastrowid
        _transaction_notification(con, "recorded", transaction_id, title)
        _refresh_budget_notifications(con, transaction_date[:7])
        row = con.execute(
            "SELECT * FROM budget_transactions WHERE id=?", (transaction_id,)
        ).fetchone()
        return transaction_json(row)


def delete_transaction(db_factory, transaction_id):
    with db_factory() as con:
        row = con.execute(
            "SELECT title,transaction_date FROM budget_transactions WHERE id=?",
            (transaction_id,)
        ).fetchone()
        if row is None:
            return False
        con.execute("DELETE FROM budget_transactions WHERE id=?", (transaction_id,))
        _transaction_notification(con, "deleted", transaction_id, row["title"])
        _refresh_budget_notifications(con, row["transaction_date"][:7])
        return True


def _transaction_notification(con, action, transaction_id, title):
    labels = {
        "recorded": ("Transaction recorded", f"{title} was added to your ledger."),
        "updated": ("Transaction updated", f"{title} was updated."),
        "deleted": ("Transaction deleted", f"{title} was removed from your ledger.")
    }
    heading, message = labels[action]
    con.execute(
        "INSERT INTO notifications(kind,title,message,entity_type,entity_id) VALUES(?,?,?,?,?)",
        ("transaction", heading, message, "transaction", transaction_id)
    )


def _insert_notification(con, kind, title, message, dedupe_key=None, entity_type=None, entity_id=None):
    con.execute(
        """INSERT OR IGNORE INTO notifications
        (kind,title,message,dedupe_key,entity_type,entity_id) VALUES(?,?,?,?,?,?)""",
        (kind,title,message,dedupe_key,entity_type,entity_id)
    )


def _spent_for_month(con, month, category=None):
    query = "SELECT COALESCE(SUM(amount_cents),0) FROM budget_transactions WHERE kind='expense' AND substr(transaction_date,1,7)=?"
    parameters = [month]
    if category is not None:
        query += " AND category=? COLLATE NOCASE"
        parameters.append(category)
    return con.execute(query, parameters).fetchone()[0]


def _refresh_budget_notifications(con, month):
    budget = con.execute(
        "SELECT amount_cents FROM monthly_budgets WHERE month=?", (month,)
    ).fetchone()
    checks = []
    if budget and budget["amount_cents"] > 0:
        checks.append((
            f"overall:{month}", "Monthly budget", "overall",
            budget["amount_cents"], _spent_for_month(con, month)
        ))
    for row in con.execute(
        "SELECT id,category,amount_cents FROM category_budgets WHERE month=?", (month,)
    ):
        checks.append((
            f"category:{month}:{row['id']}", row["category"], "category",
            row["amount_cents"], _spent_for_month(con, month, row["category"])
        ))
    for key, label, kind, allocated, spent in checks:
        if allocated <= 0:
            continue
        percent = spent * 100 // allocated
        for threshold in THRESHOLDS:
            if percent >= threshold:
                _insert_notification(
                    con, "budget",
                    f"{label} at {threshold}%",
                    f"Spending reached {threshold}% of your {label.lower()} for {month}.",
                    f"budget:{key}:{threshold}", "budget", None
                )


def wallet_balances(con):
    wallets = con.execute("SELECT * FROM wallets ORDER BY name").fetchall()
    result = []
    for wallet in wallets:
        wallet_id = wallet["id"]
        income = con.execute(
            """SELECT COALESCE(SUM(amount_cents),0) FROM budget_transactions
            WHERE wallet_id=? AND kind='income'""", (wallet_id,)
        ).fetchone()[0]
        expenses = con.execute(
            """SELECT COALESCE(SUM(amount_cents),0) FROM budget_transactions
            WHERE wallet_id=? AND kind='expense'""", (wallet_id,)
        ).fetchone()[0]
        transfers_in = con.execute(
            "SELECT COALESCE(SUM(amount_cents),0) FROM wallet_transfers WHERE to_wallet_id=?",
            (wallet_id,)
        ).fetchone()[0]
        transfers_out = con.execute(
            "SELECT COALESCE(SUM(amount_cents),0) FROM wallet_transfers WHERE from_wallet_id=?",
            (wallet_id,)
        ).fetchone()[0]
        savings_out = con.execute(
            """SELECT COALESCE(SUM(amount_cents),0) FROM savings_entries
            WHERE wallet_id=? AND kind='contribution'""", (wallet_id,)
        ).fetchone()[0]
        savings_in = con.execute(
            """SELECT COALESCE(SUM(amount_cents),0) FROM savings_entries
            WHERE wallet_id=? AND kind='withdrawal'""", (wallet_id,)
        ).fetchone()[0]
        current = wallet["opening_balance_cents"] + income - expenses + transfers_in - transfers_out - savings_out + savings_in
        result.append({
            "id": wallet_id, "name": wallet["name"],
            "opening_balance_cents": wallet["opening_balance_cents"],
            "balance_cents": current, "balance": cents_to_decimal(current)
        })
    return result


def create_finance_blueprint(db_factory):
    finance = Blueprint("finance", __name__)

    @finance.errorhandler(FinanceError)
    def handle_finance_error(error):
        return jsonify(error=str(error)), 400

    @finance.get("/api/finance/transactions")
    def search_transactions():
        query = """SELECT t.*,w.name AS wallet_name
            FROM budget_transactions t LEFT JOIN wallets w ON w.id=t.wallet_id
            WHERE 1=1"""
        parameters = []
        start = request.args.get("start")
        end = request.args.get("end")
        month = request.args.get("month")
        if month:
            month = _month(month)
            query += " AND substr(t.transaction_date,1,7)=?"
            parameters.append(month)
        if start:
            start = _iso_date(start, "start date")
            query += " AND t.transaction_date>=?"
            parameters.append(start)
        if end:
            end = _iso_date(end, "end date")
            query += " AND t.transaction_date<=?"
            parameters.append(end)
        if start and end and start > end:
            raise FinanceError("Start date must not be after end date.")
        kind = request.args.get("kind")
        if kind:
            if kind not in ("income", "expense"):
                raise FinanceError("Choose a valid transaction type.")
            query += " AND t.kind=?"
            parameters.append(kind)
        category = request.args.get("category")
        if category:
            query += " AND t.category=? COLLATE NOCASE"
            parameters.append(category)
        payment_method = request.args.get("payment_method")
        if payment_method:
            query += " AND t.payment_method=?"
            parameters.append(payment_method)
        wallet_id = request.args.get("wallet_id")
        if wallet_id:
            if not wallet_id.isdigit():
                raise FinanceError("Choose a valid wallet.")
            query += " AND t.wallet_id=?"
            parameters.append(int(wallet_id))
        search = request.args.get("q", "").strip()
        if search:
            query += " AND (t.title LIKE ? OR t.category LIKE ? OR t.notes LIKE ?)"
            pattern = f"%{search[:100]}%"
            parameters.extend([pattern, pattern, pattern])
        ordering = {
            "date_asc": "t.transaction_date ASC,t.id ASC",
            "amount_asc": "t.amount_cents ASC,t.transaction_date DESC",
            "amount_desc": "t.amount_cents DESC,t.transaction_date DESC",
            "date_desc": "t.transaction_date DESC,t.id DESC"
        }.get(request.args.get("sort", "date_desc"))
        query += f" ORDER BY {ordering}"
        try:
            limit = min(max(int(request.args.get("limit", 500)), 1), 2000)
            offset = max(int(request.args.get("offset", 0)), 0)
        except ValueError:
            raise FinanceError("Invalid page size.")
        query += " LIMIT ? OFFSET ?"
        parameters.extend([limit, offset])
        with db_factory() as con:
            rows = [transaction_json(row) for row in con.execute(query, parameters)]
        return jsonify(rows)

    @finance.get("/api/finance/transactions/<int:transaction_id>")
    def transaction_detail(transaction_id):
        with db_factory() as con:
            row = con.execute(
                """SELECT t.*,w.name AS wallet_name FROM budget_transactions t
                LEFT JOIN wallets w ON w.id=t.wallet_id WHERE t.id=?""",
                (transaction_id,)
            ).fetchone()
        if row is None:
            return jsonify(error="Transaction not found."), 404
        return jsonify(transaction_json(row))

    @finance.patch("/api/finance/transactions/<int:transaction_id>")
    def edit_transaction(transaction_id):
        payload = _json_object()
        with db_factory() as con:
            old = con.execute(
                "SELECT * FROM budget_transactions WHERE id=?", (transaction_id,)
            ).fetchone()
            if old is None:
                return jsonify(error="Transaction not found."), 404
            kind = payload.get("kind", old["kind"])
            if kind not in ("income", "expense"):
                raise FinanceError("Choose income or expense.")
            title = _text(payload, "title", "description", old["title"], required=True)
            category = _text(payload, "category", "category", old["category"], maximum=60) or "General"
            payment_method = _text(payload, "payment_method", "payment method", old["payment_method"], maximum=40)
            if payment_method not in PAYMENT_METHODS:
                raise FinanceError("Choose a valid payment method.")
            amount_cents = old["amount_cents"] if "amount" not in payload else amount_to_cents(payload["amount"])
            transaction_date = _iso_date(payload.get("transaction_date", old["transaction_date"]), "transaction date")
            notes = _text(payload, "notes", "notes", old["notes"], maximum=1000)
            related_tracker, related_reference = _transaction_reference(payload, old)
            wallet_id = payload.get("wallet_id", old["wallet_id"])
            if wallet_id in ("", None):
                wallet_id = None
            elif isinstance(wallet_id, bool) or not str(wallet_id).isdigit():
                raise FinanceError("Choose a valid wallet.")
            else:
                wallet_id = int(wallet_id)
            if wallet_id is not None and not con.execute(
                "SELECT 1 FROM wallets WHERE id=?", (wallet_id,)
            ).fetchone():
                raise FinanceError("The selected wallet no longer exists.")
            con.execute(
                """UPDATE budget_transactions SET kind=?,title=?,category=?,amount_cents=?,
                transaction_date=?,payment_method=?,wallet_id=?,notes=?,related_tracker=?,
                related_reference=? WHERE id=?""",
                (kind,title,category,amount_cents,transaction_date,payment_method,wallet_id,
                 notes,related_tracker,related_reference,transaction_id)
            )
            _transaction_notification(con, "updated", transaction_id, title)
            _refresh_budget_notifications(con, old["transaction_date"][:7])
            _refresh_budget_notifications(con, transaction_date[:7])
            row = con.execute(
                "SELECT * FROM budget_transactions WHERE id=?", (transaction_id,)
            ).fetchone()
        return jsonify(transaction_json(row))

    @finance.get("/api/finance/summary")
    def financial_summary():
        month = _month(request.args.get("month", date.today().strftime("%Y-%m")))
        previous = _previous_month(month)
        with db_factory() as con:
            current = _period_totals(con, month + "-01", _month_last_day(month))
            prior = _period_totals(con, previous + "-01", _month_last_day(previous))
            budget = con.execute(
                "SELECT amount_cents FROM monthly_budgets WHERE month=?", (month,)
            ).fetchone()
            savings = _savings_total(con)
            categories = _category_totals(con, month + "-01", _month_last_day(month))
            wallets = wallet_balances(con)
        budget_cents = budget["amount_cents"] if budget else None
        return jsonify({
            "month": month,
            "income_cents": current["income_cents"],
            "expense_cents": current["expense_cents"],
            "net_cents": current["income_cents"] - current["expense_cents"],
            "savings_cents": savings,
            "remaining_budget_cents": budget_cents - current["expense_cents"] if budget_cents is not None else None,
            "budget_cents": budget_cents,
            "transaction_count": current["transaction_count"],
            "previous_month": {
                "income_cents": prior["income_cents"],
                "expense_cents": prior["expense_cents"],
                "net_cents": prior["income_cents"] - prior["expense_cents"]
            },
            "categories": categories,
            "wallet_balance_cents": sum(wallet["balance_cents"] for wallet in wallets)
        })

    @finance.route("/api/finance/budget", methods=["GET", "PUT"])
    def monthly_budget():
        if request.method == "GET":
            month = _month(request.args.get("month", date.today().strftime("%Y-%m")))
            with db_factory() as con:
                budget = con.execute(
                    "SELECT amount_cents FROM monthly_budgets WHERE month=?", (month,)
                ).fetchone()
                spent = _spent_for_month(con, month)
                categories = []
                for row in con.execute(
                    "SELECT id,category,amount_cents FROM category_budgets WHERE month=? ORDER BY category",
                    (month,)
                ):
                    actual = _spent_for_month(con, month, row["category"])
                    categories.append({
                        "id": row["id"], "category": row["category"],
                        "budget_cents": row["amount_cents"], "spent_cents": actual,
                        "remaining_cents": row["amount_cents"] - actual,
                        "percent": round(actual * 100 / row["amount_cents"]) if row["amount_cents"] else 0
                    })
            amount = budget["amount_cents"] if budget else 0
            return jsonify({
                "month": month, "budget_cents": amount, "spent_cents": spent,
                "remaining_cents": amount - spent,
                "percent": round(spent * 100 / amount) if amount else 0,
                "categories": categories
            })

        payload = _json_object()
        month = _month(payload.get("month"))
        amount_cents = _nonnegative_cents(payload.get("amount"))
        with db_factory() as con:
            con.execute(
                """INSERT INTO monthly_budgets(month,amount_cents) VALUES(?,?)
                ON CONFLICT(month) DO UPDATE SET amount_cents=excluded.amount_cents,
                updated_at=CURRENT_TIMESTAMP""", (month,amount_cents)
            )
            _refresh_budget_notifications(con, month)
        return jsonify(ok=True, month=month, budget_cents=amount_cents)

    @finance.post("/api/finance/category-budgets")
    def save_category_budget():
        payload = _json_object()
        month = _month(payload.get("month"))
        category = _text(payload, "category", "category", required=True, maximum=60)
        amount_cents = _nonnegative_cents(payload.get("amount"))
        with db_factory() as con:
            con.execute(
                """INSERT INTO category_budgets(month,category,amount_cents) VALUES(?,?,?)
                ON CONFLICT(month,category) DO UPDATE SET amount_cents=excluded.amount_cents""",
                (month,category,amount_cents)
            )
            row = con.execute(
                "SELECT id FROM category_budgets WHERE month=? AND category=? COLLATE NOCASE",
                (month,category)
            ).fetchone()
            _refresh_budget_notifications(con, month)
        return jsonify(ok=True, id=row["id"])

    @finance.delete("/api/finance/category-budgets/<int:budget_id>")
    def delete_category_budget(budget_id):
        with db_factory() as con:
            row = con.execute(
                "SELECT month FROM category_budgets WHERE id=?", (budget_id,)
            ).fetchone()
            if row is None:
                return jsonify(error="Category budget not found."), 404
            con.execute("DELETE FROM category_budgets WHERE id=?", (budget_id,))
        return jsonify(ok=True)

    @finance.get("/api/finance/wallets")
    def list_wallets():
        with db_factory() as con:
            return jsonify(wallet_balances(con))

    @finance.post("/api/finance/wallets")
    def create_wallet():
        payload = _json_object()
        name = _text(payload, "name", "wallet name", required=True, maximum=60)
        balance_cents = _nonnegative_cents(payload.get("opening_balance", 0))
        with db_factory() as con:
            try:
                cursor = con.execute(
                    "INSERT INTO wallets(name,opening_balance_cents) VALUES(?,?)",
                    (name,balance_cents)
                )
            except sqlite3.IntegrityError:
                raise FinanceError("A wallet with that name already exists.")
        return jsonify(ok=True, id=cursor.lastrowid), 201

    @finance.patch("/api/finance/wallets/<int:wallet_id>")
    def edit_wallet(wallet_id):
        payload = _json_object()
        with db_factory() as con:
            row = con.execute("SELECT * FROM wallets WHERE id=?", (wallet_id,)).fetchone()
            if row is None:
                return jsonify(error="Wallet not found."), 404
            name = _text(payload, "name", "wallet name", row["name"], maximum=60, required=True)
            opening = row["opening_balance_cents"]
            if "opening_balance" in payload:
                opening = _nonnegative_cents(payload["opening_balance"])
            try:
                con.execute(
                    "UPDATE wallets SET name=?,opening_balance_cents=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (name,opening,wallet_id)
                )
            except sqlite3.IntegrityError:
                raise FinanceError("A wallet with that name already exists.")
        return jsonify(ok=True)

    @finance.delete("/api/finance/wallets/<int:wallet_id>")
    def delete_wallet(wallet_id):
        with db_factory() as con:
            if not con.execute("SELECT 1 FROM wallets WHERE id=?", (wallet_id,)).fetchone():
                return jsonify(error="Wallet not found."), 404
            related = con.execute(
                """SELECT
                EXISTS(SELECT 1 FROM budget_transactions WHERE wallet_id=?)
                OR EXISTS(SELECT 1 FROM wallet_transfers WHERE from_wallet_id=? OR to_wallet_id=?)
                OR EXISTS(SELECT 1 FROM savings_entries WHERE wallet_id=?)
                OR EXISTS(SELECT 1 FROM recurring_transactions WHERE wallet_id=?)""",
                (wallet_id,wallet_id,wallet_id,wallet_id,wallet_id)
            ).fetchone()[0]
            if related:
                return jsonify(error="This wallet has financial history. Move or remove its linked records before deleting it."), 409
            con.execute("DELETE FROM wallets WHERE id=?", (wallet_id,))
        return jsonify(ok=True)

    @finance.get("/api/finance/wallet-transfers")
    def list_transfers():
        with db_factory() as con:
            rows = con.execute(
                """SELECT t.*,f.name AS from_wallet,tow.name AS to_wallet
                FROM wallet_transfers t
                JOIN wallets f ON f.id=t.from_wallet_id
                JOIN wallets tow ON tow.id=t.to_wallet_id
                ORDER BY t.transfer_date DESC,t.id DESC LIMIT 1000"""
            ).fetchall()
        return jsonify([_money_row(row, "amount_cents") for row in rows])

    @finance.post("/api/finance/wallet-transfers")
    def create_transfer():
        payload = _json_object()
        source = _positive_id(payload.get("from_wallet_id"), "source wallet")
        destination = _positive_id(payload.get("to_wallet_id"), "destination wallet")
        if source == destination:
            raise FinanceError("Choose two different wallets.")
        amount = amount_to_cents(payload.get("amount"))
        transfer_date = _iso_date(payload.get("transfer_date"), "transfer date")
        notes = _text(payload, "notes", "notes", "", maximum=1000)
        with db_factory() as con:
            balances = {item["id"]: item["balance_cents"] for item in wallet_balances(con)}
            if source not in balances or destination not in balances:
                raise FinanceError("The selected wallet no longer exists.")
            if balances[source] < amount:
                raise FinanceError("The source wallet does not have enough available funds.")
            cursor = con.execute(
                """INSERT INTO wallet_transfers
                (from_wallet_id,to_wallet_id,amount_cents,transfer_date,notes) VALUES(?,?,?,?,?)""",
                (source,destination,amount,transfer_date,notes)
            )
            _insert_notification(
                con, "wallet", "Wallet transfer recorded",
                f"Funds were transferred between wallets on {transfer_date}.",
                None, "transfer", cursor.lastrowid
            )
        return jsonify(ok=True, id=cursor.lastrowid), 201

    @finance.get("/api/finance/savings/goals")
    def list_savings_goals():
        with db_factory() as con:
            goals = con.execute(
                "SELECT * FROM savings_goals WHERE archived=0 ORDER BY target_date,name"
            ).fetchall()
            result = []
            for goal in goals:
                saved = _goal_balance(con, goal["id"])
                result.append({
                    "id": goal["id"], "name": goal["name"],
                    "target_cents": goal["target_cents"], "saved_cents": saved,
                    "remaining_cents": max(0, goal["target_cents"]-saved),
                    "percent": min(100, round(saved*100/goal["target_cents"])),
                    "target_date": goal["target_date"]
                })
        return jsonify(result)

    @finance.post("/api/finance/savings/goals")
    def create_savings_goal():
        payload = _json_object()
        name = _text(payload, "name", "goal name", required=True, maximum=80)
        target = amount_to_cents(payload.get("target_amount"))
        target_date = payload.get("target_date") or None
        if target_date is not None:
            target_date = _iso_date(target_date, "target date")
        with db_factory() as con:
            cursor = con.execute(
                "INSERT INTO savings_goals(name,target_cents,target_date) VALUES(?,?,?)",
                (name,target,target_date)
            )
        return jsonify(ok=True, id=cursor.lastrowid), 201

    @finance.patch("/api/finance/savings/goals/<int:goal_id>")
    def edit_savings_goal(goal_id):
        payload = _json_object()
        with db_factory() as con:
            goal = con.execute("SELECT * FROM savings_goals WHERE id=? AND archived=0", (goal_id,)).fetchone()
            if goal is None:
                return jsonify(error="Savings goal not found."), 404
            name = _text(payload, "name", "goal name", goal["name"], required=True, maximum=80)
            target = goal["target_cents"] if "target_amount" not in payload else amount_to_cents(payload["target_amount"])
            target_date = payload.get("target_date", goal["target_date"])
            if target_date:
                target_date = _iso_date(target_date, "target date")
            con.execute(
                """UPDATE savings_goals SET name=?,target_cents=?,target_date=?,
                updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                (name,target,target_date,goal_id)
            )
            saved = _goal_balance(con, goal_id)
            if saved >= target:
                _insert_notification(
                    con, "savings", "Savings goal achieved",
                    f"You reached your savings target for {name}.",
                    f"savings-goal:{goal_id}:achieved", "savings_goal", goal_id
                )
        return jsonify(ok=True)

    @finance.delete("/api/finance/savings/goals/<int:goal_id>")
    def delete_savings_goal(goal_id):
        with db_factory() as con:
            goal = con.execute("SELECT id FROM savings_goals WHERE id=?", (goal_id,)).fetchone()
            if goal is None:
                return jsonify(error="Savings goal not found."), 404
            if con.execute(
                "SELECT 1 FROM savings_entries WHERE goal_id=? LIMIT 1", (goal_id,)
            ).fetchone():
                con.execute(
                    "UPDATE savings_goals SET archived=1,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (goal_id,)
                )
            else:
                con.execute("DELETE FROM savings_goals WHERE id=?", (goal_id,))
        return jsonify(ok=True)

    @finance.get("/api/finance/savings/goals/<int:goal_id>/entries")
    def list_savings_entries(goal_id):
        with db_factory() as con:
            if not con.execute("SELECT 1 FROM savings_goals WHERE id=?", (goal_id,)).fetchone():
                return jsonify(error="Savings goal not found."), 404
            rows = con.execute(
                """SELECT e.*,w.name AS wallet_name FROM savings_entries e
                LEFT JOIN wallets w ON w.id=e.wallet_id
                WHERE e.goal_id=? ORDER BY e.entry_date DESC,e.id DESC""", (goal_id,)
            ).fetchall()
        return jsonify([_money_row(row, "amount_cents") for row in rows])

    @finance.delete("/api/finance/savings/entries/<int:entry_id>")
    def delete_savings_entry(entry_id):
        with db_factory() as con:
            cursor = con.execute("DELETE FROM savings_entries WHERE id=?", (entry_id,))
        if cursor.rowcount == 0:
            return jsonify(error="Savings entry not found."), 404
        return jsonify(ok=True)

    @finance.post("/api/finance/savings/goals/<int:goal_id>/entries")
    def create_savings_entry(goal_id):
        payload = _json_object()
        kind = payload.get("kind")
        if kind not in ("contribution", "withdrawal"):
            raise FinanceError("Choose contribution or withdrawal.")
        amount = amount_to_cents(payload.get("amount"))
        entry_date = _iso_date(payload.get("entry_date"), "entry date")
        notes = _text(payload, "notes", "notes", "", maximum=1000)
        wallet_id = payload.get("wallet_id")
        if wallet_id in ("", None):
            wallet_id = None
        else:
            wallet_id = _positive_id(wallet_id, "wallet")
        with db_factory() as con:
            goal = con.execute(
                "SELECT * FROM savings_goals WHERE id=? AND archived=0", (goal_id,)
            ).fetchone()
            if goal is None:
                return jsonify(error="Savings goal not found."), 404
            current = _goal_balance(con, goal_id)
            if kind == "withdrawal" and amount > current:
                raise FinanceError("Withdrawal cannot exceed the amount saved for this goal.")
            if wallet_id is not None:
                balances = {item["id"]: item["balance_cents"] for item in wallet_balances(con)}
                if wallet_id not in balances:
                    raise FinanceError("The selected wallet no longer exists.")
                if kind == "contribution" and balances[wallet_id] < amount:
                    raise FinanceError("The selected wallet does not have enough available funds.")
            cursor = con.execute(
                """INSERT INTO savings_entries
                (goal_id,wallet_id,kind,amount_cents,entry_date,notes) VALUES(?,?,?,?,?,?)""",
                (goal_id,wallet_id,kind,amount,entry_date,notes)
            )
            updated_balance = _goal_balance(con, goal_id)
            if updated_balance >= goal["target_cents"]:
                _insert_notification(
                    con, "savings", "Savings goal achieved",
                    f"You reached your savings target for {goal['name']}.",
                    f"savings-goal:{goal_id}:achieved", "savings_goal", goal_id
                )
            _insert_notification(
                con, "savings",
                "Savings contribution recorded" if kind == "contribution" else "Savings withdrawal recorded",
                f"{cents_to_decimal(amount)} {CURRENCY_CODE} was recorded for {goal['name']}.",
                None, "savings_goal", goal_id
            )
        return jsonify(ok=True, id=cursor.lastrowid, saved_cents=updated_balance), 201

    @finance.get("/api/finance/recurring")
    def list_recurring():
        process_due_recurring(db_factory)
        with db_factory() as con:
            rows = con.execute(
                """SELECT r.*,w.name AS wallet_name FROM recurring_transactions r
                LEFT JOIN wallets w ON w.id=r.wallet_id ORDER BY r.active DESC,r.next_run_date"""
            ).fetchall()
        return jsonify([_money_row(row, "amount_cents") for row in rows])

    @finance.post("/api/finance/recurring")
    def create_recurring():
        payload = _json_object()
        kind, title, category, amount, payment, wallet_id, frequency, start, end = _recurring_fields(payload)
        with db_factory() as con:
            if wallet_id is not None and not con.execute(
                "SELECT 1 FROM wallets WHERE id=?", (wallet_id,)
            ).fetchone():
                raise FinanceError("The selected wallet no longer exists.")
            cursor = con.execute(
                """INSERT INTO recurring_transactions
                (kind,title,category,amount_cents,payment_method,wallet_id,frequency,
                 start_date,end_date,next_run_date,anchor_day,anchor_month)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (kind,title,category,amount,payment,wallet_id,frequency,start,end,start,
                 int(start[8:10]),int(start[5:7]))
            )
            rule_id = cursor.lastrowid
        process_due_recurring(db_factory)
        return jsonify(ok=True, id=rule_id), 201

    @finance.patch("/api/finance/recurring/<int:rule_id>")
    def edit_recurring(rule_id):
        payload = _json_object()
        with db_factory() as con:
            old = con.execute(
                "SELECT * FROM recurring_transactions WHERE id=?", (rule_id,)
            ).fetchone()
            if old is None:
                return jsonify(error="Recurring transaction not found."), 404
            values = {
                "kind": payload.get("kind", old["kind"]),
                "title": payload.get("title", old["title"]),
                "category": payload.get("category", old["category"]),
                "amount": payload.get("amount", cents_to_decimal(old["amount_cents"])),
                "payment_method": payload.get("payment_method", old["payment_method"]),
                "wallet_id": payload.get("wallet_id", old["wallet_id"]),
                "frequency": payload.get("frequency", old["frequency"]),
                "start_date": payload.get("start_date", old["start_date"]),
                "end_date": payload.get("end_date", old["end_date"]),
            }
            kind, title, category, amount, payment, wallet_id, frequency, start, end = _recurring_fields(values)
            active = payload.get("active", old["active"])
            if active not in (0, 1, False, True):
                raise FinanceError("Choose a valid active status.")
            if wallet_id is not None and not con.execute(
                "SELECT 1 FROM wallets WHERE id=?", (wallet_id,)
            ).fetchone():
                raise FinanceError("The selected wallet no longer exists.")
            schedule_changed = frequency != old["frequency"] or start != old["start_date"]
            next_run = start if schedule_changed else old["next_run_date"]
            con.execute(
                """UPDATE recurring_transactions SET kind=?,title=?,category=?,amount_cents=?,
                payment_method=?,wallet_id=?,frequency=?,start_date=?,end_date=?,
                next_run_date=?,active=? WHERE id=?""",
                (kind,title,category,amount,payment,wallet_id,frequency,start,end,next_run,int(active),rule_id)
            )
        process_due_recurring(db_factory)
        return jsonify(ok=True)

    @finance.delete("/api/finance/recurring/<int:rule_id>")
    def deactivate_recurring(rule_id):
        with db_factory() as con:
            cursor = con.execute(
                "UPDATE recurring_transactions SET active=0 WHERE id=?", (rule_id,)
            )
        if cursor.rowcount == 0:
            return jsonify(error="Recurring transaction not found."), 404
        return jsonify(ok=True)

    @finance.post("/api/finance/reports")
    def financial_report():
        payload = _json_object()
        start = _iso_date(payload.get("start"), "start date")
        end = _iso_date(payload.get("end"), "end date")
        if start > end:
            raise FinanceError("Start date must not be after end date.")
        with db_factory() as con:
            totals = _period_totals(con, start, end)
            categories = _category_totals(con, start, end)
            daily = [
                dict(row) for row in con.execute(
                    """SELECT transaction_date AS day,
                    COALESCE(SUM(CASE WHEN kind='income' THEN amount_cents ELSE 0 END),0) AS income_cents,
                    COALESCE(SUM(CASE WHEN kind='expense' THEN amount_cents ELSE 0 END),0) AS expense_cents
                    FROM budget_transactions WHERE transaction_date BETWEEN ? AND ?
                    GROUP BY transaction_date ORDER BY transaction_date""", (start,end)
                )
            ]
            monthly = [
                dict(row) for row in con.execute(
                    """SELECT substr(transaction_date,1,7) AS month,
                    COALESCE(SUM(CASE WHEN kind='income' THEN amount_cents ELSE 0 END),0) AS income_cents,
                    COALESCE(SUM(CASE WHEN kind='expense' THEN amount_cents ELSE 0 END),0) AS expense_cents
                    FROM budget_transactions WHERE transaction_date BETWEEN ? AND ?
                    GROUP BY substr(transaction_date,1,7) ORDER BY month""", (start,end)
                )
            ]
            savings = con.execute(
                """SELECT COALESCE(SUM(CASE WHEN kind='contribution' THEN amount_cents
                ELSE -amount_cents END),0) FROM savings_entries WHERE entry_date BETWEEN ? AND ?""",
                (start,end)
            ).fetchone()[0]
        return jsonify({
            "start":start,"end":end,**totals,
            "net_cents":totals["income_cents"]-totals["expense_cents"],
            "categories":categories,"daily":daily,"monthly":monthly,
            "savings_change_cents":savings
        })

    @finance.get("/api/finance/calendar")
    def financial_calendar():
        process_due_recurring(db_factory)
        month = _month(request.args.get("month", date.today().strftime("%Y-%m")))
        first, last = month + "-01", _month_last_day(month)
        with db_factory() as con:
            transactions = con.execute(
                """SELECT id,kind,title,category,amount_cents,transaction_date,payment_method
                FROM budget_transactions WHERE transaction_date BETWEEN ? AND ?
                ORDER BY transaction_date,id""", (first,last)
            ).fetchall()
            savings = con.execute(
                """SELECT id,goal_id,kind,amount_cents,entry_date,notes
                FROM savings_entries WHERE entry_date BETWEEN ? AND ? ORDER BY entry_date,id""",
                (first,last)
            ).fetchall()
            transfers = con.execute(
                """SELECT t.id,t.amount_cents,t.transfer_date,f.name AS from_wallet,
                w.name AS to_wallet FROM wallet_transfers t
                JOIN wallets f ON f.id=t.from_wallet_id JOIN wallets w ON w.id=t.to_wallet_id
                WHERE t.transfer_date BETWEEN ? AND ? ORDER BY t.transfer_date,t.id""", (first,last)
            ).fetchall()
            recurring = con.execute(
                """SELECT id,kind,title,category,amount_cents,next_run_date
                FROM recurring_transactions WHERE active=1 AND next_run_date BETWEEN ? AND ?
                ORDER BY next_run_date,id""", (first,last)
            ).fetchall()
            goals = {
                row["id"]: row["name"] for row in con.execute("SELECT id,name FROM savings_goals")
            }
        events = []
        for row in transactions:
            item = dict(row)
            item.update({"date":item.pop("transaction_date"),"event_type":row["kind"]})
            events.append(item)
        for row in savings:
            item = dict(row)
            item.update({
                "date":item.pop("entry_date"),"event_type":"savings",
                "title":goals.get(row["goal_id"],"Savings goal")
            })
            events.append(item)
        for row in transfers:
            item = dict(row)
            item.update({
                "date":item.pop("transfer_date"),"event_type":"transfer",
                "title":f"{row['from_wallet']} → {row['to_wallet']}"
            })
            events.append(item)
        for row in recurring:
            item = dict(row)
            item.update({"date":item.pop("next_run_date"),"event_type":"upcoming"})
            events.append(item)
        events.sort(key=lambda item: (item["date"], item["event_type"], item.get("id",0)))
        return jsonify({"month":month,"events":events})

    @finance.get("/api/finance/forecast")
    def financial_forecast():
        month = _month(request.args.get("month", date.today().strftime("%Y-%m")))
        today = date.today()
        if month != today.strftime("%Y-%m"):
            return jsonify({
                "month":month,"available":False,
                "message":"Forecasts are available for the current month only."
            })
        days = calendar.monthrange(today.year,today.month)[1]
        with db_factory() as con:
            totals = _period_totals(con, month+"-01", today.isoformat())
            budget = con.execute(
                "SELECT amount_cents FROM monthly_budgets WHERE month=?", (month,)
            ).fetchone()
        elapsed = max(today.day,1)
        average = int((Decimal(totals["expense_cents"])/elapsed).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        projected_expenses = int((Decimal(totals["expense_cents"])*days/elapsed).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        net = totals["income_cents"]-totals["expense_cents"]
        projected_net = int((Decimal(net)*days/elapsed).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        budget_cents = budget["amount_cents"] if budget else None
        return jsonify({
            "month":month,"available":True,
            "actual_expenses_cents":totals["expense_cents"],
            "average_daily_spending_cents":average,
            "projected_monthly_expenses_cents":projected_expenses,
            "projected_end_balance_cents":projected_net,
            "estimated_remaining_budget_cents":budget_cents-projected_expenses if budget_cents is not None else None,
            "explanation":f"Based on actual activity through day {today.day}, projected across {days} days."
        })

    @finance.get("/api/finance/notifications")
    def list_notifications():
        unread_only = request.args.get("unread") == "1"
        query = "SELECT * FROM notifications"
        if unread_only:
            query += " WHERE read_at IS NULL"
        query += " ORDER BY created_at DESC,id DESC LIMIT 200"
        with db_factory() as con:
            rows = [dict(row) for row in con.execute(query)]
        return jsonify(rows)

    @finance.post("/api/finance/notifications/<int:notification_id>/read")
    def mark_notification_read(notification_id):
        with db_factory() as con:
            cursor = con.execute(
                "UPDATE notifications SET read_at=CURRENT_TIMESTAMP WHERE id=?",
                (notification_id,)
            )
        if cursor.rowcount == 0:
            return jsonify(error="Notification not found."), 404
        return jsonify(ok=True)

    @finance.post("/api/finance/notifications/read-all")
    def mark_all_notifications_read():
        with db_factory() as con:
            con.execute("UPDATE notifications SET read_at=CURRENT_TIMESTAMP WHERE read_at IS NULL")
        return jsonify(ok=True)

    @finance.get("/api/finance/export")
    def export_finances():
        start = _iso_date(request.args.get("start"), "start date")
        end = _iso_date(request.args.get("end"), "end date")
        if start > end:
            raise FinanceError("Start date must not be after end date.")
        export_type = request.args.get("type", "transactions")
        output = io.StringIO()
        writer = csv.writer(output)
        with db_factory() as con:
            if export_type == "transactions":
                writer.writerow(("Date","Type","Description","Category",f"Amount ({CURRENCY_CODE})","Payment method","Wallet","Notes","Related tracker","Related reference"))
                rows = con.execute(
                    """SELECT t.transaction_date,t.kind,t.title,t.category,t.amount_cents,
                    t.payment_method,w.name AS wallet,t.notes,t.related_tracker,t.related_reference
                    FROM budget_transactions t LEFT JOIN wallets w ON w.id=t.wallet_id
                    WHERE t.transaction_date BETWEEN ? AND ? ORDER BY t.transaction_date,t.id""",
                    (start,end)
                )
                for row in rows:
                    writer.writerow(tuple(_csv_safe(value) for value in (
                        row["transaction_date"],row["kind"],row["title"],row["category"],
                        cents_to_decimal(row["amount_cents"]),row["payment_method"],row["wallet"] or "",
                        row["notes"],row["related_tracker"],row["related_reference"]
                    )))
            elif export_type == "summary":
                totals = _period_totals(con,start,end)
                writer.writerow(("Start date",start))
                writer.writerow(("End date",end))
                writer.writerow((f"Income ({CURRENCY_CODE})",cents_to_decimal(totals["income_cents"])))
                writer.writerow((f"Expenses ({CURRENCY_CODE})",cents_to_decimal(totals["expense_cents"])))
                writer.writerow((f"Net balance ({CURRENCY_CODE})",cents_to_decimal(totals["income_cents"]-totals["expense_cents"])))
                writer.writerow(("Transactions",totals["transaction_count"]))
                writer.writerow(())
                writer.writerow(("Expense category",f"Amount ({CURRENCY_CODE})"))
                for row in _category_totals(con,start,end):
                    writer.writerow((_csv_safe(row["category"]),cents_to_decimal(row["amount_cents"])))
            else:
                raise FinanceError("Choose transactions or summary export.")
        response = make_response(output.getvalue())
        response.headers["Content-Type"] = "text/csv; charset=utf-8"
        response.headers["Content-Disposition"] = f'attachment; filename="quiet-progress-{export_type}-{start}-to-{end}.csv"'
        return response

    return finance


def _positive_id(value, label):
    if isinstance(value, bool) or not str(value).isdigit() or int(value) <= 0:
        raise FinanceError(f"Choose a valid {label}.")
    return int(value)


def _nonnegative_cents(value):
    if isinstance(value, bool):
        raise FinanceError("Enter a valid opening balance.")
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise FinanceError("Enter a valid opening balance.")
    if not amount.is_finite() or amount < 0 or amount != amount.quantize(CENT, rounding=ROUND_HALF_UP):
        raise FinanceError("Opening balance must be zero or a positive amount with up to two decimals.")
    return int(amount * 100)


def _money_row(row, amount_column):
    item = dict(row)
    item["amount"] = cents_to_decimal(item[amount_column])
    return item


def _period_totals(con, start, end):
    row = con.execute(
        """SELECT
        COALESCE(SUM(CASE WHEN kind='income' THEN amount_cents ELSE 0 END),0) AS income_cents,
        COALESCE(SUM(CASE WHEN kind='expense' THEN amount_cents ELSE 0 END),0) AS expense_cents,
        COUNT(*) AS transaction_count
        FROM budget_transactions WHERE transaction_date BETWEEN ? AND ?""", (start,end)
    ).fetchone()
    return dict(row)


def _category_totals(con, start, end):
    rows = con.execute(
        """SELECT category,COALESCE(SUM(amount_cents),0) AS amount_cents
        FROM budget_transactions WHERE kind='expense' AND transaction_date BETWEEN ? AND ?
        GROUP BY category ORDER BY amount_cents DESC""", (start,end)
    ).fetchall()
    return [dict(row) for row in rows]


def _previous_month(month):
    year, number = map(int, month.split("-"))
    return f"{year-1:04d}-12" if number == 1 else f"{year:04d}-{number-1:02d}"


def _month_last_day(month):
    year, number = map(int, month.split("-"))
    return f"{month}-{calendar.monthrange(year, number)[1]:02d}"


def _savings_total(con):
    value = con.execute(
        """SELECT COALESCE(SUM(CASE WHEN kind='contribution' THEN amount_cents
        ELSE -amount_cents END),0) FROM savings_entries"""
    ).fetchone()[0]
    return value


def _goal_balance(con, goal_id):
    return con.execute(
        """SELECT COALESCE(SUM(CASE WHEN kind='contribution' THEN amount_cents
        ELSE -amount_cents END),0) FROM savings_entries WHERE goal_id=?""", (goal_id,)
    ).fetchone()[0]


def _csv_safe(value):
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text
    return text


def _recurring_fields(payload):
    kind = payload.get("kind")
    if kind not in ("income", "expense"):
        raise FinanceError("Choose income or expense.")
    title = _text(payload, "title", "description", required=True)
    category = _text(payload, "category", "category", "General", maximum=60) or "General"
    amount = amount_to_cents(payload.get("amount"))
    payment = _text(payload, "payment_method", "payment method", "Other", maximum=40) or "Other"
    if payment not in PAYMENT_METHODS:
        raise FinanceError("Choose a valid payment method.")
    wallet_id = payload.get("wallet_id")
    wallet_id = None if wallet_id in ("", None) else _positive_id(wallet_id, "wallet")
    frequency = payload.get("frequency")
    if frequency not in FREQUENCIES:
        raise FinanceError("Choose a valid recurring frequency.")
    start = _iso_date(payload.get("start_date"), "start date")
    end = payload.get("end_date") or None
    if end is not None:
        end = _iso_date(end, "end date")
        if end < start:
            raise FinanceError("End date must be on or after the start date.")
    return kind,title,category,amount,payment,wallet_id,frequency,start,end


def _next_recurring_date(current, rule):
    current_date = date.fromisoformat(current)
    frequency = rule["frequency"]
    if frequency == "daily":
        next_date = current_date + timedelta(days=1)
    elif frequency == "weekly":
        next_date = current_date + timedelta(days=7)
    elif frequency == "monthly":
        year, month = current_date.year, current_date.month + 1
        if month == 13:
            year, month = year + 1, 1
        day = min(rule["anchor_day"], calendar.monthrange(year,month)[1])
        next_date = date(year,month,day)
    else:
        year = current_date.year + 1
        day = min(rule["anchor_day"], calendar.monthrange(year,rule["anchor_month"])[1])
        next_date = date(year,rule["anchor_month"],day)
    return next_date.isoformat()


def process_due_recurring(db_factory, today=None):
    today = today or date.today()
    today_string = today.isoformat()
    upcoming_end = (today + timedelta(days=7)).isoformat()
    with db_factory() as con:
        rules = con.execute(
            """SELECT * FROM recurring_transactions
            WHERE active=1 AND next_run_date<=? ORDER BY id""", (today_string,)
        ).fetchall()
        for rule in rules:
            next_run = rule["next_run_date"]
            occurrences = 0
            while next_run <= today_string and (not rule["end_date"] or next_run <= rule["end_date"]):
                con.execute(
                    """INSERT INTO budget_transactions
                    (kind,title,category,amount_cents,transaction_date,payment_method,
                     wallet_id,recurring_id,notes)
                    VALUES(?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(recurring_id,transaction_date)
                    WHERE recurring_id IS NOT NULL DO NOTHING""",
                    (
                        rule["kind"],rule["title"],rule["category"],rule["amount_cents"],
                        next_run,rule["payment_method"],rule["wallet_id"],rule["id"],
                        "Generated from recurring transaction"
                    )
                )
                _refresh_budget_notifications(con, next_run[:7])
                _insert_notification(
                    con, "recurring", "Recurring transaction generated",
                    f"{rule['title']} was added to your ledger.",
                    f"recurring-generated:{rule['id']}:{next_run}",
                    "recurring",rule["id"]
                )
                next_run = _next_recurring_date(next_run,rule)
                occurrences += 1
                if occurrences > 10000:
                    raise FinanceError("Recurring schedule has too many overdue entries to process at once.")
            is_active = 0 if rule["end_date"] and next_run > rule["end_date"] else rule["active"]
            con.execute(
                "UPDATE recurring_transactions SET next_run_date=?,active=? WHERE id=?",
                (next_run,is_active,rule["id"])
            )
        upcoming = con.execute(
            """SELECT id,title,next_run_date FROM recurring_transactions
            WHERE active=1 AND next_run_date>? AND next_run_date<=?""",
            (today_string,upcoming_end)
        ).fetchall()
        for row in upcoming:
            _insert_notification(
                con, "recurring", "Upcoming recurring transaction",
                f"{row['title']} is scheduled for {row['next_run_date']}.",
                f"recurring-upcoming:{row['id']}:{row['next_run_date']}",
                "recurring",row["id"]
            )

