# TA Management System (CS 341, Group 21)

Website for managing TAs at IBA: students apply and log hours, faculty approve, department assistants
upload TAs in bulk and export approved hours to Finance, and the admin sets up semesters, weeks, users and courses.

**Built with:** Python + Flask (website), PostgreSQL (database), psycopg (connects them). All SQL is written
by hand in the route files, there's no ORM.

## How to run it

1. **Set up the database first.** In pgAdmin create a database called `ta_management` and run
   `db/ta_management_system.sql` in it (see the db folder).
2. **Open a terminal in this `app` folder** and make a virtual environment:
   ```
   python -m venv venv
   venv\Scripts\activate          (Windows)
   source venv/bin/activate       (Mac)
   pip install -r requirements.txt
   ```
3. **Make your `.env` file:** copy `.env.example`, rename the copy to `.env`, and put your postgres password in
   `DATABASE_URL`. (`.env` is in `.gitignore` so the password never goes to GitHub.)
4. **Start it:**
   ```
   flask --app app run --debug
   ```
   then open http://127.0.0.1:5000

## Demo logins (password for all: `pass123`)

| Role | Login with | Example |
|---|---|---|
| Student | ERP | `29001` (Ahmed, 2 TA-ships, 16 h a week) · `29009` (Daniyal, application pending) · `28422` (Fatima, no application yet) |
| Faculty | email | `kamran@iba.edu.pk` |
| Department Assistant | email | `faraz.cs@iba.edu.pk` (CS) · `hina.af@iba.edu.pk` (AF) |
| Admin | email | `admin@iba.edu.pk` |

To reset all the data back to the start, just run `db/ta_management_system.sql` again.

## Where things are

```
app.py            login/logout, sets everything up
db.py             database connection + helpers (shows trigger errors as messages)
auth.py           login check for each page + sidebar links per role
routes/
  student.py      dashboard, apply, my applications, log task
  faculty.py      my TAs, review applications, approve tasks
  da.py           manage TAs, bulk upload, finance export (excel)
  admin.py        overview, semester calendar, users, courses & sections
templates/        the HTML pages (one folder per role)
static/style.css  all the styling
```

## Which database objects each page uses

| Page | Procedures / functions | Views | Triggers that can stop it |
|---|---|---|---|
| Student: Apply (pop up form) | sp_apply | | trg_check_eligibility, trg_weekly_hours_cap (active semester) |
| Student: Log task | | v_task_week, v_ta_hours_summary | trg_validate_task, trg_check_hours_limit (weekly) |
| Faculty: Applications | sp_approve_application | | trg_check_staff_roles, trg_weekly_hours_cap |
| Faculty: Task approvals | sp_review_task | v_task_week | trg_check_staff_roles |
| DA: Manage TAs (+ add TA manually) | sp_bulk_assign_tas, sp_remove_ta | v_ta_hours_summary | trg_weekly_hours_cap, trg_check_staff_roles |
| DA: Bulk upload | sp_bulk_assign_tas | | trg_weekly_hours_cap, trg_check_staff_roles |
| DA: Finance export | sp_finance_export | v_finance_report | trg_lock_exported_task (afterwards) |
| Admin: Calendar | | | trg_validate_week |
| Admin: Courses (+ department TA hours) | | | trg_check_staff_roles |

## TA rules (updated)

- **Hours are per week and come from the department:** CS and Mathematics 10, Social Sciences 6,
  Accounting & Finance, SBS (marketing) and Economics 5. The admin can change these on Courses & Sections.
  A change only affects TAs approved after it.
- **A student can hold more than one TA-ship**, but all of them together can't go over **20 hours a week**.
- **To apply** (pop up form): CGPA 3.0+, at least a B in the course, semester 5 or above, and no disciplinary
  action ever. Any department, and any teacher's students, can apply. The form also asks which teacher they
  took the course with and whether they've been a TA before.
- **Department assistants can add any student as a TA** (Manage TAs > Add a TA manually, or Bulk upload),
  even if they don't meet the requirements. The 20 hours a week limit still applies.
