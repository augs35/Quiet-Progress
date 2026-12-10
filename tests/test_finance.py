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
            amount = con.execute(
                "SELECT amount_cents FROM budget_transactions WHERE title='Legacy expense'"
            ).fetchone()[0]
            self.assertEqual(amount, 12345)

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
