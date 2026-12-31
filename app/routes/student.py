# routes/student.py
# student / TA pages: dashboard, apply, my applications, log task

from datetime import date
from flask import Blueprint, render_template, request, redirect, url_for, session, flash
from auth import role_required
from db import query, query_one, run, active_semester

bp = Blueprint("student", __name__, url_prefix="/student")


GRADES = ["A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "F"]
PROGRAMS = ["BSCS", "BS Mathematics", "BBA", "BSAF", "BS Economics", "BS Social Sciences"]


def my_positions():
    # the student's approved TA-ships this semester (can be more than one now, max 20 hrs a week in total)
    return query("""
        SELECT v.*, st.full_name AS instructor
        FROM v_ta_hours_summary v
        JOIN semester s ON s.semester_id = v.semester_id AND s.is_active
        JOIN staff st ON st.staff_id = v.instructor_id
        WHERE v.erp = %s AND v.status = 'Approved'
        ORDER BY v.section_id
    """, (session["user_id"],))


def totals(positions):
    # adds up all of a student's TA-ships for the numbers at the top of the dashboard
    return {k: sum(p[k] for p in positions) for k in
            ("assigned_hours", "this_week_hours", "remaining_hours", "approved_hours", "pending_hours", "earnings")}


# ---------- UC-05 dashboard ----------
@bp.route("/")
@role_required("Student")
def dashboard():
    erp = session["user_id"]
    positions = my_positions()
    apps = query("""
        SELECT p.section_id, cs.course_code, p.status
        FROM ta_position p JOIN course_section cs ON cs.section_id = p.section_id
        WHERE p.erp = %s ORDER BY p.applied_on DESC
    """, (erp,))
    tasks = query("""
        SELECT task_date, month_name, week_no, task_type, description, hours_worked, status
        FROM v_task_week WHERE erp = %s
        ORDER BY task_date DESC LIMIT 5
    """, (erp,))
    return render_template("student/dashboard.html", positions=positions, total=totals(positions),
                           apps=apps, tasks=tasks)


# ---------- UC-02 apply ----------
@bp.route("/apply", methods=["GET", "POST"])
@role_required("Student")
def apply():
    erp = session["user_id"]
    if request.method == "POST":
        f = request.form
        # sp_apply saves the form answers + the application in one go.
        # the eligibility trigger checks gpa 3+, grade B+, semester 5+, no disciplinary (BR-25)
        # and the other trigger checks it's the active semester (BR-24)
        run("CALL sp_apply(%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (erp, f["section_id"], f["took_with"], f["grade"], f["ta_before"], f["program"],
             f["semester"], f["cgpa"], f.get("disciplinary") == "yes"),
            success="Application sent. The instructor will review it.")
        return redirect(url_for("student.apply"))

    q = request.args.get("q", "").strip()
    dept = request.args.get("dept", "")
    # all sections of the active semester + this student's status in each (LEFT JOIN so unapplied ones show too)
    sections = query("""
        SELECT cs.section_id, c.course_code, c.course_name, st.full_name AS instructor,
               d.dept_name, d.ta_weekly_hours, p.status AS my_status
        FROM course_section cs
        JOIN semester s   ON s.semester_id = cs.semester_id AND s.is_active
        JOIN course c     ON c.course_code = cs.course_code
        JOIN department d ON d.department_id = c.department_id
        JOIN staff st     ON st.staff_id = cs.instructor_id
        LEFT JOIN ta_position p ON p.section_id = cs.section_id AND p.erp = %(erp)s
        WHERE (%(q)s = '' OR c.course_code ILIKE %(like)s OR c.course_name ILIKE %(like)s OR st.full_name ILIKE %(like)s)
          AND (%(dept)s = '' OR d.dept_name = %(dept)s)
        ORDER BY cs.section_id
    """, {"erp": erp, "q": q, "like": f"%{q}%", "dept": dept})
    depts = query("SELECT dept_name FROM department ORDER BY dept_name")
    # for the pop up form: their saved answers (filled in again next time) + all teachers
    me = query_one("SELECT program, current_semester, cgpa, disciplinary_action FROM student WHERE erp = %s", (erp,))
    teachers = query("SELECT staff_id, full_name FROM staff WHERE role = 'Faculty' ORDER BY full_name")
    weekly = sum(p["assigned_hours"] for p in my_positions())
    return render_template("student/apply.html", sections=sections, depts=depts, q=q, dept=dept,
                           me=me, teachers=teachers, grades=GRADES, programs=PROGRAMS, weekly=weekly)


# ---------- UC-03 my applications ----------
@bp.route("/applications")
@role_required("Student")
def applications():
    apps = query("""
        SELECT c.course_code, c.course_name, p.section_id, p.applied_on, p.status,
               r.full_name AS reviewer, p.reviewed_at, p.assigned_hours, p.hourly_rate
        FROM ta_position p
        JOIN course_section cs ON cs.section_id = p.section_id
        JOIN course c          ON c.course_code = cs.course_code
        LEFT JOIN staff r      ON r.staff_id = p.reviewed_by
        WHERE p.erp = %s
        ORDER BY p.applied_on DESC
    """, (session["user_id"],))
    return render_template("student/applications.html", apps=apps)


# ---------- UC-04 log a task ----------
@bp.route("/log-task", methods=["GET", "POST"])
@role_required("Student")
def log_task():
    erp = session["user_id"]
    positions = my_positions()

    if request.method == "POST" and positions:
        # which TA-ship is this task for (the first one if they only have one)
        section = request.form.get("section_id") or positions[0]["section_id"]
        # the triggers check: position approved, date has a week + not in future, weekly hours limit (BR-14, 15, 17)
        run("""
            INSERT INTO task_log (erp, section_id, task_date, task_type, description, hours_worked)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (erp, section, request.form["task_date"], request.form["task_type"],
              request.form["description"].strip(), request.form["hours_worked"]),
            success="Task submitted for approval.")
        return redirect(url_for("student.log_task"))

    # weeks of the active semester, sent to the page so it can show the week for the picked date
    weeks = query("""
        SELECT w.month_name, w.week_no, w.start_date, w.end_date
        FROM semester_week w JOIN semester s ON s.semester_id = w.semester_id AND s.is_active
        ORDER BY w.start_date
    """)
    tasks = query("""
        SELECT task_date, month_name, week_no, course_code, section_id, task_type, description, hours_worked, status
        FROM v_task_week WHERE erp = %s ORDER BY task_date DESC
    """, (erp,))
    return render_template("student/log_task.html", positions=positions, tasks=tasks, today=date.today(),
                           weeks=[{"m": w["month_name"], "n": w["week_no"], "s": w["start_date"].isoformat(),
                                   "e": w["end_date"].isoformat()} for w in weeks])
