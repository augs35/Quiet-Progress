import datetime
import sqlite3
import tempfile
import unittest
from pathlib import Path

import app


class FinanceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temp_dir.name) / "tracker.db"
        self.previous_database = app.DB
        self._create_legacy_database()
        app.DB = self.database_path
        app.init_db()
        self.client = app.app.test_client()

    def tearDown(self):
        app.DB = self.previous_database
        self.temp_dir.cleanup()

    def _create_legacy_database(self):
        con = sqlite3.connect(self.database_path)
        try:
            con.executescript("""
                CREATE TABLE habits(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    sort_order INTEGER DEFAULT 0
                );
                CREATE TABLE checks(
                    habit_id INTEGER NOT NULL,
                    day INTEGER NOT NULL,
                    month TEXT NOT NULL,
                    done INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(habit_id, day, month)
                );
                CREATE TABLE tasks(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    category TEXT DEFAULT 'Personal',
                    due_date TEXT,
                    status TEXT DEFAULT 'Not Started',
                    notes TEXT DEFAULT ''
                );
                CREATE TABLE budget_transactions(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'General',
                    amount REAL NOT NULL,
                    transaction_date TEXT NOT NULL
                );
                INSERT INTO habits(name, sort_order) VALUES('Existing habit', 1);
                INSERT INTO checks(habit_id, day, month, done)
                    VALUES(1, 2, '2025-02', 1);
                INSERT INTO tasks(title, category, status)
                    VALUES('Existing task', 'Work', 'In Progress');
                INSERT INTO budget_transactions(kind, title, category, amount, transaction_date)
                    VALUES('expense', 'Legacy expense', 'Food', 123.45, '2025-02-02');
            """)
        finally:
            con.close()

    def test_migration_preserves_existing_records_and_converts_to_cents(self):
        with app.db() as con:
            self.assertEqual(con.execute("SELECT COUNT(*) FROM habits").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM checks").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 1)
            transaction = con.execute(
                "SELECT amount_cents,related_tracker,related_reference FROM budget_transactions WHERE title='Legacy expense'"
            ).fetchone()
            self.assertEqual(transaction["amount_cents"], 12345)
            self.assertEqual(transaction["related_tracker"], "")
            self.assertEqual(transaction["related_reference"], "")

    def test_transaction_references_persist_on_create_and_edit(self):
        created = self.client.post(
            "/api/budget/transactions",
            json={
                "kind": "expense",
                "title": "Savings contribution",
                "amount": "12.50",
                "transaction_date": "2025-02-10",
                "related_tracker": "savings",
                "related_reference": "Emergency fund",
            },
        )
        self.assertEqual(created.status_code, 201)
        transaction_id = created.json["id"]
        fetched = self.client.get(f"/api/finance/transactions/{transaction_id}")
        self.assertEqual(fetched.json["related_tracker"], "savings")
        self.assertEqual(fetched.json["related_reference"], "Emergency fund")

        updated = self.client.patch(
            f"/api/finance/transactions/{transaction_id}",
            json={"related_tracker": "debt", "related_reference": "Loan 1"},
        )
        self.assertEqual(updated.status_code, 200)
        fetched = self.client.get(f"/api/finance/transactions/{transaction_id}")
        self.assertEqual(fetched.json["related_tracker"], "debt")
        self.assertEqual(fetched.json["related_reference"], "Loan 1")

    def test_transaction_rejects_invalid_amount_date_and_reference(self):
        base = {
            "kind": "expense",
            "title": "Invalid transaction",
            "amount": "1.001",
            "transaction_date": "2025-02-10",
        }
        self.assertEqual(
            self.client.post("/api/budget/transactions", json=base).status_code, 400
        )
        base["amount"] = "1.00"
        base["transaction_date"] = "2025-02-30"
        self.assertEqual(
            self.client.post("/api/budget/transactions", json=base).status_code, 400
        )
        base["transaction_date"] = "2025-02-10"
        base["related_tracker"] = "fitness"
        base["related_reference"] = "Workout"
        self.assertEqual(
            self.client.post("/api/budget/transactions", json=base).status_code, 400
        )

    def test_reports_exclude_wallet_transfers_and_savings_entries(self):
        first_wallet = self.client.post(
            "/api/finance/wallets",
            json={"name": "Primary", "opening_balance": "100.00"},
        ).json["id"]
        second_wallet = self.client.post(
            "/api/finance/wallets",
            json={"name": "Reserve", "opening_balance": "0"},
        ).json["id"]
        goal = self.client.post(
            "/api/finance/savings/goals",
            json={"name": "Emergency fund", "target_amount": "50"},
        ).json["id"]
        self.assertEqual(
            self.client.post(
                f"/api/finance/savings/goals/{goal}/entries",
                json={
                    "kind": "contribution",
                    "amount": "25",
                    "entry_date": "2025-02-10",
                    "wallet_id": first_wallet,
                },
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                "/api/finance/wallet-transfers",
                json={
                    "from_wallet_id": first_wallet,
                    "to_wallet_id": second_wallet,
                    "amount": "10",
                    "transfer_date": "2025-02-10",
                },
            ).status_code,
            201,
        )
        for kind, title, amount in (
            ("income", "Pay", "100"),
            ("expense", "Groceries", "20"),
        ):
            response = self.client.post(
                "/api/budget/transactions",
                json={
                    "kind": kind,
                    "title": title,
                    "amount": amount,
                    "transaction_date": "2025-02-10",
                },
            )
            self.assertEqual(response.status_code, 201)

        report = self.client.post(
            "/api/finance/reports",
            json={"start": "2025-01-01", "end": "2025-12-31"},
        )
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.json["income_cents"], 10000)
        self.assertEqual(report.json["expense_cents"], 14345)
        self.assertEqual(report.json["net_cents"], -4345)
        self.assertEqual(report.json["transaction_count"], 3)
        monthly = self.client.get("/api/finance/summary?month=2025-02")
        self.assertEqual(monthly.status_code, 200)
        self.assertEqual(monthly.json["income_cents"], 10000)
        self.assertEqual(monthly.json["expense_cents"], 14345)

    def test_deleting_savings_entry_reconciles_wallet_balance(self):
        wallet = self.client.post(
            "/api/finance/wallets",
            json={"name": "Daily", "opening_balance": "100.00"},
        )
        self.assertEqual(wallet.status_code, 201)
        wallet_id = wallet.json["id"]
        goal = self.client.post(
            "/api/finance/savings/goals",
            json={"name": "Emergency fund", "target_amount": "50.00"},
        )
        goal_id = goal.json["id"]
        entry = self.client.post(
            f"/api/finance/savings/goals/{goal_id}/entries",
            json={
                "kind": "contribution",
                "amount": "25.00",
                "entry_date": "2025-02-03",
                "wallet_id": wallet_id,
            },
        )
        self.assertEqual(entry.status_code, 201)
        wallet_after_contribution = next(
            item for item in self.client.get("/api/finance/wallets").json
            if item["id"] == wallet_id
        )
        self.assertEqual(wallet_after_contribution["balance_cents"], 7500)

        deleted = self.client.delete(
            f"/api/finance/savings/entries/{entry.json['id']}"
        )
        self.assertEqual(deleted.status_code, 200)
        wallet_after_delete = next(
            item for item in self.client.get("/api/finance/wallets").json
            if item["id"] == wallet_id
        )
        self.assertEqual(wallet_after_delete["balance_cents"], 10000)

    def test_due_recurring_transaction_is_created_only_once(self):
        today = datetime.date.today().isoformat()
        response = self.client.post(
            "/api/finance/recurring",
            json={
                "kind": "expense",
                "title": "Monthly bill",
                "category": "Bills and Utilities",
                "amount": "12.50",
                "payment_method": "Cash",
                "frequency": "monthly",
                "start_date": today,
            },
        )
        self.assertEqual(response.status_code, 201)
        month = today[:7]

        def count_generated():
            return self.client.get(
                f"/api/finance/transactions?month={month}"
            ).json

        first = count_generated()
        self.client.get("/api/finance/recurring")
        second = count_generated()
        self.assertEqual(len(first), 1)
        self.assertEqual(len(second), 1)
        self.assertEqual(first[0]["amount_cents"], 1250)


if __name__ == "__main__":
    unittest.main()
