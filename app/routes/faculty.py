# routes/faculty.py
# faculty pages: my TAs, review applications, approve tasks

from flask import Blueprint, render_template, request, redirect, url_for, session
from auth import role_required
from db import query, query_one, run, run_many

bp = Blueprint("faculty", __name__, url_prefix="/faculty")


# ---------- UC-06 my TAs ----------
@bp.route("/")
@role_required("Faculty")
def my_tas():
    me = session["user_id"]
    tas = query("""
        SELECT v.* FROM v_ta_hours_summary v
        JOIN semester s ON s.semester_id = v.semester_id AND s.is_active
        WHERE v.instructor_id = %s AND v.status IN ('Approved', 'Removed')
        ORDER BY v.section_id, v.student_name
    """, (me,))
    sections = query("""
        SELECT cs.section_id, c.course_code, c.course_name,
               COUNT(p.erp) FILTER (WHERE p.status = 'Approved') AS tas
        FROM course_section cs
        JOIN semester s ON s.semester_id = cs.semester_id AND s.is_active
        JOIN course c   ON c.course_code = cs.course_code
        LEFT JOIN ta_position p ON p.section_id = cs.section_id
        WHERE cs.instructor_id = %s
        GROUP BY cs.section_id, c.course_code, c.course_name
        ORDER BY cs.section_id
    """, (me,))
    counts = query_one("""
        SELECT
          (SELECT COUNT(*) FROM ta_position p JOIN course_section cs ON cs.section_id = p.section_id
            WHERE cs.instructor_id = %(me)s AND p.status = 'Pending') AS apps,
          (SELECT COUNT(*) FROM task_log t JOIN course_section cs ON cs.section_id = t.section_id
            WHERE cs.instructor_id = %(me)s AND t.status = 'Pending') AS tasks
    """, {"me": me})
    approved_total = sum(t["approved_hours"] for t in tas)
    active = [t for t in tas if t["status"] == "Approved"]
    return render_template("faculty/my_tas.html", tas=tas, sections=sections, counts=counts,
                           approved_total=approved_total, active=active)


# ---------- UC-07 review applications ----------
@bp.route("/applications", methods=["GET", "POST"])
@role_required("Faculty")
def applications():
    me = session["user_id"]
    if request.method == "POST":
        erp, section = request.form["erp"], request.form["section_id"]
        if request.form["decision"] == "Approved":
            # weekly hours come from the department, only the rate can be changed here
            rate = request.form.get("hourly_rate") or None   # empty -> NULL -> procedure uses 800
            run("CALL sp_approve_application(%s, %s, %s, 'Approved', %s)",
                (erp, section, me, rate),
                success=f"Approved ERP {erp}. They are now a TA for section {section}.")
        else:
            run("CALL sp_approve_application(%s, %s, %s, 'Rejected')", (erp, section, me),
                success=f"Rejected the application from ERP {erp}.")
        return redirect(url_for("faculty.applications"))

    # ?approve=ERP-SECTION opens the little form under that row
    opening = request.args.get("approve", "")
    # the applicant's form answers + how many hours a week they already have as a TA
    pending = query("""
        SELECT p.erp, st.full_name, d.dept_name, p.section_id, cs.course_code, p.applied_on,
               st.program, st.current_semester, st.cgpa, st.disciplinary_action,
               p.grade, p.ta_before, t.full_name AS took_with,
               cd.ta_weekly_hours,
               (SELECT COALESCE(SUM(o.assigned_hours), 0) FROM ta_position o
                  JOIN course_section ocs ON ocs.section_id = o.section_id
                 WHERE o.erp = p.erp AND o.status = 'Approved' AND ocs.semester_id = cs.semester_id) AS weekly_now
        FROM ta_position p
        JOIN student st        ON st.erp = p.erp
        JOIN department d      ON d.department_id = st.department_id
        JOIN course_section cs ON cs.section_id = p.section_id
        JOIN course c          ON c.course_code = cs.course_code
        JOIN department cd     ON cd.department_id = c.department_id
        LEFT JOIN staff t      ON t.staff_id = p.took_course_with
        WHERE cs.instructor_id = %s AND p.status = 'Pending'
        ORDER BY p.applied_on
    """, (me,))
    reviewed = query("""
        SELECT st.full_name, p.section_id, cs.course_code, p.status, p.assigned_hours, p.hourly_rate, p.reviewed_at
        FROM ta_position p
        JOIN student st        ON st.erp = p.erp
        JOIN course_section cs ON cs.section_id = p.section_id
        WHERE cs.instructor_id = %s AND p.status <> 'Pending'
        ORDER BY p.reviewed_at DESC
    """, (me,))
    return render_template("faculty/applications.html", pending=pending, reviewed=reviewed, opening=opening)


# ---------- UC-08 approve / reject tasks ----------
@bp.route("/tasks", methods=["GET", "POST"])
@role_required("Faculty")
def tasks():
    me = session["user_id"]
    if request.method == "POST":
        if request.form.get("all"):
            # approve everything pending that's showing, in one transaction
            ids = request.form.getlist("task_id")
            run_many([("CALL sp_review_task(%s, %s, 'Approved')", (i, me)) for i in ids],
                     success=f"Approved {len(ids)} tasks.")
        else:
            d = request.form["decision"]
            run("CALL sp_review_task(%s, %s, %s)", (request.form["task_id"], me, d),
                success=f"Task {d.lower()}.")
        return redirect(url_for("faculty.tasks", **request.args))

    section = request.args.get("section", "")
    month = request.args.get("month", "")
    status = request.args.get("status", "Pending")
    rows = query("""
        SELECT task_id, student_name, section_id, course_code, task_date, month_name, week_no,
               task_type, description, hours_worked, status
        FROM v_task_week
        WHERE instructor_id = %(me)s
          AND (%(section)s = '' OR section_id::text = %(section)s)
          AND (%(month)s = '' OR month_name = %(month)s)
          AND (%(status)s = 'All' OR status = %(status)s)
        ORDER BY task_date DESC
    """, {"me": me, "section": section, "month": month, "status": status})
    recent = query("""
        SELECT student_name, task_date, task_type, hours_worked, status
        FROM v_task_week WHERE instructor_id = %s AND status <> 'Pending'
        ORDER BY approved_at DESC LIMIT 5
    """, (me,))
    my_sections = query("SELECT section_id, course_code FROM course_section WHERE instructor_id = %s ORDER BY section_id", (me,))
    months = query("""
        SELECT w.month_name, MIN(w.start_date) AS first_day
        FROM semester_week w JOIN semester s ON s.semester_id = w.semester_id AND s.is_active
        GROUP BY w.month_name ORDER BY first_day DESC
    """)
    total = sum(r["hours_worked"] for r in rows)
    return render_template("faculty/tasks.html", rows=rows, recent=recent, my_sections=my_sections, months=months,
                           section=section, month=month, status=status, total=total)
