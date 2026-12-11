import datetime
import sqlite3
import tempfile
import unittest
from pathlib import Path

import app


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_database = app.DB
        app.DB = Path(self.temp_dir.name) / "tracker.db"
        app.init_db()
        with app.db() as con:
            con.execute("DELETE FROM tasks")
        self.client = app.app.test_client()

    def tearDown(self):
        app.DB = self.previous_database
        self.temp_dir.cleanup()

    def create_task(self, **overrides):
        payload = {
            "title": "Prepare report",
            "category": "Work",
            "priority": "Medium",
            "status": "Not Started",
        }
        payload.update(overrides)
        response = self.client.post("/api/tasks", json=payload)
        self.assertEqual(response.status_code, 201, response.json)
        return response.json["id"]

    def test_existing_task_schema_migrates_without_changing_records_or_ids(self):
        legacy_path = Path(self.temp_dir.name) / "legacy.db"
        previous = app.DB
        app.DB = legacy_path
        con = sqlite3.connect(legacy_path)
        try:
            con.execute("""CREATE TABLE tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,title TEXT NOT NULL,
                category TEXT DEFAULT 'Personal',due_date TEXT,
                status TEXT DEFAULT 'Not Started',notes TEXT DEFAULT '')""")
            con.execute(
                "INSERT INTO tasks(id,title,category,due_date,status,notes) VALUES(77,?,?,?,?,?)",
                ("Legacy task", "Projects", "2026-12-20", "In Progress", "Keep this note"),
            )
            con.commit()
        finally:
            con.close()
        app.init_db()
        migrated = self.client.get("/api/tasks/77")
        self.assertEqual(migrated.status_code, 200)
        self.assertEqual(migrated.json["title"], "Legacy task")
        self.assertEqual(migrated.json["notes"], "Keep this note")
        self.assertEqual(migrated.json["priority"], "Medium")
        self.assertEqual(migrated.json["id"], 77)
        self.assertIsNone(migrated.json["created_at"])
        self.assertIsNone(migrated.json["updated_at"])
        self.assertEqual(migrated.json["related_tracker"], "")
        self.assertIsNone(migrated.json["related_id"])
        app.DB = previous

    def test_completion_reopen_cancel_and_overdue_statistics(self):
        yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
        task_id = self.create_task(title="Overdue work", due_date=yesterday, priority="Urgent")
        cancelled_id = self.create_task(title="Cancelled work", due_date=yesterday, status="Cancelled")
        self.client.patch(f"/api/tasks/{task_id}", json={"status": "Completed"})
        completed = self.client.get(f"/api/tasks/{task_id}").json
        self.assertTrue(completed["completed_at"])
        completed_dashboard = self.client.get("/api/tasks/dashboard").json["task_analytics"]
        self.assertEqual(completed_dashboard["completed"], 1)
        self.assertEqual(completed_dashboard["overdue"], 0)
        self.client.patch(f"/api/tasks/{task_id}", json={"status": "Not Started"})
        reopened = self.client.get(f"/api/tasks/{task_id}").json
        self.assertIsNone(reopened["completed_at"])
        dashboard = self.client.get("/api/tasks/dashboard").json
        self.assertEqual(dashboard["task_analytics"]["completed"], 0)
        self.assertEqual(dashboard["task_analytics"]["cancelled"], 1)
        self.assertEqual(dashboard["task_analytics"]["overdue"], 1)
        self.assertNotEqual(task_id, cancelled_id)
        self.assertEqual(
            self.client.patch("/api/tasks/9999", json={"status": "Completed"}).status_code,
            404,
        )
        self.assertEqual(
            self.client.patch(f"/api/tasks/{task_id}", json={"status": "Unknown"}).status_code,
            400,
        )

    def test_subtasks_duplicate_archive_and_restore(self):
        task_id = self.create_task()
        created = self.client.post(
            f"/api/tasks/{task_id}/subtasks", json={"title": "Write introduction"}
        )
        self.assertEqual(created.status_code, 201)
        subtask_id = created.json["id"]
        self.assertEqual(
            self.client.patch(
                f"/api/tasks/{task_id}/subtasks/{subtask_id}",
                json={"is_completed": True, "title": "Draft introduction"},
            ).status_code,
            200,
        )
        detail = self.client.get(f"/api/tasks/{task_id}").json
        self.assertEqual(detail["subtask_completed"], 1)
        self.assertTrue(any(item["event"] == "Subtask updated" for item in detail["activity"]))
        duplicate = self.client.post(f"/api/tasks/{task_id}/duplicate", json={})
        self.assertEqual(duplicate.status_code, 201)
        duplicate_task = self.client.get(f"/api/tasks/{duplicate.json['id']}").json
        self.assertEqual(duplicate_task["status"], "Not Started")
        self.assertEqual(duplicate_task["subtask_total"], 1)
        self.assertEqual(self.client.post(f"/api/tasks/{task_id}/archive", json={}).status_code, 200)
        self.assertTrue(self.client.get("/api/tasks").json["archived_tasks"])
        self.assertEqual(self.client.post(f"/api/tasks/{task_id}/restore", json={}).status_code, 200)
        self.assertFalse(self.client.get(f"/api/tasks/{task_id}").json["archived"])

    def test_tracker_reference_is_validated_preserved_and_copied_on_duplicate(self):
        with app.db() as con:
            cursor = con.execute(
                "INSERT INTO savings_goals(name,target_cents) VALUES('Emergency fund',10000)"
            )
            goal_id = cursor.lastrowid
        task_id = self.create_task(
            related_tracker="savings_goal", related_id=goal_id
        )
        task = self.client.get(f"/api/tasks/{task_id}").json
        self.assertEqual(
            (task["related_tracker"], task["related_id"]),
            ("savings_goal", goal_id),
        )
        self.assertIn(
            {"id": goal_id, "name": "Emergency fund"},
            self.client.get("/api/tasks/dashboard").json["task_related_records"]["savings_goal"],
        )
        combined_data = self.client.get("/api/data").json
        self.assertIn("habit_related_records", combined_data)
        self.assertIn("task_related_records", combined_data)
        self.assertEqual(
            self.client.patch(f"/api/tasks/{task_id}", json={"status": "In Progress"}).status_code,
            200,
        )
        duplicate = self.client.post(f"/api/tasks/{task_id}/duplicate", json={})
        duplicate_task = self.client.get(f"/api/tasks/{duplicate.json['id']}").json
        self.assertEqual(duplicate_task["related_id"], goal_id)
        invalid = self.client.post(
            "/api/tasks",
            json={
                "title": "Bad reference",
                "related_tracker": "habit",
                "related_id": 99999,
            },
        )
        self.assertEqual(invalid.status_code, 400)

    def test_recurring_completion_generates_a_single_next_instance(self):
        today = datetime.date.today().isoformat()
        task_id = self.create_task(
            title="Daily review",
            due_date=today,
            recurrence={
                "type": "daily",
                "interval": 1,
                "start_date": today,
                "active": True,
            },
        )
        self.client.patch(f"/api/tasks/{task_id}", json={"status": "Completed"})
        self.client.patch(f"/api/tasks/{task_id}", json={"status": "Completed"})
        tasks = self.client.get("/api/tasks").json["tasks"]
        self.assertEqual(len(tasks), 2)
        history = self.client.get(f"/api/tasks/{task_id}/recurrence").json
        self.assertEqual(len(history["instances"]), 2)
        next_task = next(task for task in tasks if task["id"] != task_id)
        self.assertEqual(next_task["due_date"], (datetime.date.today() + datetime.timedelta(days=1)).isoformat())
        self.assertEqual(next_task["status"], "Not Started")
        self.client.patch(f"/api/tasks/{next_task['id']}", json={"status": "Completed"})
        self.assertEqual(len(self.client.get("/api/tasks").json["tasks"]), 3)


if __name__ == "__main__":
    unittest.main()
