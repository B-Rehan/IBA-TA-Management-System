# routes/da.py
# department assistant pages: manage TAs, bulk upload, finance export

import csv, io, json
from datetime import datetime
from flask import Blueprint, render_template, request, redirect, url_for, session, send_file, flash
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from auth import role_required
from db import query, query_one, run, get_db, friendly_error
import psycopg

bp = Blueprint("da", __name__, url_prefix="/department")


# ---------- UC-09 / UC-11 manage TAs ----------
@bp.route("/", methods=["GET", "POST"])
@role_required("Department Assistant")
def manage_tas():
    if request.method == "POST":
        erp, section = request.form["erp"].strip(), request.form["section_id"].strip()
        if request.form["action"] == "add":
            # BR-29: the DA can add ANY student as a TA, even if they don't meet the requirements.
            # same procedure as bulk upload, with one row. weekly hours come from the department,
            # the 20 hrs a week limit still applies
            if not (erp.isdigit() and section.isdigit()):
                flash("ERP and class ID must be numbers.", "error")
            else:
                row = {"erp": int(erp), "section_id": int(section)}
                if request.form.get("hourly_rate"):
                    row["rate"] = float(request.form["hourly_rate"])
                run("CALL sp_bulk_assign_tas(%s, %s)", (session["user_id"], json.dumps([row])),
                    success=f"ERP {erp} added as a TA for class {section}.")
        elif request.form["action"] == "save":
            # weekly hours are set by the department, so only the rate can be changed here
            run("UPDATE ta_position SET hourly_rate = %s WHERE erp = %s AND section_id = %s",
                (request.form["hourly_rate"], erp, section),
                success=f"Updated the rate for ERP {erp}.")
        elif request.form["action"] == "remove":
            # procedure decides: delete if no tasks, else mark Removed (BR-20). it sends a NOTICE saying which
            run("CALL sp_remove_ta(%s, %s)", (erp, section))
        return redirect(url_for("da.manage_tas"))

    q = request.args.get("q", "").strip()
    course = request.args.get("course", "")
    status = request.args.get("status", "Approved")
    editing = request.args.get("edit", "")
    tas = query("""
        SELECT v.*, v.approved_hours + v.pending_hours AS logged
        FROM v_ta_hours_summary v
        JOIN semester s ON s.semester_id = v.semester_id AND s.is_active
        WHERE v.department_id = %(dept)s
          AND v.status IN ('Approved', 'Removed')
          AND (%(status)s = 'All' OR v.status = %(status)s)
          AND (%(course)s = '' OR v.course_code = %(course)s)
          AND (%(q)s = '' OR v.student_name ILIKE %(like)s OR v.erp::text = %(q)s)
        ORDER BY v.status, v.section_id, v.student_name
    """, {"dept": session["dept"], "status": status, "course": course, "q": q, "like": f"%{q}%"})
    summary = query_one("""
        SELECT COUNT(*) FILTER (WHERE v.status = 'Approved') AS active,
               COUNT(*) FILTER (WHERE v.status = 'Removed') AS removed,
               COALESCE(SUM(v.assigned_hours) FILTER (WHERE v.status = 'Approved'), 0) AS assigned,
               COALESCE(SUM(v.approved_hours + v.pending_hours) FILTER (WHERE v.status = 'Approved'), 0) AS logged
        FROM v_ta_hours_summary v JOIN semester s ON s.semester_id = v.semester_id AND s.is_active
        WHERE v.department_id = %s
    """, (session["dept"],))
    courses = query("SELECT course_code FROM course WHERE department_id = %s ORDER BY course_code", (session["dept"],))
    dept = query_one("SELECT dept_name, ta_weekly_hours FROM department WHERE department_id = %s", (session["dept"],))
    return render_template("da/manage_tas.html", tas=tas, summary=summary, courses=courses, dept=dept,
                           q=q, course=course, status=status, editing=editing)


# ---------- UC-10 bulk upload ----------
def parse_rows(text):
    """turns 'erp, section_id, rate' lines (or a csv file) into a list of dicts
    (no hours column anymore, weekly hours come from the department)"""
    rows = []
    for line in csv.reader(io.StringIO(text)):
        cells = [c.strip() for c in line if c.strip() != ""]
        if not cells or not cells[0].isdigit():   # skips empty lines and a header row
            continue
        r = {"erp": cells[0], "section_id": cells[1] if len(cells) > 1 else "",
             "rate": cells[2] if len(cells) > 2 else ""}
        rows.append(r)
    return rows


def check_rows(rows):
    """a preview check before uploading so the DA can fix mistakes.
    the real rules are still enforced by the procedure + triggers when uploading"""
    for r in rows:
        r["errors"] = []
        if not (r["erp"].isdigit() and r["section_id"].isdigit()):
            r["errors"].append("ERP and class ID must be numbers")
            continue
        st = query_one("SELECT full_name, cgpa, current_semester, disciplinary_action FROM student WHERE erp = %s",
                       (int(r["erp"]),))
        r["student"] = st["full_name"] if st else None
        # just a heads up for the DA, it doesn't block the upload (DA can add anyone, BR-29)
        r["meets"] = bool(st and st["cgpa"] is not None and st["cgpa"] >= 3 and (st["current_semester"] or 0) >= 5
                          and st["disciplinary_action"] is False)
        if not st:
            r["errors"].append(f"ERP {r['erp']} does not exist")
        sec = query_one("""
            SELECT cs.course_code, c.department_id, d.ta_weekly_hours FROM course_section cs
            JOIN course c ON c.course_code = cs.course_code
            JOIN department d ON d.department_id = c.department_id
            JOIN semester s ON s.semester_id = cs.semester_id AND s.is_active
            WHERE cs.section_id = %s
        """, (int(r["section_id"]),))
        r["course"] = sec["course_code"] if sec else None
        r["hours"] = sec["ta_weekly_hours"] if sec else None
        if not sec:
            r["errors"].append(f"Class {r['section_id']} is not in the active semester")
        elif sec["department_id"] != session["dept"]:
            r["errors"].append(f"Class {r['section_id']} belongs to another department")
        if r["rate"]:
            try:
                float(r["rate"])
            except ValueError:
                r["errors"].append("Rate must be a number")
    return rows


@bp.route("/bulk-upload", methods=["GET", "POST"])
@role_required("Department Assistant")
def bulk_upload():
    rows, text = [], ""
    if request.method == "POST":
        if request.form.get("step") == "upload":
            # send the whole list to the procedure as JSON. if ANY row breaks a rule, nothing is saved
            data = json.loads(request.form["rows_json"])
            payload = [{"erp": int(r["erp"]), "section_id": int(r["section_id"]),
                        **({"rate": float(r["rate"])} if r["rate"] else {})} for r in data]
            if run("CALL sp_bulk_assign_tas(%s, %s)", (session["user_id"], json.dumps(payload))):
                return redirect(url_for("da.manage_tas"))
            text = request.form.get("text", "")
        else:
            f = request.files.get("csv_file")
            text = f.read().decode("utf-8-sig") if f and f.filename else request.form.get("text", "")
        rows = check_rows(parse_rows(text))
        if not rows and request.form.get("step") != "upload":
            flash("No rows found. Use: erp, section_id, rate (rate is optional)", "error")
    bad = sum(1 for r in rows if r["errors"])
    clean = [{k: r[k] for k in ("erp", "section_id", "rate")} for r in rows if not r["errors"]]
    return render_template("da/bulk_upload.html", rows=rows, text=text, bad=bad, clean_json=json.dumps(clean))


# ---------- UC-12 finance export ----------
@bp.route("/finance", methods=["GET", "POST"])
@role_required("Department Assistant")
def finance_export():
    dept = session["dept"]
    if request.method == "POST":
        # sp_finance_export returns the rows AND marks them exported in the same transaction
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM sp_finance_export(%s, %s)", (session["user_id"], dept))
                rows = cur.fetchall()
            conn.commit()
        except psycopg.Error as e:
            conn.rollback()
            flash(friendly_error(e), "error")
            return redirect(url_for("da.finance_export"))
        if not rows:
            flash("Nothing to export, all approved hours were already sent.", "info")
            return redirect(url_for("da.finance_export"))
        return send_file(make_excel(rows), as_attachment=True,
                         download_name=f"finance_export_{datetime.now():%Y-%m-%d_%H%M}.xlsx")

    rows = query("SELECT * FROM v_finance_report WHERE department_id = %s ORDER BY task_date", (dept,))
    past = query("""
        SELECT date_trunc('second', t.exported_at) AS exported_at, COUNT(*) AS tasks,
               SUM(t.hours_worked) AS hours, SUM(t.hours_worked * p.hourly_rate) AS amount
        FROM task_log t
        JOIN ta_position p     ON p.erp = t.erp AND p.section_id = t.section_id
        JOIN course_section cs ON cs.section_id = t.section_id
        JOIN course c          ON c.course_code = cs.course_code
        WHERE c.department_id = %s AND t.exported_at IS NOT NULL
        GROUP BY 1 ORDER BY 1 DESC
    """, (dept,))
    dept_row = query_one("SELECT dept_name FROM department WHERE department_id = %s", (dept,))
    return render_template("da/finance_export.html", rows=rows, past=past, dept=dept_row,
                           hours=sum(r["hours_worked"] for r in rows), amount=sum(r["amount_payable"] for r in rows))


def make_excel(rows):
    # builds the excel file finance gets (same columns the old manual export had + amount)
    wb = Workbook()
    ws = wb.active
    ws.title = "Approved hours"
    head = ["Task ID", "ERP", "Student", "Course", "Class ID", "Date", "Type", "Hours", "Rate (Rs)", "Amount (Rs)"]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="800020")
    for r in rows:
        ws.append([r["task_id"], r["erp"], r["student_name"], r["course_code"], r["section_id"], r["task_date"],
                   r["task_type"], float(r["hours_worked"]), float(r["hourly_rate"]), float(r["amount_payable"])])
    n = len(rows) + 1
    ws.append(["", "", "", "", "", "", "Total", f"=SUM(H2:H{n})", "", f"=SUM(J2:J{n})"])
    ws.cell(row=n + 1, column=7).font = Font(bold=True)
    for col, w in zip("ABCDEFGHIJ", [9, 9, 20, 10, 9, 12, 14, 8, 10, 12]):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2, min_col=6, max_col=6):
        for c in row:
            c.number_format = "dd-mmm-yyyy"
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
