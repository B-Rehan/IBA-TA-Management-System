# IBA TA Management System

A web app that brings IBA's whole TA process into one place: students apply for TA-ships, faculty review
applications and approve logged hours, department assistants manage TAs and send approved hours to
Finance, and the admin runs the semester calendar, users and courses.

Uroos Fatima (31094) and Bareera Rehan (30696). Instructor: Abeera Tariq.

---

## Why we built it

TA work at IBA was split across two systems: students applied on the TA Portal, approved TAs were
re-typed into a second system by hand.
This project replaces that with **one PostgreSQL database**, so nothing is entered twice and the rules
are enforced by the database itself.

## What each role can do

| Role | What they can do |
|---|---|
| **Student** | Apply through a pop-up form, track applications, log TA hours per TA-ship, see weekly hours and earnings |
| **Faculty** | See applicants' details (CGPA, grade, semester), approve or reject them, approve logged tasks |
| **Department Assistant** | Manage the department's TAs, add TAs manually or in bulk (CSV), export approved hours to Excel for Finance |
| **Admin** | Open semesters and weeks, manage users, courses, sections, and each department's TA hours |

## TA rules

- **Eligibility:** CGPA 3.0+, at least a **B** in the course, **semester 5 or above**, and **no disciplinary action**.
  Students from any department, and any teacher's students, can apply.
- **Weekly hours come from the department:** CS and Mathematics 10, Social Sciences 6,
  Accounting & Finance, SBS and Economics 5.
- A student can hold **more than one TA-ship**, but never more than **20 hours a week** in total.
- **Department assistants can add any student manually**, even if they don't meet the requirements
  (the 20-hour limit still applies).
- Only a section's own instructor can approve its applicants and tasks.
- Once hours are exported to Finance they're **locked** and can't be edited or paid twice.

## Tech stack

| Part | Used |
|---|---|
| Database | PostgreSQL (pgAdmin) |
| Backend | Python + Flask |
| DB connection | psycopg 3 |
| Frontend | HTML (Jinja templates), CSS, a little JavaScript |
| Other | pgcrypto (hashed passwords), openpyxl (Excel export) |

## Database highlights

- **9 tables**, normalised to **3NF**
- **5 stored procedures + 1 function** for the main actions (apply, approve, bulk assign, review task,
  remove TA, finance export)
- **7 triggers** that enforce the business rules, whether data comes from the website or straight from pgAdmin
- **3 views** that calculate hours, weeks and amounts live, so totals are never stored twice
- **28 rule tests** in `db/06_tests.sql`, each one trying to break a rule

## Project structure

```
db/                      all the SQL
  01_schema.sql          tables and constraints
  02_procedures.sql      stored procedures + finance export function
  03_triggers.sql        business rule triggers
  04_views.sql           views
  05_sample_data.sql     demo data
  06_tests.sql           tests that try to break each rule
  ta_management_system.sql   01-05 in one file (run this one)
app/                     the Flask website
  app.py, db.py, auth.py
  routes/                student, faculty, department assistant, admin pages
  templates/             HTML pages
  static/style.css
```

## How to run it (Windows)

1. **Database:** in pgAdmin, create a database called `ta_management`, open a Query Tool on it, and run
   `db/ta_management_system.sql`.
2. **Set up the app** (in PowerShell, inside the `app` folder):
   ```
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   Copy-Item .env.example .env
   notepad .env
   ```
   In `.env`, replace `YOUR_PASSWORD` with your PostgreSQL password and save.
3. **Start it:**
   ```
   python -m flask --app app run --debug
   ```
   Then open http://127.0.0.1:5000

Next time, only the `Set-ExecutionPolicy`, `Activate.ps1` and `flask` lines are needed.
To reset all data, run `db/ta_management_system.sql` again.

## Demo logins

Password for every account: `pass123`

| Role | Log in with |
|---|---|
| Student | ERP `28422` (no application yet) · `29001` (two TA-ships) |
| Faculty | `abeera@iba.edu.pk` |
| Department Assistant | `faraz.cs@iba.edu.pk` |
| Admin | `admin@iba.edu.pk` |
