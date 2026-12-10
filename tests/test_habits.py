import datetime
import tempfile
import unittest
from pathlib import Path

import app
from habits import _streak_metrics


class HabitTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.previous_database = app.DB
        app.DB = Path(self.temp_dir.name) / "tracker.db"
        app.init_db()
        self.client = app.app.test_client()

    def tearDown(self):
        app.DB = self.previous_database
        self.temp_dir.cleanup()

    def create_habit(self, **overrides):
        payload = {
            "name": "Read",
            "description": "A little every day",
            "category": "Learning",
            "icon": "📚",
            "color": "#35f0d0",
            "schedule_type": "daily",
            "schedule_days": [],
            "schedule_frequency": 1,
        }
        payload.update(overrides)
        response = self.client.post("/api/habits", json=payload)
        self.assertEqual(response.status_code, 201, response.json)
        return response.json["id"]

    def test_schedule_streak_skips_weekdays_not_in_the_plan(self):
        schedule = {
            "schedule_type": "weekly",
            "schedule_days": [0, 2, 4],
            "schedule_frequency": 3,
        }
        completed = {
            datetime.date(2026, 12, 4),
            datetime.date(2026, 12, 7),
            datetime.date(2026, 12, 9),
        }
        current, longest, unit = _streak_metrics(
            schedule, completed, datetime.date(2026, 12, 3), datetime.date(2026, 12, 10)
        )
        self.assertEqual((current, longest, unit), (3, 3, "sessions"))
        broken, best, _ = _streak_metrics(
            schedule,
            {datetime.date(2026, 12, 4), datetime.date(2026, 12, 9)},
            datetime.date(2026, 12, 3),
            datetime.date(2026, 12, 10),
        )
        self.assertEqual((broken, best), (1, 1))

    def test_scheduled_checkins_are_unique_and_archiving_preserves_history(self):
        habit_id = self.create_habit(
            schedule_type="weekly", schedule_days=[0], schedule_frequency=1
        )
        today = datetime.date.today()
        first_monday = today + datetime.timedelta(days=(0-today.weekday()) % 7)
        month = first_monday.strftime("%Y-%m")
        allowed = self.client.post(
            "/api/check",
            json={
                "habit_id": habit_id,
                "day": first_monday.day,
                "month": month,
                "done": True,
            },
        )
        self.assertEqual(allowed.status_code, 200, allowed.json)
        repeated = self.client.post(
            "/api/check",
            json={
                "habit_id": habit_id,
                "day": first_monday.day,
                "month": month,
                "done": True,
            },
        )
        self.assertEqual(repeated.status_code, 200)

        unscheduled_day = first_monday + datetime.timedelta(days=1)
        if unscheduled_day.month == first_monday.month:
            rejected = self.client.post(
                "/api/check",
                json={
                    "habit_id": habit_id,
                    "day": unscheduled_day.day,
                    "month": month,
                    "done": True,
                },
            )
            self.assertEqual(rejected.status_code, 400)

        with app.db() as con:
            self.assertEqual(
                con.execute(
                    "SELECT COUNT(*) FROM checks WHERE habit_id=? AND month=? AND day=?",
                    (habit_id, month, first_monday.day),
                ).fetchone()[0],
                1,
            )
        archived = self.client.post(f"/api/habits/{habit_id}/archive", json={})
        self.assertEqual(archived.status_code, 200)
        restored_payload = self.client.get(f"/api/habits/{habit_id}/history?month={month}")
        self.assertEqual(restored_payload.status_code, 200)
        self.assertTrue(any(item["done"] for item in restored_payload.json["checkins"]))
        self.assertNotIn(habit_id, [item["id"] for item in self.client.get(
            f"/api/habits/dashboard?month={month}"
        ).json["habits"]])
        self.assertEqual(self.client.post(f"/api/habits/{habit_id}/restore", json={}).status_code, 200)

    def test_habit_milestone_is_reported_when_checkin_reaches_target(self):
        habit_id = self.create_habit()
        milestone = self.client.post(
            f"/api/habits/{habit_id}/milestones",
            json={"milestone_type": "completions", "target": 1},
        )
        self.assertEqual(milestone.status_code, 201)
        today = datetime.date.today()
        result = self.client.post(
            "/api/check",
            json={
                "habit_id": habit_id,
                "day": today.day,
                "month": today.strftime("%Y-%m"),
                "done": True,
            },
        )
        self.assertEqual(result.status_code, 200)
        self.assertEqual(len(result.json["milestones_achieved"]), 1)
        self.assertTrue(self.client.get(
            f"/api/habits/{habit_id}/milestones?month={today.strftime('%Y-%m')}"
        ).json[0]["is_achieved"])

    def test_flexible_weekly_goal_uses_weekly_quota_not_daily_denominator(self):
        habit_id = self.create_habit(
            schedule_type="weekly", schedule_days=[], schedule_frequency=3
        )
        today = datetime.date.today()
        response = self.client.post(
            "/api/check",
            json={
                "habit_id": habit_id,
                "day": today.day,
                "month": today.strftime("%Y-%m"),
                "done": True,
            },
        )
        self.assertEqual(response.status_code, 200, response.json)
        dashboard = self.client.get(
            f"/api/habits/dashboard?month={today.strftime('%Y-%m')}"
        ).json
        habit = next(item for item in dashboard["habits"] if item["id"] == habit_id)
        self.assertEqual(habit["weekly_stats"]["scheduled"], 3)
        self.assertEqual(habit["weekly_stats"]["completed"], 1)
        self.assertEqual(habit["weekly_stats"]["pending"], 2)
        self.assertEqual(habit["weekly_stats"]["missed"], 0)

    def test_dashboard_returns_six_month_completion_trend(self):
        today = datetime.date.today()
        dashboard = self.client.get(
            f"/api/habits/dashboard?month={today.strftime('%Y-%m')}"
        ).json
        trend = dashboard["habit_analytics"]["monthly_trend"]
        expected_months = []
        for offset in range(-5, 1):
            month_index = today.year * 12 + today.month - 1 + offset
            expected_months.append(
                f"{month_index // 12:04d}-{month_index % 12 + 1:02d}"
            )
        self.assertEqual([item["month"] for item in trend], expected_months)
        for item in trend:
            self.assertGreaterEqual(item["scheduled"], item["completed"])
            self.assertEqual(
                item["rate"],
                round(item["completed"] * 100 / item["scheduled"])
                if item["scheduled"] else 0,
            )


if __name__ == "__main__":
    unittest.main()
