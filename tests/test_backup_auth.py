from io import BytesIO
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app


class BackupAndAuthTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_database = app.DB
        app.DB = Path(self.temp_dir.name) / "tracker.db"
        app.init_db()
        self.client = app.app.test_client()

    def tearDown(self):
        app.DB = self.previous_database
        self.temp_dir.cleanup()

    def test_backup_download_restores_the_complete_database(self):
        backup = self.client.get("/api/backup")
        self.assertEqual(backup.status_code, 200)
        self.assertIn(".db", backup.headers["Content-Disposition"])
        backup_data = backup.data
        backup.close()
        original_count = len(self.client.get("/api/tasks").json["tasks"])
        self.client.post("/api/tasks", json={"title": "Only in current database"})

        restored = self.client.post(
            "/api/restore",
            data={"backup_file": (BytesIO(backup_data), "quiet-progress.db")},
            content_type="multipart/form-data",
        )
        self.assertEqual(restored.status_code, 200, restored.json)
        self.assertEqual(len(self.client.get("/api/tasks").json["tasks"]), original_count)
        with app.db() as con:
            self.assertFalse(con.execute(
                "SELECT 1 FROM tasks WHERE title='Only in current database'"
            ).fetchone())
            tables = {
                row["name"] for row in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        self.assertIn("task_activity", tables)
        self.assertIn("wallets", tables)

    def test_invalid_backup_does_not_replace_current_database(self):
        self.client.post("/api/tasks", json={"title": "Keep this task"})
        invalid = self.client.post(
            "/api/restore",
            data={"backup_file": (BytesIO(b"not a sqlite database"), "bad.db")},
            content_type="multipart/form-data",
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("Keep this task", [
            task["title"] for task in self.client.get("/api/tasks").json["tasks"]
        ])
        wrong_extension = self.client.post(
            "/api/restore",
            data={"backup_file": (BytesIO(b"ignored"), "backup.txt")},
            content_type="multipart/form-data",
        )
        self.assertEqual(wrong_extension.status_code, 400)

    def test_render_password_protects_pages_apis_and_mutations_require_csrf(self):
        password = "a-private-owner-password"
        with patch.object(app, "APP_PASSWORD", password):
            protected = self.client.get("/")
            self.assertEqual(protected.status_code, 302)
            self.assertIn("/login", protected.headers["Location"])
            self.assertEqual(self.client.get("/api/data").status_code, 401)

            login_page = self.client.get("/login")
            token = re.search(
                r'name="csrf_token" value="([^"]+)"', login_page.get_data(as_text=True)
            ).group(1)
            logged_in = self.client.post(
                "/login",
                data={"password": password, "csrf_token": token, "next": "/"},
            )
            self.assertEqual(logged_in.status_code, 302)
            page = self.client.get("/")
            token = re.search(
                r'<meta name="csrf-token" content="([^"]+)"',
                page.get_data(as_text=True),
            ).group(1)

            rejected = self.client.post("/api/tasks", json={"title": "CSRF check"})
            self.assertEqual(rejected.status_code, 403)
            accepted = self.client.post(
                "/api/tasks", json={"title": "Authenticated task"},
                headers={"X-CSRF-Token": token},
            )
            self.assertEqual(accepted.status_code, 201)
            logout = self.client.post("/logout", headers={"X-CSRF-Token": token})
            self.assertEqual(logout.status_code, 302)
            self.assertEqual(self.client.get("/api/data").status_code, 401)


if __name__ == "__main__":
    unittest.main()
