# auth.py
# login check for each page + the sidebar links for each role

from functools import wraps
from flask import session, redirect, url_for, flash
from db import query_one

# where each role lands after logging in
HOME = {
    "Student": "student.dashboard",
    "Faculty": "faculty.my_tas",
    "Department Assistant": "da.manage_tas",
    "Admin": "admin.overview",
}


def role_required(role):
    """put @role_required("Faculty") on a page so only that role can open it"""
    def deco(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if "role" not in session:
                flash("Please log in first.", "error")
                return redirect(url_for("login"))
            if session["role"] != role:
                flash("You don't have access to that page.", "error")
                return redirect(url_for(HOME[session["role"]]))
            return view(*args, **kwargs)
        return wrapper
    return deco


def nav_for(role):
    # (label, page, icon, badge count)
    if role == "Student":
        return [("Dashboard", "student.dashboard", "home", None),
                ("Apply for TA", "student.apply", "plus", None),
                ("My Applications", "student.applications", "list", None),
                ("Log Task", "student.log_task", "clock", None)]
    if role == "Faculty":
        # little red numbers on the sidebar for things waiting for the teacher
        counts = query_one("""
            SELECT
              (SELECT COUNT(*) FROM ta_position p JOIN course_section cs ON cs.section_id = p.section_id
                WHERE cs.instructor_id = %(me)s AND p.status = 'Pending') AS apps,
              (SELECT COUNT(*) FROM task_log t JOIN course_section cs ON cs.section_id = t.section_id
                WHERE cs.instructor_id = %(me)s AND t.status = 'Pending') AS tasks
        """, {"me": session["user_id"]})
        return [("My TAs", "faculty.my_tas", "users", None),
                ("Applications", "faculty.applications", "inbox", counts["apps"] or None),
                ("Task Approvals", "faculty.tasks", "check", counts["tasks"] or None)]
    if role == "Department Assistant":
        return [("Manage TAs", "da.manage_tas", "users", None),
                ("Bulk Upload", "da.bulk_upload", "upload", None),
                ("Finance Export", "da.finance_export", "money", None)]
    if role == "Admin":
        return [("Overview", "admin.overview", "chart", None),
                ("Semester Calendar", "admin.calendar", "cal", None),
                ("Users", "admin.users", "users", None),
                ("Courses & Sections", "admin.courses", "book", None)]
    return []
