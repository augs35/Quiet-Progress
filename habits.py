import calendar
import json
import re
import sqlite3
from datetime import date, datetime, timedelta

from flask import Blueprint, jsonify, request


CATEGORIES = (
    "Health", "Fitness", "Productivity", "Learning", "Personal",
    "Lifestyle", "Mental Wellness", "Other",
)
DEFAULT_COLOR = "#35f0d0"
COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{6}$")
TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


class HabitError(ValueError):
    pass


def init_habits_db(db_factory):
    with db_factory() as con:
        columns = {row["name"] for row in con.execute("PRAGMA table_info(habits)")}
        additions = {
            "description": "TEXT NOT NULL DEFAULT ''",
            "category": "TEXT NOT NULL DEFAULT 'Personal'",
            "icon": "TEXT NOT NULL DEFAULT '✦'",
            "color": f"TEXT NOT NULL DEFAULT '{DEFAULT_COLOR}'",
            "schedule_type": "TEXT NOT NULL DEFAULT 'daily'",
            "schedule_days": "TEXT NOT NULL DEFAULT '[]'",
            "schedule_frequency": "INTEGER NOT NULL DEFAULT 1",
            "reminder_enabled": "INTEGER NOT NULL DEFAULT 0",
            "reminder_time": "TEXT NOT NULL DEFAULT '09:00'",
            "reminder_days": "TEXT NOT NULL DEFAULT '[]'",
            "reminder_message": "TEXT NOT NULL DEFAULT ''",
            "archived": "INTEGER NOT NULL DEFAULT 0",
            "start_date": "TEXT",
            "related_tracker": "TEXT NOT NULL DEFAULT ''",
            "related_id": "INTEGER",
        }
        for column, declaration in additions.items():
            if column not in columns:
                con.execute(f"ALTER TABLE habits ADD COLUMN {column} {declaration}")

        today = date.today().isoformat()
        for row in con.execute("SELECT id FROM habits WHERE start_date IS NULL"):
            first = con.execute(
                "SELECT month,day FROM checks WHERE habit_id=? ORDER BY month,day LIMIT 1",
                (row["id"],),
            ).fetchone()
            start_date = today
            if first:
                try:
                    start_date = date.fromisoformat(
                        f"{first['month']}-{int(first['day']):02d}"
                    ).isoformat()
                except ValueError:
                    pass
            con.execute(
                "UPDATE habits SET start_date=? WHERE id=?",
                (start_date, row["id"]),
            )

        con.execute(
            """CREATE TABLE IF NOT EXISTS habit_milestones (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                habit_id INTEGER NOT NULL REFERENCES habits(id),
                milestone_type TEXT NOT NULL CHECK(
                    milestone_type IN ('completions','streak','monthly_rate')
                ),
                target INTEGER NOT NULL CHECK(target > 0),
                achieved_at TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        con.execute(
            "CREATE INDEX IF NOT EXISTS idx_checks_habit_month_day ON checks(habit_id,month,day)"
        )
        con.execute(
            "CREATE INDEX IF NOT EXISTS idx_habits_archived_order ON habits(archived,sort_order,id)"
        )


def _json_list(value):
    try:
        result = json.loads(value or "[]")
    except (TypeError, json.JSONDecodeError):
        return []
    return result if isinstance(result, list) else []


def _month(value):
    if not isinstance(value, str):
        raise HabitError("Choose a valid month.")
    try:
        parsed = datetime.strptime(value, "%Y-%m")
    except ValueError as error:
        raise HabitError("Choose a valid month.") from error
    if parsed.strftime("%Y-%m") != value:
        raise HabitError("Choose a valid month.")
    return value


def _date_range(start, end):
    current = start
    while current <= end:
        yield current
        current += timedelta(days=1)


def _month_bounds(month):
    year, number = map(int, month.split("-"))
    return date(year, number, 1), date(year, number, calendar.monthrange(year, number)[1])


def _shift_month(month, offset):
    year, number = map(int, month.split("-"))
    absolute = year * 12 + number - 1 + offset
    return f"{absolute // 12:04d}-{absolute % 12 + 1:02d}"


def _normal_schedule(row):
    return {
        "schedule_type": row["schedule_type"],
        "schedule_days": _json_list(row["schedule_days"]),
        "schedule_frequency": row["schedule_frequency"],
    }


def _scheduled_date(habit, day):
    schedule_type = habit["schedule_type"]
    days = habit["schedule_days"]
    if schedule_type == "daily":
        return True
    if schedule_type == "weekly":
        if days:
            return day.weekday() in days
        return True
    if schedule_type == "monthly":
        if days:
            scheduled = {min(value, calendar.monthrange(day.year, day.month)[1]) for value in days}
            return day.day in scheduled
        return True
    return False


def _quota_for_week(frequency, start, end):
    days = max(0, (end - start).days + 1)
    return frequency if days else 0


def _quota_for_month(frequency, start, end):
    days_in_month = calendar.monthrange(start.year, start.month)[1]
    days = max(0, (end - start).days + 1)
    return frequency if days and days_in_month else 0


def _intervals_for_quota(schedule_type, frequency, start, end):
    if start > end:
        return []
    intervals = []
    if schedule_type == "weekly":
        current = start - timedelta(days=start.weekday())
        while current <= end:
            last = current + timedelta(days=6)
            overlap_start, overlap_end = max(start, current), min(end, last)
            intervals.append((
                current, last,
                _quota_for_week(frequency, overlap_start, overlap_end),
            ))
            current += timedelta(days=7)
    else:
        current = date(start.year, start.month, 1)
        while current <= end:
            last = date(
                current.year, current.month,
                calendar.monthrange(current.year, current.month)[1],
            )
            overlap_start, overlap_end = max(start, current), min(end, last)
            intervals.append((
                current, last,
                _quota_for_month(frequency, overlap_start, overlap_end),
            ))
            current = date(current.year + (current.month == 12), current.month % 12 + 1, 1)
    return intervals


def _period_totals(habit, completed_dates, start, end):
    if start > end:
        return {"scheduled": 0, "completed": 0, "pending": 0, "missed": 0, "rate": 0}
    schedule_type, days = habit["schedule_type"], habit["schedule_days"]
    frequency = habit["schedule_frequency"]
    scheduled = completed = pending = 0
    if schedule_type == "daily" or (schedule_type == "weekly" and days) or (
        schedule_type == "monthly" and days
    ):
        events = [day for day in _date_range(start, end) if _scheduled_date(habit, day)]
        scheduled = len(events)
        completed = sum(day in completed_dates for day in events)
        today = date.today()
        if today in events and today not in completed_dates and start <= today <= end:
            pending = 1
    else:
        intervals = _intervals_for_quota(schedule_type, frequency, start, end)
        scheduled = sum(required for _, _, required in intervals)
        interval_results = []
        for period_start, period_end, required in intervals:
            overlap_start, overlap_end = max(start, period_start), min(end, period_end)
            actual = sum(
                overlap_start <= day <= overlap_end for day in completed_dates
            )
            eligible = min(required, actual)
            completed += eligible
            interval_results.append((period_start, period_end, required, eligible))
        today = date.today()
        current_start = today - timedelta(days=today.weekday()) if schedule_type == "weekly" else date(today.year, today.month, 1)
        for period_start, period_end, required, eligible in interval_results:
            if period_start == current_start and start <= today <= end:
                pending = max(0, required - eligible)
                break
    missed = max(0, scheduled - completed - pending)
    return {
        "scheduled": scheduled,
        "completed": completed,
        "pending": pending,
        "missed": missed,
        "rate": round(completed * 100 / scheduled) if scheduled else 0,
    }


def _scheduled_events(habit, start, end):
    if start > end:
        return []
    schedule_type, days = habit["schedule_type"], habit["schedule_days"]
    if schedule_type == "daily" or (schedule_type == "weekly" and days) or (
        schedule_type == "monthly" and days
    ):
        return [day for day in _date_range(start, end) if _scheduled_date(habit, day)]
    return []


def _streak_metrics(habit, completed_dates, start, today):
    schedule_type, days = habit["schedule_type"], habit["schedule_days"]
    frequency = habit["schedule_frequency"]
    if schedule_type != "daily" and not days:
        intervals = _intervals_for_quota(schedule_type, frequency, start, today)
        results = []
        for period_start, period_end, required in intervals:
            actual = sum(period_start <= day <= min(period_end, today) for day in completed_dates)
            results.append((required, min(required, actual)))
        longest = current = run = 0
        for required, completed in results:
            if required and completed >= required:
                run += 1
                longest = max(longest, run)
            else:
                run = 0
        current_index = len(results) - 1
        if current_index >= 0 and results[current_index][1] < results[current_index][0]:
            current_index -= 1
        while current_index >= 0:
            required, completed = results[current_index]
            if not required or completed < required:
                break
            current += 1
            current_index -= 1
        unit = "weeks" if schedule_type == "weekly" else "months"
        return current, longest, unit

    events = _scheduled_events(habit, start, today)
    longest = run = 0
    for event_day in events:
        if event_day in completed_dates:
            run += 1
            longest = max(longest, run)
        elif event_day != today:
            run = 0
    current = 0
    for event_day in reversed(events):
        if event_day == today and event_day not in completed_dates:
            continue
        if event_day not in completed_dates:
            break
        current += 1
    unit = "days" if schedule_type == "daily" else "sessions"
    return current, longest, unit


def _next_scheduled_day(habit, completed_dates, today):
    if habit["schedule_type"] != "daily" and not habit["schedule_days"]:
        unit = "week" if habit["schedule_type"] == "weekly" else "month"
        return f"Flexible · {habit['schedule_frequency']} per {unit}"
    start = today if today not in completed_dates else today + timedelta(days=1)
    for offset in range(367):
        candidate = start + timedelta(days=offset)
        if _scheduled_date(habit, candidate):
            return candidate.isoformat()
    return "Not scheduled"


def _habit_metrics(row, completed_dates, month, today):
    habit = dict(row)
    habit.update(_normal_schedule(row))
    habit["reminder_days"] = _json_list(habit["reminder_days"])
    start_date = date.fromisoformat(habit["start_date"] or today.isoformat())
    month_start, month_end = _month_bounds(month)
    month_end = min(month_end, today)
    month_start = max(month_start, start_date)
    week_start = today - timedelta(days=today.weekday())
    weekly = _period_totals(habit, completed_dates, max(week_start, start_date), today)
    monthly = _period_totals(habit, completed_dates, month_start, month_end)
    lifetime = _period_totals(habit, completed_dates, start_date, today)
    current, longest, unit = _streak_metrics(habit, completed_dates, start_date, today)
    actual_dates = sorted(day for day in completed_dates if start_date <= day <= today)
    habit.update({
        "month_stats": monthly,
        "weekly_stats": weekly,
        "metrics": {
            "current_streak": current,
            "longest_streak": longest,
            "streak_unit": unit,
            "completed_total": len(actual_dates),
            "completion_rate": lifetime["rate"],
            "last_completed_date": actual_dates[-1].isoformat() if actual_dates else None,
            "next_scheduled_day": _next_scheduled_day(habit, completed_dates, today),
        },
        "scheduled_days": None,
        "flexible_schedule": habit["schedule_type"] != "daily" and not habit["schedule_days"],
        "milestones": [],
    })
    month_schedule_start, month_schedule_end = _month_bounds(month)
    if not habit["flexible_schedule"]:
        habit["scheduled_days"] = [
            day.day for day in _scheduled_events(
                habit, max(month_schedule_start, start_date), month_schedule_end
            )
        ]
    return habit


def _completed_dates(con, habit_id):
    dates = set()
    for row in con.execute(
        "SELECT month,day FROM checks WHERE habit_id=? AND done=1", (habit_id,)
    ):
        try:
            dates.add(date.fromisoformat(f"{row['month']}-{int(row['day']):02d}"))
        except ValueError:
            continue
    return dates


def _milestone_progress(milestone, metrics):
    kind, target = milestone["milestone_type"], milestone["target"]
    if kind == "completions":
        value = metrics["completed_total"]
        label = "completions"
    elif kind == "streak":
        value = metrics["longest_streak"]
        label = metrics["streak_unit"]
    else:
        value = metrics["month_rate"]
        label = "% this month"
    item = dict(milestone)
    item.update({
        "progress": min(100, round(value * 100 / target)) if target else 0,
        "current": value,
        "unit": label,
        "is_achieved": bool(item["achieved_at"]) or value >= target,
    })
    return item


def build_habit_payload(con, month):
    month = _month(month)
    today = date.today()
    month_start, last_day = _month_bounds(month)
    month_through = min(last_day, today)
    rows = con.execute(
        "SELECT * FROM habits WHERE archived=0 ORDER BY sort_order,id"
    ).fetchall()
    archived_rows = con.execute(
        "SELECT * FROM habits WHERE archived=1 ORDER BY sort_order,id"
    ).fetchall()
    all_habit_ids = [row["id"] for row in rows] + [row["id"] for row in archived_rows]
    completed_by_habit = {habit_id: set() for habit_id in all_habit_ids}
    if all_habit_ids:
        placeholders = ",".join("?" for _ in all_habit_ids)
        for check in con.execute(
            f"""SELECT habit_id,month,day FROM checks
            WHERE done=1 AND habit_id IN ({placeholders})""",
            all_habit_ids,
        ):
            try:
                completed_by_habit[check["habit_id"]].add(date.fromisoformat(
                    f"{check['month']}-{int(check['day']):02d}"
                ))
            except ValueError:
                continue

    active = [
        _habit_metrics(row, completed_by_habit[row["id"]], month, today)
        for row in rows
    ]
    archived = [
        _habit_metrics(row, completed_by_habit[row["id"]], month, today)
        for row in archived_rows
    ]
    checkin_counts = {
        row["habit_id"]: row["count"]
        for row in con.execute(
            "SELECT habit_id,COUNT(*) AS count FROM checks GROUP BY habit_id"
        )
    }
    for habit in active + archived:
        habit["history_record_count"] = checkin_counts.get(habit["id"], 0)
    checks = [
        dict(row) for row in con.execute(
            """SELECT c.habit_id,c.day,c.done FROM checks c
            JOIN habits h ON h.id=c.habit_id
            WHERE c.month=? AND h.archived=0""",
            (month,),
        )
    ]

    habit_ids = [item["id"] for item in active + archived]
    milestone_rows = []
    if habit_ids:
        placeholders = ",".join("?" for _ in habit_ids)
        milestone_rows = con.execute(
            f"SELECT * FROM habit_milestones WHERE habit_id IN ({placeholders}) ORDER BY id",
            habit_ids,
        ).fetchall()
    by_id = {item["id"]: item for item in active + archived}
    for milestone in milestone_rows:
        owner = by_id[milestone["habit_id"]]
        metrics = dict(owner["metrics"])
        metrics["month_rate"] = owner["month_stats"]["rate"]
        owner["milestones"].append(_milestone_progress(milestone, metrics))

    today_done = set()
    today_scheduled = []
    for habit in active:
        dates = completed_by_habit[habit["id"]]
        if today in dates and _scheduled_date(habit, today):
            today_done.add(habit["id"])
        if habit["schedule_type"] == "daily" or habit["schedule_days"]:
            if _scheduled_date(habit, today):
                today_scheduled.append(habit)
    flexible_done = [
        habit for habit in active
        if habit["flexible_schedule"] and today in completed_by_habit[habit["id"]]
    ]
    today_denominator = len(today_scheduled) + len(flexible_done)
    completed_today = len(today_done)

    monthly_scheduled = sum(item["month_stats"]["scheduled"] for item in active)
    monthly_completed = sum(item["month_stats"]["completed"] for item in active)
    monthly_pending = sum(item["month_stats"]["pending"] for item in active)
    monthly_rate = round(monthly_completed * 100 / monthly_scheduled) if monthly_scheduled else 0
    week_start = today - timedelta(days=today.weekday())
    weekly_stats = [
        _period_totals(
            item, completed_by_habit[item["id"]],
            max(week_start, date.fromisoformat(item["start_date"] or today.isoformat())),
            today,
        ) for item in active
    ]
    weekly_scheduled = sum(item["scheduled"] for item in weekly_stats)
    weekly_completed = sum(item["completed"] for item in weekly_stats)
    weekly_pending = sum(item["pending"] for item in weekly_stats)
    lifetime_stats = [
        _period_totals(
            item, completed_by_habit[item["id"]],
            date.fromisoformat(item["start_date"] or today.isoformat()), today,
        ) for item in active
    ]
    lifetime_scheduled = sum(item["scheduled"] for item in lifetime_stats)
    lifetime_completed = sum(item["completed"] for item in lifetime_stats)
    overall_rate = round(lifetime_completed * 100 / lifetime_scheduled) if lifetime_scheduled else 0

    day_stats = []
    trend = []
    for day_number in range(1, last_day.day + 1):
        day = date.fromisoformat(f"{month}-{day_number:02d}")
        scheduled_count = sum(
            bool(
                _scheduled_date(habit, day) and (
                    habit["schedule_type"] == "daily" or habit["schedule_days"]
                )
            ) for habit in active
        )
        completed_count = sum(
            day in completed_by_habit[habit["id"]] and _scheduled_date(habit, day)
            for habit in active
        )
        day_stats.append((day, scheduled_count, completed_count))
        trend.append({
            "date": day.isoformat(),
            "scheduled": scheduled_count,
            "completed": completed_count,
            "rate": round(completed_count * 100 / scheduled_count) if scheduled_count else 0,
        })
    eligible_days = [
        item for item in day_stats
        if item[0] <= today and item[1] > 0 and item[2] > 0
    ]
    best_day = max(
        eligible_days,
        key=lambda item: (item[2] / item[1], item[2], -item[0].day),
        default=None,
    )

    categories = {}
    for habit in active:
        key = habit["category"]
        bucket = categories.setdefault(key, {"scheduled": 0, "completed": 0})
        bucket["scheduled"] += habit["month_stats"]["scheduled"]
        bucket["completed"] += habit["month_stats"]["completed"]
    category_rates = [
        {
            "category": category,
            **values,
            "rate": round(values["completed"] * 100 / values["scheduled"]) if values["scheduled"] else 0,
        }
        for category, values in sorted(categories.items())
    ]

    by_week = {}
    for item in trend:
        day = date.fromisoformat(item["date"])
        week_start = day - timedelta(days=day.weekday())
        key = week_start.isoformat()
        bucket = by_week.setdefault(key, {"scheduled": 0, "completed": 0})
        if day <= today:
            bucket["scheduled"] += item["scheduled"]
            bucket["completed"] += item["completed"]
    weekly_trend = [
        {
            "label": date.fromisoformat(key).strftime("%b %d"),
            "week_start": key,
            "scheduled": values["scheduled"],
            "completed": values["completed"],
            "rate": round(values["completed"] * 100 / values["scheduled"]) if values["scheduled"] else 0,
        }
        for key, values in sorted(by_week.items())
    ]
    monthly_trend = []
    for offset in range(-5, 1):
        trend_month = _shift_month(month, offset)
        trend_start, trend_end = _month_bounds(trend_month)
        trend_end = min(trend_end, today)
        scheduled = completed = 0
        for habit in active:
            habit_start = date.fromisoformat(habit["start_date"] or today.isoformat())
            totals = _period_totals(
                habit,
                completed_by_habit[habit["id"]],
                max(trend_start, habit_start),
                trend_end,
            )
            scheduled += totals["scheduled"]
            completed += totals["completed"]
        monthly_trend.append({
            "month": trend_month,
            "label": date(trend_start.year, trend_start.month, 1).strftime("%b"),
            "scheduled": scheduled,
            "completed": completed,
            "rate": round(completed * 100 / scheduled) if scheduled else 0,
        })

    yearly_trend = []
    report_year = int(month[:4])
    for month_number in range(1, 13):
        trend_month = f"{report_year:04d}-{month_number:02d}"
        trend_start, trend_end = _month_bounds(trend_month)
        trend_end = min(trend_end, today)
        scheduled = completed = 0
        for habit in active:
            habit_start = date.fromisoformat(habit["start_date"] or today.isoformat())
            totals = _period_totals(
                habit,
                completed_by_habit[habit["id"]],
                max(trend_start, habit_start),
                trend_end,
            )
            scheduled += totals["scheduled"]
            completed += totals["completed"]
        yearly_trend.append({
            "month": trend_month,
            "label": date(report_year, month_number, 1).strftime("%b"),
            "scheduled": scheduled,
            "completed": completed,
            "rate": round(completed * 100 / scheduled) if scheduled else 0,
        })

    best_habit = max(
        (item for item in active if item["month_stats"]["scheduled"] and item["month_stats"]["completed"]),
        key=lambda item: (item["month_stats"]["rate"], item["month_stats"]["completed"], item["name"].lower()),
        default=None,
    )
    consistent_habit = max(
        (item for item in active if item["metrics"]["completed_total"]),
        key=lambda item: (item["metrics"]["completion_rate"], item["metrics"]["completed_total"]),
        default=None,
    )
    longest_habit = max(active, key=lambda item: item["metrics"]["longest_streak"], default=None)
    stats = {
        "active_habits": len(active),
        "completed_today": completed_today,
        "remaining_today": sum(
            habit["id"] not in today_done for habit in today_scheduled
        ),
        "today_scheduled": today_denominator,
        "today_rate": round(completed_today * 100 / today_denominator) if today_denominator else 0,
        "current_streak_total": sum(item["metrics"]["current_streak"] for item in active),
        "best_performing_habit": best_habit["name"] if best_habit else "—",
        "most_consistent_habit": consistent_habit["name"] if consistent_habit else "—",
        "longest_streak": longest_habit["metrics"]["longest_streak"] if longest_habit else 0,
        "longest_streak_habit": longest_habit["name"] if longest_habit else "—",
        "weekly_scheduled": weekly_scheduled,
        "weekly_completed": weekly_completed,
        "weekly_pending": weekly_pending,
        "weekly_missed": max(0, weekly_scheduled-weekly_completed-weekly_pending),
        "weekly_rate": round(weekly_completed*100/weekly_scheduled) if weekly_scheduled else 0,
        "monthly_scheduled": monthly_scheduled,
        "monthly_completed": monthly_completed,
        "monthly_pending": monthly_pending,
        "monthly_missed": max(0, monthly_scheduled-monthly_completed-monthly_pending),
        "monthly_rate": monthly_rate,
        "overall_rate": overall_rate,
        "best_day": {
            "date": best_day[0].isoformat(),
            "completed": best_day[2],
            "scheduled": best_day[1],
            "rate": round(best_day[2]*100/best_day[1]),
        } if best_day else None,
        "best_month_habit": best_habit["name"] if best_habit else "—",
        "month": month,
        "trend": trend,
        "weekly_trend": weekly_trend,
        "monthly_trend": monthly_trend,
        "yearly_trend": yearly_trend,
        "category_rates": category_rates,
        "heatmap": [
            {
                "date": day.isoformat(),
                "scheduled": expected,
                "completed": completed,
            }
            for day, expected, completed in day_stats
        ],
        "habit_comparison": [
            {
                "id": item["id"], "name": item["name"], "icon": item["icon"],
                "rate": item["month_stats"]["rate"],
                "current_streak": item["metrics"]["current_streak"],
                "longest_streak": item["metrics"]["longest_streak"],
                "streak_unit": item["metrics"]["streak_unit"],
            }
            for item in active
        ],
    }
    related_records = {
        "task": [
            dict(row) for row in con.execute(
                "SELECT id,title AS name FROM tasks ORDER BY title COLLATE NOCASE,id"
            )
        ],
        "savings_goal": [
            dict(row) for row in con.execute(
                "SELECT id,name FROM savings_goals ORDER BY name COLLATE NOCASE,id"
            )
        ],
    }
    return {
        "habits": active,
        "archived_habits": archived,
        "checks": checks,
        "habit_analytics": stats,
        "habit_related_records": related_records,
    }


def _payload():
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        raise HabitError("Invalid request data.")
    return value


def _text(payload, key, label, default="", maximum=500, required=False):
    value = payload.get(key, default)
    if not isinstance(value, str):
        raise HabitError(f"Enter a valid {label}.")
    value = value.strip()
    if required and not value:
        raise HabitError(f"Enter a {label}.")
    if len(value) > maximum:
        raise HabitError(f"{label.capitalize()} must be {maximum} characters or fewer.")
    return value


def _int_list(value, minimum, maximum, label):
    if not isinstance(value, list):
        raise HabitError(f"Choose valid {label}.")
    result = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or not minimum <= item <= maximum:
            raise HabitError(f"Choose valid {label}.")
        if item not in result:
            result.append(item)
    return sorted(result)


def _habit_fields(payload, existing=None):
    def previous(key, default):
        if existing is None:
            return default
        value = existing[key]
        if key in ("schedule_days", "reminder_days"):
            return _json_list(value)
        return value

    name = _text(payload, "name", "habit name", previous("name", ""), 80, True)
    description = _text(payload, "description", "description", previous("description", ""), 500)
    category = _text(payload, "category", "category", previous("category", "Personal"), 40, True)
    if category not in CATEGORIES:
        raise HabitError("Choose a valid habit category.")
    icon = _text(payload, "icon", "icon", previous("icon", "✦"), 12, True)
    color = _text(payload, "color", "color", previous("color", DEFAULT_COLOR), 7, True)
    if not COLOR_PATTERN.fullmatch(color):
        raise HabitError("Choose a valid habit color.")
    schedule_type = payload.get("schedule_type", previous("schedule_type", "daily"))
    if schedule_type not in ("daily", "weekly", "monthly"):
        raise HabitError("Choose a valid habit schedule.")
    schedule_days = payload.get("schedule_days", previous("schedule_days", []))
    schedule_days = _int_list(
        schedule_days,
        0 if schedule_type == "weekly" else 1,
        6 if schedule_type == "weekly" else 31,
        "scheduled days",
    ) if schedule_type != "daily" else []
    frequency = payload.get("schedule_frequency", previous("schedule_frequency", 1))
    maximum_frequency = 7 if schedule_type == "weekly" else 31
    if isinstance(frequency, bool) or not isinstance(frequency, int) or not 1 <= frequency <= maximum_frequency:
        raise HabitError("Choose a valid schedule frequency.")
    if schedule_type == "daily":
        frequency = 1
    if schedule_days:
        frequency = len(schedule_days)

    reminder_enabled = payload.get("reminder_enabled", previous("reminder_enabled", 0))
    if reminder_enabled not in (0, 1, False, True):
        raise HabitError("Choose a valid reminder setting.")
    reminder_time = _text(payload, "reminder_time", "reminder time", previous("reminder_time", "09:00"), 5)
    if not TIME_PATTERN.fullmatch(reminder_time):
        raise HabitError("Enter a reminder time in HH:MM format.")
    reminder_days = _int_list(
        payload.get("reminder_days", previous("reminder_days", [])), 0, 6, "reminder days"
    )
    reminder_message = _text(
        payload, "reminder_message", "reminder message",
        previous("reminder_message", ""), 120,
    )
    related_tracker = payload.get(
        "related_tracker", previous("related_tracker", "")
    )
    if related_tracker not in ("", "task", "savings_goal"):
        raise HabitError("Choose a valid related tracker.")
    related_id = payload.get("related_id", previous("related_id", None))
    if related_tracker == "":
        if related_id not in (None, ""):
            raise HabitError("Choose a related tracker before entering its record.")
        related_id = None
    elif not _valid_habit_id(related_id):
        raise HabitError("Choose a valid related record.")
    else:
        related_id = int(related_id)
    return {
        "name": name, "description": description, "category": category,
        "icon": icon, "color": color, "schedule_type": schedule_type,
        "schedule_days": json.dumps(schedule_days),
        "schedule_frequency": frequency,
        "reminder_enabled": int(bool(reminder_enabled)),
        "reminder_time": reminder_time,
        "reminder_days": json.dumps(reminder_days),
        "reminder_message": reminder_message,
        "related_tracker": related_tracker,
        "related_id": related_id,
    }


def _valid_habit_id(value):
    return not isinstance(value, bool) and str(value).isdigit() and int(value) > 0


def _check_milestone_values(con, habit_id, milestone_type, month=None):
    row = con.execute("SELECT * FROM habits WHERE id=?", (habit_id,)).fetchone()
    if row is None:
        return 0
    today = date.today()
    if milestone_type == "completions":
        return con.execute(
            "SELECT COUNT(*) FROM checks WHERE habit_id=? AND done=1",
            (habit_id,),
        ).fetchone()[0]
    if milestone_type == "streak":
        dates = _completed_dates(con, habit_id)
        current, longest, _ = _streak_metrics(
            {**dict(row), **_normal_schedule(row)}, dates,
            date.fromisoformat(row["start_date"] or today.isoformat()), today,
        )
        return longest
    if milestone_type == "monthly_rate":
        month = _month(month or today.strftime("%Y-%m"))
        start, end = _month_bounds(month)
        end = min(end, today)
        dates = _completed_dates(con, habit_id)
        habit = {**dict(row), **_normal_schedule(row)}
        return _period_totals(habit, dates, max(start, date.fromisoformat(row["start_date"] or today.isoformat())), end)["rate"]
    return 0


def create_habits_blueprint(db_factory):
    blueprint = Blueprint("habits", __name__)

    @blueprint.errorhandler(HabitError)
    def handle_habit_error(error):
        return jsonify(error=str(error)), 400

    @blueprint.get("/api/habits/dashboard")
    def habit_dashboard():
        month = _month(request.args.get("month", date.today().strftime("%Y-%m")))
        with db_factory() as con:
            payload = build_habit_payload(con, month)
        return jsonify(payload)

    @blueprint.post("/api/check")
    def check_habit():
        payload = _payload()
        habit_id = payload.get("habit_id")
        if not _valid_habit_id(habit_id):
            raise HabitError("Choose a valid habit.")
        month = _month(payload.get("month"))
        day = payload.get("day")
        if isinstance(day, bool) or not isinstance(day, int):
            raise HabitError("Choose a valid day.")
        try:
            check_date = date.fromisoformat(f"{month}-{day:02d}")
        except ValueError as error:
            raise HabitError("Choose a valid day.") from error
        done = payload.get("done")
        if done not in (True, False, 0, 1):
            raise HabitError("Choose a valid completion status.")
        with db_factory() as con:
            habit_row = con.execute(
                "SELECT * FROM habits WHERE id=? AND archived=0", (int(habit_id),)
            ).fetchone()
            if habit_row is None:
                return jsonify(error="Active habit not found."), 404
            if check_date < date.fromisoformat(habit_row["start_date"] or date.today().isoformat()):
                return jsonify(error="This habit did not exist on that date."), 400
            current = con.execute(
                "SELECT done FROM checks WHERE habit_id=? AND day=? AND month=?",
                (int(habit_id), day, month),
            ).fetchone()
            if done and not _scheduled_date(
                {**dict(habit_row), **_normal_schedule(habit_row)}, check_date
            ):
                return jsonify(error="This habit is not scheduled for that day."), 400
            if not done and current is None:
                return jsonify(ok=True, milestones_achieved=[]), 200
            con.execute(
                """INSERT INTO checks(habit_id,day,month,done) VALUES(?,?,?,?)
                ON CONFLICT(habit_id,day,month) DO UPDATE SET done=excluded.done""",
                (int(habit_id), day, month, int(bool(done))),
            )
            achieved = []
            if done:
                metrics_payload = build_habit_payload(con, month)
                item = next(
                    habit for habit in metrics_payload["habits"]
                    if habit["id"] == int(habit_id)
                )
                current_metrics = dict(item["metrics"])
                current_metrics["month_rate"] = item["month_stats"]["rate"]
                milestone_rows = con.execute(
                    "SELECT * FROM habit_milestones WHERE habit_id=? AND achieved_at IS NULL",
                    (int(habit_id),),
                ).fetchall()
                for milestone in milestone_rows:
                    progress = _milestone_progress(milestone, current_metrics)
                    if progress["current"] >= milestone["target"]:
                        con.execute(
                            "UPDATE habit_milestones SET achieved_at=CURRENT_TIMESTAMP WHERE id=?",
                            (milestone["id"],),
                        )
                        achieved.append({
                            "id": milestone["id"],
                            "milestone_type": milestone["milestone_type"],
                            "target": milestone["target"],
                        })
        return jsonify(ok=True, milestones_achieved=achieved)

    @blueprint.post("/api/habits")
    def create_habit():
        payload = _payload()
        fields = _habit_fields(payload)
        today = date.today().isoformat()
        with db_factory() as con:
            if con.execute(
                "SELECT 1 FROM habits WHERE name=? COLLATE NOCASE", (fields["name"],)
            ).fetchone():
                return jsonify(error="A habit with that name already exists."), 409
            if fields["related_tracker"]:
                table = "tasks" if fields["related_tracker"] == "task" else "savings_goals"
                if not con.execute(
                    f"SELECT 1 FROM {table} WHERE id=?", (fields["related_id"],)
                ).fetchone():
                    raise HabitError("The related record no longer exists.")
            order = con.execute(
                "SELECT COALESCE(MAX(sort_order),-1)+1 FROM habits WHERE archived=0"
            ).fetchone()[0]
            cursor = con.execute(
                """INSERT INTO habits
                (name,sort_order,description,category,icon,color,schedule_type,
                 schedule_days,schedule_frequency,reminder_enabled,reminder_time,
                 reminder_days,reminder_message,archived,start_date,related_tracker,related_id)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,0,?,?,?)""",
                (
                    fields["name"], order, fields["description"], fields["category"],
                    fields["icon"], fields["color"], fields["schedule_type"],
                    fields["schedule_days"], fields["schedule_frequency"],
                    fields["reminder_enabled"], fields["reminder_time"],
                    fields["reminder_days"], fields["reminder_message"], today,
                    fields["related_tracker"], fields["related_id"],
                ),
            )
        return jsonify(ok=True, id=cursor.lastrowid), 201

    @blueprint.patch("/api/habits/<int:habit_id>")
    def update_habit(habit_id):
        payload = _payload()
        with db_factory() as con:
            existing = con.execute(
                "SELECT * FROM habits WHERE id=? AND archived=0", (habit_id,)
            ).fetchone()
            if existing is None:
                return jsonify(error="Active habit not found."), 404
            fields = _habit_fields(payload, existing)
            duplicate = con.execute(
                "SELECT 1 FROM habits WHERE name=? COLLATE NOCASE AND id<>?",
                (fields["name"], habit_id),
            ).fetchone()
            if duplicate:
                return jsonify(error="A habit with that name already exists."), 409
            if fields["related_tracker"]:
                table = "tasks" if fields["related_tracker"] == "task" else "savings_goals"
                if not con.execute(
                    f"SELECT 1 FROM {table} WHERE id=?", (fields["related_id"],)
                ).fetchone():
                    raise HabitError("The related record no longer exists.")
            con.execute(
                """UPDATE habits SET name=?,description=?,category=?,icon=?,color=?,
                schedule_type=?,schedule_days=?,schedule_frequency=?,reminder_enabled=?,
                reminder_time=?,reminder_days=?,reminder_message=?,
                related_tracker=?,related_id=? WHERE id=?""",
                (
                    fields["name"], fields["description"], fields["category"],
                    fields["icon"], fields["color"], fields["schedule_type"],
                    fields["schedule_days"], fields["schedule_frequency"],
                    fields["reminder_enabled"], fields["reminder_time"],
                    fields["reminder_days"], fields["reminder_message"],
                    fields["related_tracker"], fields["related_id"], habit_id,
                ),
            )
        return jsonify(ok=True)

    @blueprint.post("/api/habits/<int:habit_id>/archive")
    def archive_habit(habit_id):
        with db_factory() as con:
            cursor = con.execute(
                "UPDATE habits SET archived=1 WHERE id=? AND archived=0", (habit_id,)
            )
        if not cursor.rowcount:
            return jsonify(error="Active habit not found."), 404
        return jsonify(ok=True)

    @blueprint.post("/api/habits/<int:habit_id>/restore")
    def restore_habit(habit_id):
        with db_factory() as con:
            cursor = con.execute(
                "UPDATE habits SET archived=0 WHERE id=? AND archived=1", (habit_id,)
            )
            if cursor.rowcount:
                order = con.execute(
                    "SELECT COALESCE(MAX(sort_order),-1)+1 FROM habits WHERE archived=0"
                ).fetchone()[0]
                con.execute("UPDATE habits SET sort_order=? WHERE id=?", (order, habit_id))
        if not cursor.rowcount:
            return jsonify(error="Archived habit not found."), 404
        return jsonify(ok=True)

    @blueprint.delete("/api/habits/<int:habit_id>")
    def delete_habit(habit_id):
        with db_factory() as con:
            cursor = con.execute(
                "UPDATE habits SET archived=1 WHERE id=? AND archived=0", (habit_id,)
            )
        if not cursor.rowcount:
            return jsonify(error="Active habit not found."), 404
        return jsonify(ok=True, archived=True)

    @blueprint.delete("/api/habits/<int:habit_id>/permanent")
    def permanently_delete_habit(habit_id):
        with db_factory() as con:
            row = con.execute(
                "SELECT archived FROM habits WHERE id=?", (habit_id,)
            ).fetchone()
            if row is None:
                return jsonify(error="Habit not found."), 404
            if not row["archived"]:
                return jsonify(error="Archive the habit before permanently deleting it."), 409
            has_checkins = con.execute(
                "SELECT 1 FROM checks WHERE habit_id=? LIMIT 1", (habit_id,)
            ).fetchone()
            has_milestones = con.execute(
                "SELECT 1 FROM habit_milestones WHERE habit_id=? LIMIT 1", (habit_id,)
            ).fetchone()
            if has_checkins or has_milestones:
                return jsonify(
                    error="This habit has check-in or milestone history. Keep it archived to preserve that data."
                ), 409
            con.execute("DELETE FROM habits WHERE id=?", (habit_id,))
        return jsonify(ok=True, deleted=True)

    @blueprint.get("/api/habits/archived")
    def archived_habits():
        month = _month(request.args.get("month", date.today().strftime("%Y-%m")))
        with db_factory() as con:
            payload = build_habit_payload(con, month)
        return jsonify(payload["archived_habits"])

    @blueprint.post("/api/habits/reorder")
    def reorder_habits():
        payload = _payload()
        ids = payload.get("habit_ids")
        if not isinstance(ids, list) or any(not _valid_habit_id(item) for item in ids):
            raise HabitError("Choose a valid habit order.")
        ids = [int(item) for item in ids]
        if len(set(ids)) != len(ids):
            raise HabitError("A habit cannot appear more than once in the order.")
        with db_factory() as con:
            current = [
                row["id"] for row in con.execute(
                    "SELECT id FROM habits WHERE archived=0 ORDER BY sort_order,id"
                )
            ]
            if set(ids) != set(current):
                raise HabitError("Refresh the active habits before reordering.")
            for position, habit_id in enumerate(ids):
                con.execute("UPDATE habits SET sort_order=? WHERE id=?", (position, habit_id))
        return jsonify(ok=True)

    @blueprint.get("/api/habits/<int:habit_id>/history")
    def habit_history(habit_id):
        month = _month(request.args.get("month", date.today().strftime("%Y-%m")))
        with db_factory() as con:
            row = con.execute("SELECT * FROM habits WHERE id=?", (habit_id,)).fetchone()
            if row is None:
                return jsonify(error="Habit not found."), 404
            all_rows = con.execute(
                "SELECT month,day,done FROM checks WHERE habit_id=? ORDER BY month,day",
                (habit_id,),
            ).fetchall()
            done_dates = set()
            records = []
            for item in all_rows:
                try:
                    check_day = date.fromisoformat(f"{item['month']}-{int(item['day']):02d}")
                except ValueError:
                    continue
                records.append({
                    "date": check_day.isoformat(),
                    "done": bool(item["done"]),
                    "scheduled": _scheduled_date(
                        {**dict(row), **_normal_schedule(row)}, check_day
                    ),
                    "flexible": row["schedule_type"] != "daily" and not _json_list(row["schedule_days"]),
                })
                if item["done"]:
                    done_dates.add(check_day)
            habit = _habit_metrics(row, done_dates, month, date.today())
            calendar_start, calendar_end = _month_bounds(month)
            calendar_days = []
            normalized = {**dict(row), **_normal_schedule(row)}
            checkin_by_date = {item["date"]: item for item in records}
            habit_start = date.fromisoformat(row["start_date"] or date.today().isoformat())
            for check_day in _date_range(calendar_start, calendar_end):
                record = checkin_by_date.get(check_day.isoformat())
                flexible = normalized["schedule_type"] != "daily" and not normalized["schedule_days"]
                scheduled = not flexible and check_day >= habit_start and _scheduled_date(normalized, check_day)
                done = bool(record and record["done"])
                if done:
                    status = "completed"
                elif check_day < habit_start:
                    status = "unscheduled"
                elif flexible:
                    status = "flexible"
                elif not scheduled:
                    status = "unscheduled"
                elif check_day > date.today():
                    status = "upcoming"
                elif check_day == date.today():
                    status = "pending"
                else:
                    status = "missed"
                calendar_days.append({
                    "date": check_day.isoformat(),
                    "scheduled": scheduled,
                    "done": done,
                    "status": status,
                })
            start = date.fromisoformat(row["start_date"] or date.today().isoformat())
            end_month = min(_month_bounds(month)[1], date.today())
            by_month = []
            cursor = date(start.year, start.month, 1)
            while cursor <= end_month:
                next_month = date(
                    cursor.year + (cursor.month == 12), cursor.month % 12 + 1, 1
                )
                interval_start = max(start, cursor)
                interval_end = min(next_month-timedelta(days=1), end_month)
                totals = _period_totals(
                    {**dict(row), **_normal_schedule(row)},
                    done_dates, interval_start, interval_end,
                )
                by_month.append({"month": cursor.strftime("%Y-%m"), **totals})
                cursor = next_month
            milestones = [
                dict(item) for item in con.execute(
                    "SELECT * FROM habit_milestones WHERE habit_id=? ORDER BY id",
                    (habit_id,),
                )
            ]
            metrics = dict(habit["metrics"])
            metrics["month_rate"] = habit["month_stats"]["rate"]
            habit["milestones"] = [
                _milestone_progress(item, metrics) for item in milestones
            ]
        return jsonify({
            "habit": habit,
            "selected_month": month,
            "checkins": records,
            "month_calendar": calendar_days,
            "monthly_history": by_month,
        })

    @blueprint.get("/api/habits/<int:habit_id>/milestones")
    def list_milestones(habit_id):
        month = _month(request.args.get("month", date.today().strftime("%Y-%m")))
        with db_factory() as con:
            row = con.execute("SELECT * FROM habits WHERE id=?", (habit_id,)).fetchone()
            if row is None:
                return jsonify(error="Habit not found."), 404
            habit = _habit_metrics(row, _completed_dates(con, habit_id), month, date.today())
            metrics = dict(habit["metrics"])
            metrics["month_rate"] = habit["month_stats"]["rate"]
            milestones = [
                _milestone_progress(item, metrics)
                for item in con.execute(
                    "SELECT * FROM habit_milestones WHERE habit_id=? ORDER BY id",
                    (habit_id,),
                )
            ]
        return jsonify(milestones)

    @blueprint.post("/api/habits/<int:habit_id>/milestones")
    def create_milestone(habit_id):
        payload = _payload()
        milestone_type = payload.get("milestone_type")
        if milestone_type not in ("completions", "streak", "monthly_rate"):
            raise HabitError("Choose a valid milestone.")
        target = payload.get("target")
        maximum = 100 if milestone_type == "monthly_rate" else 100000
        if isinstance(target, bool) or not isinstance(target, int) or not 1 <= target <= maximum:
            raise HabitError("Enter a valid milestone target.")
        with db_factory() as con:
            if not con.execute("SELECT 1 FROM habits WHERE id=?", (habit_id,)).fetchone():
                return jsonify(error="Habit not found."), 404
            cursor = con.execute(
                "INSERT INTO habit_milestones(habit_id,milestone_type,target) VALUES(?,?,?)",
                (habit_id, milestone_type, target),
            )
            current = _check_milestone_values(
                con, habit_id, milestone_type, payload.get("month")
            )
            achieved_at = datetime.now().isoformat(timespec="seconds") if current >= target else None
            if achieved_at:
                con.execute(
                    "UPDATE habit_milestones SET achieved_at=? WHERE id=?",
                    (achieved_at, cursor.lastrowid),
                )
        return jsonify(ok=True, id=cursor.lastrowid, achieved=bool(achieved_at)), 201

    @blueprint.delete("/api/habits/<int:habit_id>/milestones/<int:milestone_id>")
    def delete_milestone(habit_id, milestone_id):
        with db_factory() as con:
            cursor = con.execute(
                "DELETE FROM habit_milestones WHERE id=? AND habit_id=?",
                (milestone_id, habit_id),
            )
        if not cursor.rowcount:
            return jsonify(error="Milestone not found."), 404
        return jsonify(ok=True)

    return blueprint
