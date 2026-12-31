# routes/admin.py
# admin pages: overview, semester calendar, users, courses & sections

import calendar as calendar_lib
from datetime import timedelta
from flask import Blueprint, render_template, request, redirect, url_for
from auth import role_required
from db import query, query_one, run, run_many, active_semester

bp = Blueprint("admin", __name__, url_prefix="/admin")

MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]


# ---------- UC-16 overview ----------
@bp.route("/")
@role_required("Admin")
def overview():
    stats = query_one("""
        SELECT
          (SELECT COUNT(*) FROM ta_position p JOIN course_section cs ON cs.section_id = p.section_id
             JOIN semester s ON s.semester_id = cs.semester_id AND s.is_active WHERE p.status = 'Approved') AS approved,
          (SELECT COUNT(*) FROM ta_position p JOIN course_section cs ON cs.section_id = p.section_id
             JOIN semester s ON s.semester_id = cs.semester_id AND s.is_active WHERE p.status = 'Removed') AS removed,
          (SELECT COUNT(*) FROM ta_position WHERE status = 'Pending') AS pending_apps,
          (SELECT COUNT(*) FROM task_log WHERE status = 'Pending') AS pending_tasks,
          (SELECT COALESCE(SUM(amount_payable), 0) FROM v_finance_report) AS awaiting
    """)
    # one row per department: sections, TAs, approved hours, money sent vs still waiting
    by_dept = query("""
        SELECT d.dept_name,
               (SELECT COUNT(*) FROM course_section cs JOIN course c ON c.course_code = cs.course_code
                  JOIN semester s ON s.semester_id = cs.semester_id AND s.is_active
                 WHERE c.department_id = d.department_id) AS sections,
               COALESCE(SUM(1) FILTER (WHERE v.status = 'Approved'), 0) AS tas,
               COALESCE(SUM(v.approved_hours), 0) AS approved_hours,
               (SELECT COALESCE(SUM(t.hours_worked * p.hourly_rate), 0)
                  FROM task_log t JOIN ta_position p ON p.erp = t.erp AND p.section_id = t.section_id
                  JOIN course_section cs ON cs.section_id = t.section_id JOIN course c ON c.course_code = cs.course_code
                 WHERE c.department_id = d.department_id AND t.exported_at IS NOT NULL) AS exported,
               (SELECT COALESCE(SUM(amount_payable), 0) FROM v_finance_report f WHERE f.department_id = d.department_id) AS awaiting
        FROM department d
        LEFT JOIN v_ta_hours_summary v ON v.department_id = d.department_id
             AND v.semester_id = (SELECT semester_id FROM semester WHERE is_active)
        GROUP BY d.department_id, d.dept_name
        ORDER BY d.dept_name
    """)
    # latest things that happened: applications + logged tasks, newest first
    activity = query("""
        SELECT * FROM (
          SELECT p.applied_on AS at, st.full_name || ' applied to ' || cs.course_code || ' · ' || p.section_id AS what
          FROM ta_position p JOIN student st ON st.erp = p.erp JOIN course_section cs ON cs.section_id = p.section_id
          UNION ALL
          SELECT t.task_date, st.full_name || ' logged ' || t.hours_worked || ' h (' || t.task_type || ')'
          FROM task_log t JOIN student st ON st.erp = t.erp
        ) x ORDER BY at DESC LIMIT 6
    """)
    last_week = query_one("""
        SELECT MAX(w.end_date) AS last FROM semester_week w JOIN semester s ON s.semester_id = w.semester_id AND s.is_active
    """)
    return render_template("admin/overview.html", stats=stats, by_dept=by_dept, activity=activity, last_week=last_week)


# ---------- UC-14 semester calendar ----------
@bp.route("/calendar", methods=["GET", "POST"])
@role_required("Admin")
def calendar():
    if request.method == "POST":
        action = request.form["action"]
        if action == "add_week":
            # trigger checks: inside the semester + no overlap (BR-07)
            run("""INSERT INTO semester_week (semester_id, month_name, week_no, start_date, end_date)
                   VALUES (%s, %s, %s, %s, %s)""",
                (request.form["semester_id"], request.form["month_name"], request.form["week_no"],
                 request.form["start_date"], request.form["end_date"]), success="Week added.")
        elif action == "add_semester":
            run("INSERT INTO semester (semester_name, start_date, end_date) VALUES (%s, %s, %s)",
                (request.form["semester_name"].strip(), request.form["start_date"], request.form["end_date"]),
                success="Semester created. Set it active when it starts.")
        elif action == "set_active":
            # 2 steps in one transaction, otherwise the "one active semester" index complains halfway through
            run_many([("UPDATE semester SET is_active = FALSE WHERE is_active", None),
                      ("UPDATE semester SET is_active = TRUE WHERE semester_id = %s", (request.form["semester_id"],))],
                     success="Active semester changed.")
        elif action == "delete_week":
            run("""DELETE FROM semester_week w WHERE week_id = %s AND NOT EXISTS (
                     SELECT 1 FROM task_log t JOIN course_section cs ON cs.section_id = t.section_id
                     WHERE cs.semester_id = w.semester_id AND t.task_date BETWEEN w.start_date AND w.end_date)""",
                (request.form["week_id"],), success="Week removed (weeks that already have tasks are kept).")
        return redirect(url_for("admin.calendar", sem=request.form.get("semester_id", "")))

    semesters = query("SELECT * FROM semester ORDER BY start_date DESC")
    sem_id = request.args.get("sem") or (active_semester() or {}).get("semester_id")
    sem = query_one("SELECT * FROM semester WHERE semester_id = %s", (sem_id,)) if sem_id else None
    weeks = query("SELECT * FROM semester_week WHERE semester_id = %s ORDER BY start_date", (sem_id,)) if sem else []
    # suggest the next week straight after the last one, following our rule:
    # wk1 = 1st-7th, wk2 = 8th-14th, wk3 = 15th-21st, wk4 = 22nd-end of month (cut at the semester end)
    nxt = None
    if sem:
        last = query_one("SELECT MAX(end_date) AS d FROM semester_week WHERE semester_id = %s", (sem_id,))["d"]
        start = last + timedelta(days=1) if last else sem["start_date"]
        if start <= sem["end_date"]:
            week_no = min((start.day - 1) // 7 + 1, 4)
            if week_no < 4:
                end = start.replace(day=week_no * 7)
            else:
                end = start.replace(day=calendar_lib.monthrange(start.year, start.month)[1])
            nxt = {"s": start, "e": min(end, sem["end_date"]), "n": week_no, "m": MONTHS[start.month - 1]}
    return render_template("admin/calendar.html", semesters=semesters, sem=sem, weeks=weeks, nxt=nxt, months=MONTHS)


# ---------- UC-13 users ----------
@bp.route("/users", methods=["GET", "POST"])
@role_required("Admin")
def users():
    tab = request.args.get("tab", "staff")
    if request.method == "POST":
        action = request.form["action"]
        if action == "add_staff":
            role = request.form["role"]
            dept = None if role == "Admin" else request.form["department_id"]   # admin has no department (BR-03)
            # crypt() + gen_salt('bf') = bcrypt hash, the plain password is never stored
            run("""INSERT INTO staff (full_name, email, password_hash, role, department_id)
                   VALUES (%s, %s, crypt(%s, gen_salt('bf')), %s, %s)""",
                (request.form["full_name"].strip(), request.form["email"].strip().lower(),
                 request.form["password"], role, dept), success="Staff account created.")
        elif action == "add_student":
            run("""INSERT INTO student (erp, full_name, email, phone, password_hash, department_id)
                   VALUES (%s, %s, %s, %s, crypt(%s, gen_salt('bf')), %s)""",
                (request.form["erp"], request.form["full_name"].strip(), request.form["email"].strip().lower(),
                 request.form.get("phone") or None, request.form["password"], request.form["department_id"]),
                success="Student account created.")
        elif action == "toggle":
            run("UPDATE staff SET is_active = NOT is_active WHERE staff_id = %s AND role <> 'Admin'",
                (request.form["staff_id"],), success="Account status changed.")
        return redirect(url_for("admin.users", tab=tab))

    staff = query("""SELECT s.*, d.dept_name FROM staff s LEFT JOIN department d ON d.department_id = s.department_id
                     ORDER BY CASE s.role WHEN 'Admin' THEN 0 WHEN 'Department Assistant' THEN 1 ELSE 2 END, s.full_name""")
    students = query("""SELECT s.erp, s.full_name, s.email, s.phone, d.dept_name,
                               s.program, s.current_semester, s.cgpa FROM student s
                        JOIN department d ON d.department_id = s.department_id ORDER BY s.erp""")
    depts = query("SELECT * FROM department ORDER BY dept_name")
    return render_template("admin/users.html", tab=tab, staff=staff, students=students, depts=depts)


# ---------- UC-15 departments, courses, sections ----------
@bp.route("/courses", methods=["GET", "POST"])
@role_required("Admin")
def courses():
    if request.method == "POST":
        action = request.form["action"]
        if action == "add_department":
            run("INSERT INTO department (dept_name, dept_code, ta_weekly_hours) VALUES (%s, %s, %s)",
                (request.form["dept_name"].strip(), request.form["dept_code"].strip().upper(), request.form["ta_weekly_hours"]),
                success="Department added.")
        elif action == "set_hours":
            # only changes NEW approvals. TAs already approved keep the hours they were given
            run("UPDATE department SET ta_weekly_hours = %s WHERE department_id = %s",
                (request.form["ta_weekly_hours"], request.form["department_id"]),
                success="Weekly TA hours updated. New approvals in this department will get the new hours.")
        elif action == "add_course":
            run("INSERT INTO course (course_code, course_name, department_id) VALUES (%s, %s, %s)",
                (request.form["course_code"].strip().upper(), request.form["course_name"].strip(), request.form["department_id"]),
                success="Course added.")
        elif action == "add_section":
            # trigger checks the instructor is active Faculty (BR-08)
            run("INSERT INTO course_section (section_id, course_code, semester_id, instructor_id) VALUES (%s, %s, %s, %s)",
                (request.form["section_id"], request.form["course_code"], request.form["semester_id"], request.form["instructor_id"]),
                success="Section added.")
        return redirect(url_for("admin.courses"))

    depts = query("""SELECT d.*, (SELECT COUNT(*) FROM course c WHERE c.department_id = d.department_id) AS courses
                     FROM department d ORDER BY d.dept_name""")
    courses_ = query("""SELECT c.*, d.dept_code FROM course c JOIN department d ON d.department_id = c.department_id
                        ORDER BY c.course_code""")
    sections = query("""
        SELECT cs.section_id, cs.course_code, st.full_name AS instructor,
               COUNT(p.erp) FILTER (WHERE p.status = 'Approved') AS tas
        FROM course_section cs
        JOIN semester s ON s.semester_id = cs.semester_id AND s.is_active
        JOIN staff st   ON st.staff_id = cs.instructor_id
        LEFT JOIN ta_position p ON p.section_id = cs.section_id
        GROUP BY cs.section_id, cs.course_code, st.full_name ORDER BY cs.section_id
    """)
    faculty = query("SELECT staff_id, full_name FROM staff WHERE role = 'Faculty' AND is_active ORDER BY full_name")
    semesters = query("SELECT semester_id, semester_name, is_active FROM semester ORDER BY start_date DESC")
    return render_template("admin/courses.html", depts=depts, courses=courses_, sections=sections,
                           faculty=faculty, semesters=semesters)
