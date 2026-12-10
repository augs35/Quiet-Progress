# Quiet Progress — Python Web-Based Habit & Task Tracker

A local Flask web application inspired by the dark, colorful habit tracker shown in the reference video.

## Features
- Monthly habit grid with daily, selected-weekday, selected-month-day, and flexible frequency schedules.
- Habit creation/editing, categories, icons, colors, descriptions, accessible ordering, and archive/restore.
- Schedule-aware daily, weekly, monthly, and lifetime completion statistics, current/longest streaks, history, and heatmap analytics.
- Personal milestones and optional in-app reminders; browser notifications are opt-in and require permission.
- Task mission control with priorities, descriptions, tags, start/due dates, search, filters, sorting, and list, Kanban, and calendar views.
- Task details and activity history, editable checklists, duplicate/archive/restore, completion tracking, and custom categories.
- Optional daily, weekly, monthly, yearly, or custom recurring tasks with duplicate-safe instance generation and opt-in browser/in-app reminders.
- Task statistics for pending, overdue, due-today, upcoming, completion rates, recent completions, categories, priorities, and weekly productivity.
- Downloadable full SQLite backups and validated database restore from a local `.db` file.
- Single-owner password protection and CSRF checks when configured for a public deployment.
- Finance tracker with searchable transactions, monthly/category budgets, wallets and transfers, savings goals, recurring transactions, alerts, calendar, reports, and CSV export.
- PHP currency support with exact integer-cent calculations and responsive dark-mode charts.
- Responsive layout for desktop and mobile.
- No external charting library or internet connection required after setup.

## Run on Windows
1. Install Python 3.10 or newer.
2. Extract the ZIP file.
3. Open Command Prompt or PowerShell in the extracted `quiet_progress_web` folder.
4. Create and activate a virtual environment (optional but recommended):
   ```powershell
   py -m venv .venv
   .venv\\Scripts\\activate
   ```
5. Install dependencies:
   ```powershell
   pip install -r requirements.txt
   ```
6. Start the app:
   ```powershell
   python app.py
   ```
7. Open **http://127.0.0.1:5000** in your browser.

The SQLite database `tracker.db` is created automatically the first time the app starts. Keep it in the project folder to retain your data.

## Back up or restore your progress

Open **Backups** in the top bar:

- **Download database (.db)** saves a complete point-in-time SQLite backup to your device. It includes habits/check-ins, tasks/checklists/activity, and finance records.
- To restore, choose a Quiet Progress `.db`, `.sqlite`, or `.sqlite3` file. Restore replaces the current database; it does not merge. The app checks the file and prepares migrations before swapping it in, so an invalid file will not replace your current data.

Keep downloaded backups somewhere private. They contain all of your personal progress and finance records. Do not commit or upload them to GitHub.

## Updating an existing database
Before updating the app, close it and make a backup copy of `tracker.db`. On startup, the app adds habit, task, and finance fields/tables and indexes, and safely migrates the older budget transaction table to integer cents when needed. Existing habit, check-in, and task records and IDs are retained; habits and tasks are upgraded in place and the migration does not reset the database.
Task creation/completion timestamps are recorded for tasks managed after the upgrade; older records keep unknown historical timestamps rather than receiving invented dates.

## Publish to GitHub

1. Create a **private** repository on GitHub.
2. In PowerShell, open this project folder and initialize Git:
   ```powershell
   git init
   git add .
   git status --short
   ```
3. Before committing, confirm `tracker.db`, `.venv`, `.env`, and any downloaded backups are not staged. `.gitignore` excludes these by default. Never add personal database files or passwords to the repository.
4. Commit and connect your GitHub repository:
   ```powershell
   git commit -m "Initial Quiet Progress release"
   git branch -M main
   git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPOSITORY.git
   git push -u origin main
   ```
   If you use GitHub's browser upload instead, select only the source files and deployment configuration—do not upload `tracker.db`, `.venv`, or backups.

## Deploy on Render

The repository includes `render.yaml` for a Python web service, health check, and database path at `/var/data/tracker.db`.

1. Connect the private GitHub repository to Render and choose **New → Blueprint**. Select the repository and review the resources in `render.yaml`.
2. The Blueprint uses a **Starter** web service and a 1 GB persistent disk mounted at `/var/data`. Render currently requires a paid web service for persistent disks. Do not deploy this SQLite setup on an ephemeral/free service: its database can be lost on restart or deploy.
3. Set `APP_PASSWORD` in the Render service environment to a unique password with at least 16 characters. The app refuses to start in production without it. Render generates `SECRET_KEY`; keep both values private and never put them in GitHub.
4. Deploy and wait for the `/healthz` check to pass. Sign in with the owner password.
5. To move your current local progress, first download a backup from the local app. In the deployed app, open **Backups**, select that `.db` file, and confirm restore. This replaces the newly initialized Render database with your local progress.
6. Download backups regularly to your device and store them privately. Render disk snapshots are useful for recovery, but they are not a substitute for keeping your own downloaded backup.

The app uses one SQLite file and one Gunicorn worker; keep it on a single Render instance. For a local password-protected run in PowerShell, set the values before starting the app:

```powershell
$env:APP_PASSWORD = Read-Host "Choose an owner password (at least 16 characters)"
$env:SECRET_KEY = (python -c "import secrets; print(secrets.token_hex(32))")
python app.py
```

Leaving `APP_PASSWORD` unset keeps local development convenient and unauthenticated.

## Notes
- The month selector changes the habit calendar, history, statistics, and charts; check-ins remain stored separately for each month.
- A new empty database is seeded with sample habits and a few tasks. You can edit/delete tasks and add your own habits.
- Archiving a habit or task hides it from active views without deleting its history; restore it from that section’s archive.
- Task reminders and daily task briefings run only while the app is open. Browser notifications require an explicit permission grant; in-app alerts are used when permission is unavailable.
- In-app habit reminders only run while the app is open. Browser notifications require an explicit permission grant and also need the app open.
- Recurring items are generated once when due. Savings contributions and withdrawals are tracked separately from income and expenses.
- Render uses a single shared owner password, not separate user accounts. Do not share the password; multi-user accounts are not included.

Run the automated database, finance, habit, and task checks with `python -m unittest discover -s tests`.
