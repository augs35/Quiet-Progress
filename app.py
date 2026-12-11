from contextlib import contextmanager
import hmac
import os
import secrets
import sqlite3
import tempfile
import threading
from flask import Flask, render_template, request, jsonify, redirect, send_file, session, url_for
from pathlib import Path
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename
from finance import (
    CURRENCY_CODE,
    FinanceError,
    create_finance_blueprint,
    delete_transaction,
    init_finance_db,
    insert_transaction,
    process_due_recurring,
    transaction_json,
)
from habits import (
    HabitError,
    build_habit_payload,
    create_habits_blueprint,
    init_habits_db,
)
from tasks import create_tasks_blueprint, init_tasks_db, task_dashboard

app = Flask(__name__)
DB = Path(os.environ.get("DATABASE_PATH", str(Path(__file__).with_name("tracker.db")))).expanduser()
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
RENDER_DEPLOY = os.environ.get("APP_ENV") == "production" or bool(os.environ.get("RENDER"))
if RENDER_DEPLOY and not APP_PASSWORD:
    raise RuntimeError("Set APP_PASSWORD in Render to protect this personal-data app.")
if RENDER_DEPLOY and len(APP_PASSWORD) < 16:
    raise RuntimeError("Use an APP_PASSWORD with at least 16 characters on Render.")
if RENDER_DEPLOY and not os.environ.get("SECRET_KEY"):
    raise RuntimeError("Set SECRET_KEY in Render so login sessions remain secure.")
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    MAX_CONTENT_LENGTH=64 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=RENDER_DEPLOY,
    PERMANENT_SESSION_LIFETIME=timedelta(days=14),
)
DB_LOCK = threading.RLock()

DEFAULT_HABITS = [
    "Wake up at 05:00 ⏰", "Workout 💪", "Work on Side Hustle 🌼",
    "Daily Planning 🗒️", "Budget Tracking 💰", "Project Work 🎯",
    "No Alcohol 🚫", "Social Media Detox 🌿", "Goal Journaling 📝", "Cold Shower 🚿"
]

@contextmanager
def database_at(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

@contextmanager
def db():
    with DB_LOCK:
        with database_at(DB) as con:
            yield con

def initialize_database(path, seed=True):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db_factory = lambda: database_at(path)
    with db_factory() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS habits (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, sort_order INTEGER DEFAULT 0)""")
        con.execute("""CREATE TABLE IF NOT EXISTS checks (
            habit_id INTEGER NOT NULL, day INTEGER NOT NULL, month TEXT NOT NULL,
            done INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(habit_id, day, month),
            FOREIGN KEY(habit_id) REFERENCES habits(id))""")
        con.execute("""CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, category TEXT DEFAULT 'Personal',
            due_date TEXT, status TEXT DEFAULT 'Not Started', notes TEXT DEFAULT '')""")
        con.execute("""CREATE TABLE IF NOT EXISTS budget_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL CHECK(kind IN ('income', 'expense')),
            title TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'General',
            amount REAL NOT NULL CHECK(amount > 0),
            transaction_date TEXT NOT NULL)""")
        con.execute("""CREATE INDEX IF NOT EXISTS idx_budget_transactions_date
            ON budget_transactions(transaction_date)""")
        if seed and con.execute("SELECT COUNT(*) FROM habits").fetchone()[0] == 0:
            con.executemany("INSERT INTO habits(name,sort_order) VALUES(?,?)",
                            [(h,i) for i,h in enumerate(DEFAULT_HABITS)])
        if seed and con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0:
            con.executemany("INSERT INTO tasks(title,category,due_date,status) VALUES(?,?,?,?)", [
                ("Plan the week","Personal",date.today().isoformat(),"In Progress"),
                ("Morning workout","Health",date.today().isoformat(),"Not Started"),
                ("Work on project milestone","Work",date.today().isoformat(),"Not Started")
            ])
    init_habits_db(db_factory)
    init_finance_db(db_factory)
    init_tasks_db(db_factory)

def init_db():
    initialize_database(DB)

def csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token

app.jinja_env.globals["csrf_token"] = csrf_token
app.jinja_env.globals["auth_enabled"] = bool(APP_PASSWORD)
app.jinja_env.globals["currency_code"] = CURRENCY_CODE

@app.before_request
def require_owner_login():
    if not APP_PASSWORD or request.endpoint in ("login", "login_submit", "healthz", "static"):
        return None
    if not session.get("authenticated"):
        if request.path.startswith("/api/"):
            return jsonify(error="Please sign in to continue."), 401
        return redirect(url_for("login", next=request.full_path))
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        expected = session.get("_csrf_token", "")
        supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
        if not expected or not hmac.compare_digest(expected, supplied):
            if request.path.startswith("/api/"):
                return jsonify(error="Security token expired. Refresh the page and try again."), 403
            return "Security token expired. Refresh the page and try again.", 403
    return None

@app.get("/login")
def login():
    if not APP_PASSWORD:
        return redirect(url_for("index"))
    if session.get("authenticated"):
        return redirect(url_for("index"))
    return render_template("login.html", error="", next_url=request.args.get("next", "/"))

@app.post("/login")
def login_submit():
    if not APP_PASSWORD:
        return redirect(url_for("index"))
    expected_token = session.get("_csrf_token", "")
    supplied_token = request.form.get("csrf_token", "")
    if not expected_token or not hmac.compare_digest(expected_token, supplied_token):
        return render_template(
            "login.html", error="Your login session expired. Reload and try again.",
            next_url=request.form.get("next", "/"),
        ), 403
    if not hmac.compare_digest(request.form.get("password", ""), APP_PASSWORD):
        return render_template(
            "login.html", error="That password did not match.",
            next_url=request.form.get("next", "/"),
        ), 401
    session.clear()
    session.permanent = True
    session["authenticated"] = True
    csrf_token()
    requested = request.form.get("next", "/")
    parsed = urlsplit(requested)
    if not requested.startswith("/") or requested.startswith("//") or parsed.netloc or parsed.scheme:
        requested = "/"
    return redirect(requested)

@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login") if APP_PASSWORD else url_for("index"))

@app.get("/healthz")
def healthz():
    return jsonify(status="ok")

@app.errorhandler(RequestEntityTooLarge)
def request_too_large(_error):
    if request.path.startswith("/api/"):
        return jsonify(error="Backup file is too large. Maximum size is 64 MB."), 413
    return "Request is too large.", 413

def validate_backup_file(path):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True)
        try:
            integrity = con.execute("PRAGMA quick_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise ValueError("The selected database failed its integrity check.")
            tables = {
                row[0] for row in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            required = {"habits", "checks", "tasks", "budget_transactions"}
            if not required.issubset(tables):
                raise ValueError("Choose a Quiet Progress database backup.")
            required_columns = {
                "habits": {"id", "name"},
                "checks": {"habit_id", "day", "month", "done"},
                "tasks": {"id", "title", "category", "due_date", "status", "notes"},
                "budget_transactions": {"id", "kind", "title", "category"},
            }
            for table, expected in required_columns.items():
                columns = {
                    row[1] for row in con.execute(f"PRAGMA table_info({table})")
                }
                if not expected.issubset(columns):
                    raise ValueError("The selected database is missing required Quiet Progress data.")
        finally:
            con.close()
    except sqlite3.DatabaseError as error:
        raise ValueError("The selected file is not a valid SQLite database.") from error

def remove_temporary_file(path):
    try:
        Path(path).unlink()
    except FileNotFoundError:
        pass

@app.get("/")
def index():
    return render_template("index.html")

@app.get("/api/backup")
def download_backup():
    if not DB.is_file():
        return jsonify(error="The database file is not available yet."), 404
    descriptor, backup_name = tempfile.mkstemp(prefix="quiet-progress-", suffix=".db")
    os.close(descriptor)
    backup_path = Path(backup_name)
    try:
        with DB_LOCK:
            source = sqlite3.connect(DB)
            destination = sqlite3.connect(backup_path)
            try:
                source.backup(destination)
            finally:
                destination.close()
                source.close()
        filename = f"quiet-progress-backup-{datetime.now():%Y%m%d-%H%M%S}.db"
        response = send_file(
            backup_path, as_attachment=True, download_name=filename,
            mimetype="application/vnd.sqlite3",
        )
        response.call_on_close(lambda: remove_temporary_file(backup_path))
        return response
    except (sqlite3.Error, OSError):
        remove_temporary_file(backup_path)
        app.logger.exception("Database backup failed.")
        return jsonify(error="Could not create the database backup. Please try again."), 500

@app.post("/api/restore")
def restore_backup():
    uploaded = request.files.get("backup_file")
    if uploaded is None or not uploaded.filename:
        return jsonify(error="Choose a database backup file to restore."), 400
    filename = secure_filename(uploaded.filename)
    if Path(filename).suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
        return jsonify(error="Choose a .db, .sqlite, or .sqlite3 backup file."), 400
    DB.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".quiet-progress-restore-", suffix=".db", dir=DB.parent
    )
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        uploaded.save(temporary_path)
        validate_backup_file(temporary_path)
        initialize_database(temporary_path, seed=False)
        validate_backup_file(temporary_path)
        with DB_LOCK:
            os.replace(temporary_path, DB)
        return jsonify(ok=True)
    except (ValueError, sqlite3.DatabaseError, FinanceError, HabitError) as error:
        return jsonify(error=f"Restore failed; the current database was not changed. {error}"), 400
    except OSError:
        app.logger.exception("Database restore failed.")
        return jsonify(error="Could not restore the backup. The current database was not changed."), 500
    finally:
        remove_temporary_file(temporary_path)

@app.get("/api/data")
def data():
    month = request.args.get("month", date.today().strftime("%Y-%m"))
    process_due_recurring(db)
    try:
        with db() as con:
            habit_payload = build_habit_payload(con, month)
            task_payload = task_dashboard(con)
            transactions = [transaction_json(r) for r in con.execute(
                """SELECT id,kind,title,category,amount_cents,transaction_date,
                payment_method,wallet_id,notes,recurring_id,created_at,
                related_tracker,related_reference
                FROM budget_transactions WHERE substr(transaction_date,1,7)=?
                ORDER BY transaction_date DESC,id DESC""", (month,)
            )]
    except HabitError as error:
        return jsonify(error=str(error)), 400
    return jsonify({
        **habit_payload, **task_payload, "transactions":transactions, "month":month
    })

@app.post("/api/budget/transactions")
def add_budget_transaction():
    x = request.get_json(silent=True)
    try:
        created = insert_transaction(db, x)
    except FinanceError as error:
        return jsonify(error=str(error)), 400
    return jsonify(ok=True, id=created["id"]), 201

@app.delete("/api/budget/transactions/<int:transaction_id>")
def delete_budget_transaction(transaction_id):
    if not delete_transaction(db, transaction_id):
        return jsonify(error="Transaction not found."), 404
    return jsonify(ok=True)

app.register_blueprint(create_habits_blueprint(db))
app.register_blueprint(create_finance_blueprint(db))
app.register_blueprint(create_tasks_blueprint(db))

if __name__ == "__main__":
    init_db()
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "5000")), debug=True)
