# OpsMind AI — Enterprise Workflow Automation & Business Intelligence Platform

A Python/FastAPI portfolio project for a simulated business operations workspace. It demonstrates backend engineering, relational data, workflow orchestration, role-based access and operational analytics in a responsive web application.

## Run on Windows (VS Code)

Requirements: Python 3.10 or newer, internet for first dependency installation, and a web browser.

1. Extract the ZIP, then open the extracted **OpsMind_AI** folder in VS Code.
2. Open a terminal in that folder (Terminal > New Terminal).
3. Run the following commands in PowerShell, one by one:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

If the `py` command is unavailable, use `python -m venv .venv` instead. The virtual environment commands above do not require changing PowerShell execution policy. Alternatively, double-click **start_windows.bat**.

4. Open **http://127.0.0.1:8000** in your browser. Keep the terminal open. Press Ctrl+C to stop the server.

Linux/macOS:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

If port 8000 is busy, run `python -m uvicorn app:app --host 127.0.0.1 --port 8001` using your virtual environment Python and visit http://127.0.0.1:8001.

## Demo logins

| Role | Email | Password |
|---|---|---|
| Administrator | admin@opsmind.local | Admin@12345 |
| Manager | manager@opsmind.local | Manager@12345 |
| Employee | employee@opsmind.local | Employee@12345 |

The first launch creates a database with sample users, tasks and workflows. The buttons on the sign-in page fill the sample credentials; then select Sign in. These credentials and sample names are for demonstration only.

## Recommended demonstration (3–5 minutes)

1. Sign in as administrator. Show overview metrics, task distribution and progress.
2. Go to Tasks. Create a high-priority task, assign it to an employee, then move it from To do to In progress or Done. Switch board/list view and search for a task.
3. Open Workflows. Select **Run now** on **Employee onboarding**. The run creates the checklist task, then pauses at the approval step.
4. Open Approvals and approve the onboarding request. Open Run history to show the completed run and its execution events.
5. Sign out, sign in as employee, show only the employee's own tasks and notifications. The onboarding-approved notification should appear for Rohan Das.
6. Sign back in as administrator. Create a workflow with several steps; reorder or remove steps; choose manual or recurring execution. For a quick scheduled demo choose Every minute and leave the server running.
7. Open Analytics to see workload, deadline risk and approval bottlenecks. Export CSV/Excel or use Print / PDF to save a report from the browser.
8. Show Team and Audit log to demonstrate role permissions and activity history.

## Core modules

- Dashboard with live database-derived metrics (refreshed after actions or by the refresh button).
- Task management: create, assign, prioritize, change status, filter, search, delete; Kanban and list views.
- Step-based workflow editor: create/edit workflow definitions, set enabled status, choose manual or recurring schedules, reorder and remove steps.
- Execution engine: create task, wait for approval, send internal notification. A saved snapshot protects current runs from workflow edits.
- Approvals: administrator or manager may approve to resume execution or reject to terminate a run.
- Run history with execution event logs.
- Scheduler: checks due workflows every five seconds while the server is running; skips scheduled overlapping pending runs.
- In-app notifications, unread counts and mark-read.
- User directory and administrator-only account creation; password changes for every role.
- Rule-based operational insights, CSV and Excel data exports, print-to-PDF page.
- Login/session controls, password hashing, server-side role checks, CSRF tokens and audit history.
- Light/dark appearance and responsive layouts.

## Architecture

Browser (HTML, CSS, JavaScript) -> FastAPI REST endpoints -> SQLite database.
A Python workflow engine runs inside the backend. The single-process scheduler starts with the web application. FastAPI's interactive API documentation is at **http://127.0.0.1:8000/docs**. Mutating authenticated endpoints also require the X-CSRF-Token obtained from /api/me or /api/login. The browser handles this automatically.

| Component | File |
|---|---|
| Backend, schema, workflow engine, API | app.py |
| HTML application shell | static/index.html |
| Responsive design | static/style.css |
| Frontend views and interactions | static/app.js |
| Integration tests | tests/test_api.py |
| Python dependencies | requirements.txt |
| One-click Windows launcher | start_windows.bat |

Data is stored in `data/opsmind.db`. No MySQL, Laragon, Node.js, cloud API key or external database is needed. The .gitignore excludes local database files and virtual environments. To reset demo data, stop the server, back up `data/opsmind.db` and remove it; a fresh database will be initialized next launch.

## Run integration tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests create their own temporary database, leaving the actual workspace data untouched. Coverage includes authentication and role checks, CSRF protection, task lifecycle, approval/rejection, workflow scheduling, exports and validation.

## Scope and deployment notes

This is an industry-style **local prototype**, not production-ready enterprise software. "AI" is the project branding; operational insights are deterministic rules, not a trained ML model or generative AI. Notifications are internal, not email/SMS. It uses a step-based editor rather than a drag-and-drop node graph. Dashboard updates occur after user actions or refresh. Run history is limited to the latest 100 runs.

SQLite and an in-process scheduler are intentional for a simple Windows installation. A production implementation should replace demo credentials, add MFA, login rate limiting, HTTPS with secure cookies, a managed database, durable distributed job queues and worker isolation, secret management, monitoring, backups, pagination, error handling, and an independent security and accessibility review. Do not expose this demo application to the public internet. For HTTPS deployment only, the cookie can be marked Secure through OPSMIND_SECURE_COOKIE=1. Set OPSMIND_DB to a separate database path if preferred.

## Portfolio description

OpsMind AI is a Python-based business operations and workflow management prototype that integrates task allocation, automated sequential business processes, manager approval routing, role-based authentication, notifications, audit trails and operational analytics in a unified workspace. Technologies: Python, FastAPI, SQLite, HTML, CSS, JavaScript and OpenPyXL.
