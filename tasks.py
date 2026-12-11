import calendar
import json
from datetime import date, datetime, timedelta
from flask import Blueprint, jsonify, request


STATUSES = ("Not Started", "In Progress", "Completed", "On Hold", "Cancelled")
PRIORITIES = ("Low", "Medium", "High", "Urgent")
CATEGORIES = (
    "Personal", "Work", "Health", "Fitness", "Learning", "Finance",
    "Household", "Projects", "Other",
)
RECURRENCE_TYPES = ("daily", "weekly", "monthly", "yearly", "custom")
RECURRENCE_UNITS = ("day", "week", "month", "year")


class TaskError(ValueError):
    pass


def _now():
    return datetime.now().replace(microsecond=0).isoformat()


def _json_tags(value):
    try:
        result = json.loads(value or "[]") if isinstance(value, str) else value
    except (TypeError, ValueError):
        return []
    return result if isinstance(result, list) else []


def _date_value(value, label, optional=True):
    if value in (None, "") and optional:
        return None
    if not isinstance(value, str):
        raise TaskError(f"Enter a valid {label}.")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise TaskError(f"Enter a valid {label}.") from error


def _text(value, label, maximum, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise TaskError(f"Enter a valid {label}.")
    value = value.strip()
    if required and not value:
        raise TaskError(f"Enter a {label}.")
    if len(value) > maximum:
        raise TaskError(f"{label.capitalize()} must be {maximum} characters or fewer.")
    return value


def _tags(value):
    if value in (None, ""):
        return []
    if isinstance(value, str):
        values = value.split(",")
    elif isinstance(value, list):
        values = value
    else:
        raise TaskError("Enter tags as a list or comma-separated text.")
    result = []
    for item in values:
        tag = _text(item, "tag", 30)
        if tag and tag.casefold() not in {existing.casefold() for existing in result}:
            result.append(tag)
    if len(result) > 20:
        raise TaskError("A task can have at most 20 tags.")
    return result


def _parse_recurrence(value, existing=None):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TaskError("Enter valid recurrence settings.")
    recurrence_type = value.get("type")
    if recurrence_type not in RECURRENCE_TYPES:
        raise TaskError("Choose a valid recurrence type.")
    interval = value.get("interval", 1)
    if isinstance(interval, bool) or not isinstance(interval, int) or not 1 <= interval <= 365:
        raise TaskError("Recurrence interval must be between 1 and 365.")
    unit = value.get("unit")
    if recurrence_type != "custom":
        unit = recurrence_type[:-2] if recurrence_type.endswith("ly") else recurrence_type
        if recurrence_type == "daily":
            unit = "day"
        elif recurrence_type == "weekly":
            unit = "week"
        elif recurrence_type == "monthly":
            unit = "month"
        elif recurrence_type == "yearly":
            unit = "year"
    if unit not in RECURRENCE_UNITS:
        raise TaskError("Choose a valid custom recurrence unit.")
    start_date = _date_value(value.get("start_date"), "recurrence start date")
    end_date = _date_value(value.get("end_date"), "recurrence end date")
    if start_date and end_date and end_date < start_date:
        raise TaskError("Recurrence end date cannot be before its start date.")
    active = value.get("active", True)
    if active not in (0, 1, False, True):
        raise TaskError("Choose a valid recurrence setting.")
    return {
        "type": recurrence_type,
        "interval": interval,
        "unit": unit,
        "start_date": start_date or (existing["start_date"] if existing else None),
        "end_date": end_date,
        "active": bool(active),
    }


def init_tasks_db(db_factory):
    with db_factory() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            category TEXT DEFAULT 'Personal',
            due_date TEXT,
            status TEXT DEFAULT 'Not Started',
            notes TEXT DEFAULT ''
        )""")
        columns = {row["name"] for row in con.execute("PRAGMA table_info(tasks)")}
        additions = {
            "description": "TEXT NOT NULL DEFAULT ''",
            "priority": "TEXT NOT NULL DEFAULT 'Medium'",
            "start_date": "TEXT",
            "tags": "TEXT NOT NULL DEFAULT '[]'",
            "created_at": "TEXT",
            "updated_at": "TEXT",
            "completed_at": "TEXT",
            "archived": "INTEGER NOT NULL DEFAULT 0",
            "reminder_date": "TEXT",
            "reminder_time": "TEXT",
            "reminder_message": "TEXT NOT NULL DEFAULT ''",
            "reminder_enabled": "INTEGER NOT NULL DEFAULT 0",
            "recurrence_id": "INTEGER",
            "occurrence_date": "TEXT",
            "related_tracker": "TEXT NOT NULL DEFAULT ''",
            "related_id": "INTEGER",
        }
        for column, definition in additions.items():
            if column not in columns:
                con.execute(f"ALTER TABLE tasks ADD COLUMN {column} {definition}")
        con.execute("""CREATE TABLE IF NOT EXISTS task_subtasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            is_completed INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS task_activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            event TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS task_recurrence_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            recurrence_type TEXT NOT NULL,
            interval INTEGER NOT NULL DEFAULT 1,
            unit TEXT NOT NULL,
            start_date TEXT,
            end_date TEXT,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS task_recurrence_instances (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            rule_id INTEGER NOT NULL REFERENCES task_recurrence_rules(id) ON DELETE CASCADE,
            task_id INTEGER NOT NULL UNIQUE REFERENCES tasks(id) ON DELETE CASCADE,
            occurrence_date TEXT NOT NULL,
            UNIQUE(rule_id, occurrence_date)
        )""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_tasks_status_due ON tasks(archived,status,due_date)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_tasks_completed_at ON tasks(completed_at)")
        con.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_tasks_recurrence_occurrence
            ON tasks(recurrence_id,occurrence_date)
            WHERE recurrence_id IS NOT NULL AND occurrence_date IS NOT NULL""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_task_subtasks_task ON task_subtasks(task_id)")
        con.execute("CREATE INDEX IF NOT EXISTS idx_task_activity_task ON task_activity(task_id,created_at)")


def _task_row(con, task_id):
    return con.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()


def _require_task(con, task_id, include_archived=True):
    row = _task_row(con, task_id)
    if row is None or (not include_archived and row["archived"]):
        raise TaskError("Task not found.")
    return row


def _task_json(con, row):
    task = dict(row)
    task["tags"] = _json_tags(task.get("tags"))
    task["archived"] = bool(task.get("archived"))
    task["reminder_enabled"] = bool(task.get("reminder_enabled"))
    if task.get("recurrence_id"):
        rule = con.execute(
            """SELECT recurrence_type,interval,unit,start_date,end_date,active
            FROM task_recurrence_rules WHERE id=?""",
            (task["recurrence_id"],),
        ).fetchone()
        task["recurrence"] = dict(rule) if rule else None
    else:
        task["recurrence"] = None
    subtasks = con.execute(
        "SELECT COUNT(*) AS total,COALESCE(SUM(is_completed),0) AS completed FROM task_subtasks WHERE task_id=?",
        (task["id"],),
    ).fetchone()
    task["subtask_total"] = subtasks["total"]
    task["subtask_completed"] = subtasks["completed"]
    return task


def _log(con, task_id, event, details=""):
    con.execute(
        "INSERT INTO task_activity(task_id,event,details,created_at) VALUES(?,?,?,?)",
        (task_id, event, details, _now()),
    )


def _normalize_task(payload, existing=None):
    if not isinstance(payload, dict):
        raise TaskError("Send task details as an object.")

    def previous(key, default):
        return existing[key] if existing is not None and key in existing.keys() else default

    title = _text(payload.get("title", previous("title", "")), "task title", 160, True)
    category = _text(payload.get("category", previous("category", "Personal")), "category", 40, True)
    description = _text(payload.get("description", previous("description", "")), "description", 2000)
    notes = _text(payload.get("notes", previous("notes", "")), "notes", 5000)
    priority = payload.get("priority", previous("priority", "Medium"))
    status = payload.get("status", previous("status", "Not Started"))
    if priority not in PRIORITIES:
        raise TaskError("Choose a valid task priority.")
    if status not in STATUSES:
        raise TaskError("Choose a valid task status.")
    start_date = _date_value(payload.get("start_date", previous("start_date", None)), "start date")
    due_date = _date_value(payload.get("due_date", previous("due_date", None)), "due date")
    if start_date and due_date and due_date < start_date:
        raise TaskError("Due date cannot be before the start date.")
    tags = _tags(payload.get("tags", previous("tags", "[]")))
    reminder_enabled = payload.get("reminder_enabled", previous("reminder_enabled", 0))
    if reminder_enabled not in (0, 1, False, True):
        raise TaskError("Choose a valid reminder setting.")
    reminder_date = _date_value(payload.get("reminder_date", previous("reminder_date", None)), "reminder date")
    reminder_time = _text(payload.get("reminder_time", previous("reminder_time", "")), "reminder time", 5)
    if reminder_time and (len(reminder_time) != 5 or reminder_time[2] != ":" or
                          not reminder_time[:2].isdigit() or not reminder_time[3:].isdigit() or
                          int(reminder_time[:2]) > 23 or int(reminder_time[3:]) > 59):
        raise TaskError("Enter a reminder time in HH:MM format.")
    reminder_message = _text(payload.get("reminder_message", previous("reminder_message", "")),
                              "reminder message", 240)
    related_tracker = payload.get(
        "related_tracker", previous("related_tracker", "")
    )
    if related_tracker not in ("", "habit", "savings_goal"):
        raise TaskError("Choose a valid related tracker.")
    related_id = payload.get("related_id", previous("related_id", None))
    if related_tracker == "":
        if related_id not in (None, ""):
            raise TaskError("Choose a related tracker before selecting its record.")
        related_id = None
    elif (
        isinstance(related_id, bool)
        or not str(related_id).isdigit()
        or int(related_id) <= 0
    ):
        raise TaskError("Choose a valid related record.")
    else:
        related_id = int(related_id)
    return {
        "title": title, "category": category, "description": description,
        "priority": priority, "status": status, "start_date": start_date,
        "due_date": due_date, "notes": notes, "tags": json.dumps(tags),
        "reminder_enabled": int(bool(reminder_enabled)), "reminder_date": reminder_date,
        "reminder_time": reminder_time, "reminder_message": reminder_message,
        "related_tracker": related_tracker, "related_id": related_id,
    }


def _validate_related_record(con, fields):
    if not fields["related_tracker"]:
        return
    table = "habits" if fields["related_tracker"] == "habit" else "savings_goals"
    if not con.execute(
        f"SELECT 1 FROM {table} WHERE id=?", (fields["related_id"],)
    ).fetchone():
        raise TaskError("The related record no longer exists.")


def _rule_row(con, recurrence_id):
    if not recurrence_id:
        return None
    return con.execute("SELECT * FROM task_recurrence_rules WHERE id=?", (recurrence_id,)).fetchone()


def _save_recurrence(con, task_id, fields, recurrence, existing_task=None):
    existing_id = existing_task["recurrence_id"] if existing_task else None
    if recurrence is None:
        if existing_id:
            con.execute(
                "UPDATE task_recurrence_rules SET active=0,updated_at=? WHERE id=?",
                (_now(), existing_id),
            )
        return existing_id
    current_rule = _rule_row(con, existing_id)
    normalized = _parse_recurrence(recurrence, current_rule)
    if not normalized["start_date"]:
        normalized["start_date"] = fields["start_date"] or fields["due_date"] or date.today().isoformat()
    if normalized["end_date"] and normalized["end_date"] < normalized["start_date"]:
        raise TaskError("Recurrence end date cannot be before its start date.")
    occurrence_date = fields["due_date"] or fields["start_date"] or normalized["start_date"]
    if occurrence_date < normalized["start_date"]:
        raise TaskError("The first recurring task cannot be before the recurrence start date.")
    if normalized["end_date"] and occurrence_date > normalized["end_date"]:
        raise TaskError("The first recurring task cannot be after the recurrence end date.")
    values = (
        normalized["type"], normalized["interval"], normalized["unit"],
        normalized["start_date"], normalized["end_date"], int(normalized["active"]), _now(),
    )
    if existing_id:
        con.execute(
            """UPDATE task_recurrence_rules SET recurrence_type=?,interval=?,unit=?,
            start_date=?,end_date=?,active=?,updated_at=? WHERE id=?""",
            values + (existing_id,),
        )
        recurrence_id = existing_id
    else:
        cursor = con.execute(
            """INSERT INTO task_recurrence_rules
            (recurrence_type,interval,unit,start_date,end_date,active,created_at,updated_at)
            VALUES(?,?,?,?,?,?,?,?)""",
            values[:-1] + (_now(), values[-1]),
        )
        recurrence_id = cursor.lastrowid
    con.execute(
        "UPDATE tasks SET recurrence_id=?,occurrence_date=? WHERE id=?",
        (recurrence_id, occurrence_date, task_id),
    )
    con.execute(
        "INSERT OR IGNORE INTO task_recurrence_instances(rule_id,task_id,occurrence_date) VALUES(?,?,?)",
        (recurrence_id, task_id, occurrence_date),
    )
    return recurrence_id


def _advance_date(value, unit, interval):
    current = date.fromisoformat(value)
    if unit == "day":
        return (current + timedelta(days=interval)).isoformat()
    if unit == "week":
        return (current + timedelta(weeks=interval)).isoformat()
    if unit == "month":
        month_index = current.year * 12 + current.month - 1 + interval
        year, month = divmod(month_index, 12)
        month += 1
        return date(year, month, min(current.day, calendar.monthrange(year, month)[1])).isoformat()
    year = current.year + interval
    return date(year, current.month, min(current.day, calendar.monthrange(year, current.month)[1])).isoformat()


def _generate_next_instance(con, task):
    recurrence_id = task["recurrence_id"]
    rule = _rule_row(con, recurrence_id)
    if not rule or not rule["active"]:
        return None
    base = task["due_date"] or task["occurrence_date"] or rule["start_date"] or date.today().isoformat()
    next_date = _advance_date(base, rule["unit"], rule["interval"])
    if rule["end_date"] and next_date > rule["end_date"]:
        return None
    if next_date < rule["start_date"]:
        next_date = rule["start_date"]
    now = _now()
    cursor = con.execute(
        """INSERT OR IGNORE INTO tasks
        (title,category,due_date,status,notes,description,priority,start_date,tags,
        created_at,updated_at,reminder_date,reminder_time,reminder_message,reminder_enabled,
        recurrence_id,occurrence_date,related_tracker,related_id)
        SELECT title,category,?, 'Not Started','',description,priority,?,tags,?,?,?,
        reminder_time,reminder_message,reminder_enabled,?,?,?,?
        FROM tasks WHERE id=?""",
        (next_date, next_date, now, now, next_date, recurrence_id, next_date,
         task["related_tracker"], task["related_id"], task["id"]),
    )
    if cursor.rowcount == 0:
        return None
    new_id = cursor.lastrowid
    con.execute(
        "INSERT OR IGNORE INTO task_recurrence_instances(rule_id,task_id,occurrence_date) VALUES(?,?,?)",
        (recurrence_id, new_id, next_date),
    )
    _log(con, new_id, "Recurring task generated", f"Occurrence for {next_date}.")
    return new_id


def task_dashboard(con):
    today = date.today()
    today_text = today.isoformat()
    week_end = today + timedelta(days=6-today.weekday())
    active_rows = con.execute(
        "SELECT * FROM tasks WHERE archived=0 ORDER BY due_date,id"
    ).fetchall()
    tasks = [_task_json(con, row) for row in active_rows]
    live = [task for task in tasks if task["status"] != "Cancelled"]
    completed = [task for task in tasks if task["status"] == "Completed"]
    pending = [task for task in tasks if task["status"] not in ("Completed", "Cancelled")]
    dated_pending = [task for task in pending if task["due_date"]]
    overdue = [task for task in dated_pending if task["due_date"] < today_text]
    due_today = [task for task in dated_pending if task["due_date"] == today_text]
    due_week = [task for task in dated_pending if today_text <= task["due_date"] <= week_end.isoformat()]
    upcoming = [task for task in dated_pending if today_text < task["due_date"] <= (today + timedelta(days=7)).isoformat()]
    sort_priority = {value: index for index, value in enumerate(("Urgent", "High", "Medium", "Low"))}
    priority_order = lambda item: (sort_priority.get(item["priority"], 4), item["due_date"] or "9999-12-31", item["title"].casefold())
    completed_sorted = sorted(completed, key=lambda item: item["completed_at"] or "", reverse=True)
    week_start = (today - timedelta(days=today.weekday())).isoformat()
    month_start = today.replace(day=1).isoformat()
    completed_this_week = [task for task in completed if task["completed_at"] and week_start <= task["completed_at"][:10] <= today_text]
    completed_this_month = [task for task in completed if task["completed_at"] and month_start <= task["completed_at"][:10] <= today_text]
    denominator = len(live)
    completed_count = len(completed)
    category_counts = {}
    priority_counts = {}
    category_completed = {}
    for task in live:
        category = task["category"] or "Personal"
        category_counts[category] = category_counts.get(category, 0) + 1
        priority_counts[task["priority"]] = priority_counts.get(task["priority"], 0) + 1
        if task["status"] == "Completed":
            category_completed[category] = category_completed.get(category, 0) + 1
    category_rates = [
        {"category": category, "total": total, "completed": category_completed.get(category, 0),
         "rate": round(category_completed.get(category, 0) * 100 / total)}
        for category, total in sorted(category_counts.items())
    ]
    priority_distribution = [
        {
            "priority": priority,
            "total": priority_counts.get(priority, 0),
            "completed": sum(1 for task in live if task["priority"] == priority and task["status"] == "Completed"),
            "rate": round(
                sum(1 for task in live if task["priority"] == priority and task["status"] == "Completed")
                * 100 / priority_counts.get(priority, 1)
            ) if priority_counts.get(priority, 0) else 0,
        }
        for priority in PRIORITIES
    ]
    daily_trend = []
    for offset in range(13, -1, -1):
        day = today - timedelta(days=offset)
        daily_trend.append({
            "date": day.isoformat(),
            "label": day.strftime("%a"),
            "completed": sum(
                1 for task in completed
                if task["completed_at"] and task["completed_at"][:10] == day.isoformat()
            ),
        })
    weekly_trend = []
    overdue_trend = []
    for offset in range(7, -1, -1):
        start = today - timedelta(days=today.weekday(), weeks=offset)
        end = start + timedelta(days=6)
        weekly_trend.append({
            "start": start.isoformat(), "end": end.isoformat(),
            "label": start.strftime("%b %d"),
            "completed": sum(1 for task in completed if task["completed_at"] and
                             start.isoformat() <= task["completed_at"][:10] <= end.isoformat()),
        })
        overdue_trend.append({
            "start": start.isoformat(), "label": start.strftime("%b %d"),
            "overdue": sum(1 for task in pending if task["due_date"] and
                           start.isoformat() <= task["due_date"] <= end.isoformat() and
                           task["due_date"] < today_text),
        })
    monthly_trend = []
    for offset in range(5, -1, -1):
        month_index = today.year * 12 + today.month - 1 - offset
        year, month_zero = divmod(month_index, 12)
        month = month_zero + 1
        start = date(year, month, 1)
        end = date(year, month, calendar.monthrange(year, month)[1])
        monthly_trend.append({
            "month": start.strftime("%Y-%m"), "label": start.strftime("%b"),
            "completed": sum(1 for task in completed if task["completed_at"] and
                             start.isoformat() <= task["completed_at"][:10] <= end.isoformat()),
        })
    durations = []
    for task in completed:
        if task["created_at"] and task["completed_at"]:
            try:
                seconds = (datetime.fromisoformat(task["completed_at"]) -
                           datetime.fromisoformat(task["created_at"])).total_seconds()
                if seconds >= 0:
                    durations.append(seconds / 86400)
            except ValueError:
                continue
    archived = [_task_json(con, row) for row in con.execute(
        "SELECT * FROM tasks WHERE archived=1 ORDER BY updated_at DESC,id DESC"
    ).fetchall()]
    categories = list(CATEGORIES)
    categories.extend(
        row["category"] for row in con.execute(
            "SELECT DISTINCT category FROM tasks WHERE category IS NOT NULL AND trim(category)<>'' ORDER BY category COLLATE NOCASE"
        ) if row["category"] not in categories
    )
    related_records = {
        "habit": [
            dict(row) for row in con.execute(
                "SELECT id,name FROM habits ORDER BY name COLLATE NOCASE,id"
            )
        ],
        "savings_goal": [
            dict(row) for row in con.execute(
                "SELECT id,name FROM savings_goals ORDER BY name COLLATE NOCASE,id"
            )
        ],
    }
    return {
        "tasks": tasks,
        "archived_tasks": archived,
        "task_categories": categories,
        "task_related_records": related_records,
        "task_analytics": {
            "total": len(tasks), "completed": completed_count,
            "in_progress": sum(1 for task in tasks if task["status"] == "In Progress"),
            "not_started": sum(1 for task in tasks if task["status"] == "Not Started"),
            "on_hold": sum(1 for task in tasks if task["status"] == "On Hold"),
            "cancelled": sum(1 for task in tasks if task["status"] == "Cancelled"),
            "pending": len(pending), "overdue": len(overdue), "due_today": len(due_today),
            "due_week": len(due_week), "upcoming": len(upcoming),
            "high_priority": sum(1 for task in pending if task["priority"] == "High"),
            "urgent": sum(1 for task in pending if task["priority"] == "Urgent"),
            "completed_this_week": len(completed_this_week),
            "completed_this_month": len(completed_this_month),
            "completion_rate": round(completed_count * 100 / denominator) if denominator else 0,
            "average_completion_days": round(sum(durations) / len(durations), 1) if durations else None,
            "today_priorities": sorted(due_today + [task for task in pending if task["priority"] == "Urgent" and task not in due_today], key=priority_order)[:8],
            "upcoming_tasks": sorted(upcoming, key=priority_order)[:8],
            "overdue_tasks": sorted(overdue, key=lambda item: (item["due_date"], priority_order(item)))[:8],
            "recently_completed": completed_sorted[:8],
            "daily_trend": daily_trend, "weekly_trend": weekly_trend,
            "monthly_trend": monthly_trend, "overdue_trend": overdue_trend,
            "category_rates": category_rates,
            "priority_distribution": priority_distribution,
            "completion_by_status": [
                {"status": status, "total": sum(1 for task in tasks if task["status"] == status)}
                for status in STATUSES
            ],
        },
    }


def create_tasks_blueprint(db_factory):
    blueprint = Blueprint("tasks", __name__)

    @blueprint.errorhandler(TaskError)
    def handle_task_error(error):
        status = 404 if str(error).endswith("not found.") else 400
        return jsonify(error=str(error)), status

    @blueprint.get("/api/tasks")
    @blueprint.get("/api/tasks/dashboard")
    def get_tasks():
        with db_factory() as con:
            return jsonify(task_dashboard(con))

    @blueprint.post("/api/tasks")
    def create_task():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise TaskError("Send task details as an object.")
        fields = _normalize_task(payload)
        recurrence = _parse_recurrence(payload.get("recurrence")) if payload.get("recurrence") else None
        now = _now()
        completed_at = now if fields["status"] == "Completed" else None
        with db_factory() as con:
            _validate_related_record(con, fields)
            cursor = con.execute(
                """INSERT INTO tasks
                (title,category,due_date,status,notes,description,priority,start_date,tags,
                created_at,updated_at,completed_at,reminder_enabled,reminder_date,
                reminder_time,reminder_message,related_tracker,related_id)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (fields["title"], fields["category"], fields["due_date"], fields["status"],
                 fields["notes"], fields["description"], fields["priority"], fields["start_date"],
                 fields["tags"], now, now, completed_at, fields["reminder_enabled"],
                 fields["reminder_date"], fields["reminder_time"], fields["reminder_message"],
                 fields["related_tracker"], fields["related_id"]),
            )
            task_id = cursor.lastrowid
            _log(con, task_id, "Task created")
            if recurrence:
                _save_recurrence(con, task_id, fields, recurrence)
            if fields["status"] == "Completed":
                _log(con, task_id, "Task completed")
                _generate_next_instance(con, _task_row(con, task_id))
        return jsonify(ok=True, id=task_id), 201

    @blueprint.get("/api/tasks/<int:task_id>")
    def get_task(task_id):
        with db_factory() as con:
            row = _require_task(con, task_id)
            task = _task_json(con, row)
            task["subtasks"] = [dict(item) for item in con.execute(
                "SELECT * FROM task_subtasks WHERE task_id=? ORDER BY id", (task_id,)
            )]
            task["activity"] = [dict(item) for item in con.execute(
                "SELECT * FROM task_activity WHERE task_id=? ORDER BY id DESC LIMIT 100",
                (task_id,),
            )]
            return jsonify(task)

    @blueprint.patch("/api/tasks/<int:task_id>")
    def update_task(task_id):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise TaskError("Send task changes as an object.")
        with db_factory() as con:
            existing = _require_task(con, task_id)
            fields = _normalize_task(payload, existing)
            if "related_tracker" in payload or "related_id" in payload:
                _validate_related_record(con, fields)
            now = _now()
            completed_at = existing["completed_at"]
            if fields["status"] != existing["status"]:
                completed_at = now if fields["status"] == "Completed" else None
            con.execute(
                """UPDATE tasks SET title=?,category=?,due_date=?,status=?,notes=?,description=?,
                priority=?,start_date=?,tags=?,updated_at=?,completed_at=?,reminder_enabled=?,
                reminder_date=?,reminder_time=?,reminder_message=?,related_tracker=?,
                related_id=? WHERE id=?""",
                (fields["title"], fields["category"], fields["due_date"], fields["status"],
                 fields["notes"], fields["description"], fields["priority"], fields["start_date"],
                 fields["tags"], now, completed_at, fields["reminder_enabled"],
                 fields["reminder_date"], fields["reminder_time"], fields["reminder_message"],
                 fields["related_tracker"], fields["related_id"], task_id),
            )
            if existing["recurrence_id"] and (
                fields["due_date"] != existing["due_date"] or
                fields["start_date"] != existing["start_date"]
            ):
                rule = _rule_row(con, existing["recurrence_id"])
                occurrence_date = fields["due_date"] or fields["start_date"] or rule["start_date"]
                conflict = con.execute(
                    """SELECT 1 FROM task_recurrence_instances
                    WHERE rule_id=? AND occurrence_date=? AND task_id<>?""",
                    (existing["recurrence_id"], occurrence_date, task_id),
                ).fetchone()
                if conflict:
                    raise TaskError("A recurring task already exists on that date.")
                con.execute(
                    "UPDATE tasks SET occurrence_date=? WHERE id=?",
                    (occurrence_date, task_id),
                )
                con.execute(
                    "UPDATE task_recurrence_instances SET occurrence_date=? WHERE task_id=?",
                    (occurrence_date, task_id),
                )
            for key, label in (("title", "Task edited"), ("description", "Description changed"),
                               ("category", "Category changed"), ("priority", "Priority changed"),
                               ("due_date", "Due date changed"), ("notes", "Notes changed"),
                               ("tags", "Tags changed"),
                               ("related_tracker", "Related tracker changed"),
                               ("related_id", "Related record changed")):
                old_value = existing[key]
                new_value = fields[key]
                if key == "tags":
                    old_value = json.dumps(_json_tags(old_value), ensure_ascii=False)
                if old_value != new_value:
                    _log(con, task_id, label)
            if "recurrence" in payload:
                if payload["recurrence"] is None:
                    _save_recurrence(con, task_id, fields, None, existing)
                else:
                    _save_recurrence(con, task_id, fields, payload["recurrence"], existing)
            if fields["status"] != existing["status"]:
                _log(con, task_id, "Status changed", f"{existing['status']} → {fields['status']}")
                if fields["status"] == "Completed":
                    _log(con, task_id, "Task completed")
                    _generate_next_instance(con, _task_row(con, task_id))
                elif existing["status"] == "Completed":
                    _log(con, task_id, "Task reopened")
        return jsonify(ok=True)

    @blueprint.delete("/api/tasks/<int:task_id>")
    def delete_task(task_id):
        with db_factory() as con:
            row = _require_task(con, task_id)
            recurrence_id = row["recurrence_id"]
            con.execute("DELETE FROM tasks WHERE id=?", (task_id,))
            if recurrence_id and not con.execute(
                "SELECT 1 FROM tasks WHERE recurrence_id=? LIMIT 1", (recurrence_id,)
            ).fetchone():
                con.execute("DELETE FROM task_recurrence_rules WHERE id=?", (recurrence_id,))
        return jsonify(ok=True)

    @blueprint.post("/api/tasks/<int:task_id>/duplicate")
    def duplicate_task(task_id):
        with db_factory() as con:
            source = _require_task(con, task_id)
            now = _now()
            cursor = con.execute(
                """INSERT INTO tasks
                (title,category,due_date,status,notes,description,priority,start_date,tags,
                created_at,updated_at,related_tracker,related_id)
                VALUES(?,?,?,'Not Started',?,?,?,?,?,?,?,?,?)""",
                (source["title"], source["category"], source["due_date"], source["notes"],
                 source["description"], source["priority"], source["start_date"], source["tags"],
                 now, now, source["related_tracker"], source["related_id"]),
            )
            new_id = cursor.lastrowid
            _log(con, new_id, "Task duplicated", f"Copied from task #{task_id}.")
            subtasks = con.execute(
                "SELECT title FROM task_subtasks WHERE task_id=? ORDER BY id", (task_id,)
            ).fetchall()
            for subtask in subtasks:
                con.execute(
                    "INSERT INTO task_subtasks(task_id,title,created_at,updated_at) VALUES(?,?,?,?)",
                    (new_id, subtask["title"], now, now),
                )
        return jsonify(ok=True, id=new_id), 201

    @blueprint.post("/api/tasks/<int:task_id>/archive")
    def archive_task(task_id):
        with db_factory() as con:
            task = _require_task(con, task_id)
            if not task["archived"]:
                con.execute("UPDATE tasks SET archived=1,updated_at=? WHERE id=?", (_now(), task_id))
                _log(con, task_id, "Task archived")
        return jsonify(ok=True)

    @blueprint.post("/api/tasks/<int:task_id>/restore")
    def restore_task(task_id):
        with db_factory() as con:
            task = _require_task(con, task_id)
            if task["archived"]:
                con.execute("UPDATE tasks SET archived=0,updated_at=? WHERE id=?", (_now(), task_id))
                _log(con, task_id, "Task restored")
        return jsonify(ok=True)

    @blueprint.get("/api/tasks/<int:task_id>/subtasks")
    def get_subtasks(task_id):
        with db_factory() as con:
            _require_task(con, task_id)
            return jsonify([dict(item) for item in con.execute(
                "SELECT * FROM task_subtasks WHERE task_id=? ORDER BY id", (task_id,)
            )])

    @blueprint.post("/api/tasks/<int:task_id>/subtasks")
    def create_subtask(task_id):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise TaskError("Send subtask details as an object.")
        title = _text(payload.get("title"), "subtask title", 160, True)
        now = _now()
        with db_factory() as con:
            _require_task(con, task_id)
            cursor = con.execute(
                "INSERT INTO task_subtasks(task_id,title,created_at,updated_at) VALUES(?,?,?,?)",
                (task_id, title, now, now),
            )
            _log(con, task_id, "Subtask added", title)
            result = dict(con.execute("SELECT * FROM task_subtasks WHERE id=?", (cursor.lastrowid,)).fetchone())
        return jsonify(result), 201

    @blueprint.patch("/api/tasks/<int:task_id>/subtasks/<int:subtask_id>")
    def update_subtask(task_id, subtask_id):
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise TaskError("Send subtask changes as an object.")
        with db_factory() as con:
            _require_task(con, task_id)
            subtask = con.execute(
                "SELECT * FROM task_subtasks WHERE id=? AND task_id=?", (subtask_id, task_id)
            ).fetchone()
            if subtask is None:
                raise TaskError("Subtask not found.")
            title = _text(payload.get("title", subtask["title"]), "subtask title", 160, True)
            completed = payload.get("is_completed", subtask["is_completed"])
            if completed not in (0, 1, False, True):
                raise TaskError("Choose a valid subtask completion state.")
            con.execute(
                "UPDATE task_subtasks SET title=?,is_completed=?,updated_at=? WHERE id=?",
                (title, int(bool(completed)), _now(), subtask_id),
            )
            _log(con, task_id, "Subtask updated", title)
        return jsonify(ok=True)

    @blueprint.delete("/api/tasks/<int:task_id>/subtasks/<int:subtask_id>")
    def delete_subtask(task_id, subtask_id):
        with db_factory() as con:
            _require_task(con, task_id)
            cursor = con.execute(
                "DELETE FROM task_subtasks WHERE id=? AND task_id=?", (subtask_id, task_id)
            )
            if cursor.rowcount == 0:
                raise TaskError("Subtask not found.")
            _log(con, task_id, "Subtask removed")
        return jsonify(ok=True)

    @blueprint.get("/api/tasks/<int:task_id>/activity")
    def get_activity(task_id):
        with db_factory() as con:
            _require_task(con, task_id)
            return jsonify([dict(item) for item in con.execute(
                "SELECT * FROM task_activity WHERE task_id=? ORDER BY id DESC LIMIT 100",
                (task_id,),
            )])

    @blueprint.get("/api/tasks/<int:task_id>/recurrence")
    def get_recurrence_history(task_id):
        with db_factory() as con:
            task = _require_task(con, task_id)
            rule = _rule_row(con, task["recurrence_id"])
            if not rule:
                return jsonify({"recurrence": None, "instances": []})
            instances = con.execute(
                """SELECT t.id,t.title,t.status,t.due_date,t.completed_at,i.occurrence_date
                FROM task_recurrence_instances i JOIN tasks t ON t.id=i.task_id
                WHERE i.rule_id=? ORDER BY i.occurrence_date""",
                (rule["id"],),
            ).fetchall()
            return jsonify({"recurrence": dict(rule), "instances": [dict(row) for row in instances]})

    return blueprint
