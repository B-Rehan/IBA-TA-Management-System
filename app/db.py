# db.py
# everything to do with talking to postgres is in here
# we use psycopg (v3) and write the SQL ourselves, no ORM

import os
import psycopg
from psycopg.rows import dict_row
from flask import g, flash

# connection string comes from the .env file (see .env.example)
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/ta_management")


def get_db():
    # one connection per request, stored in flask's g object
    if "db" not in g:
        g.db = psycopg.connect(DATABASE_URL, row_factory=dict_row)  # dict_row so we get row["column"]
        # NOTICEs from our procedures (like "TA had no tasks so the record was deleted")
        # get shown to the user as a message
        g.db.add_notice_handler(lambda n: flash(n.message_primary, "info"))
    return g.db


def close_db(e=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, params=None):
    # for SELECTs that return many rows
    with get_db().cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def query_one(sql, params=None):
    # for SELECTs that return one row (or None)
    with get_db().cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def run(sql, params=None, success=None):
    """runs an INSERT/UPDATE/DELETE/CALL and commits.
    if a trigger or constraint stops it, we rollback and show the error message.
    returns True if it worked."""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
        conn.commit()
        if success:
            flash(success, "success")
        return True
    except psycopg.Error as e:
        conn.rollback()
        flash(friendly_error(e), "error")
        return False


def run_many(statements, success=None):
    """runs a few statements in ONE transaction (all or nothing)"""
    conn = get_db()
    try:
        with conn.cursor() as cur:
            for sql, params in statements:
                cur.execute(sql, params)
        conn.commit()
        if success:
            flash(success, "success")
        return True
    except psycopg.Error as e:
        conn.rollback()
        flash(friendly_error(e), "error")
        return False


# some constraint errors from postgres look scary so we translate the common ones
FRIENDLY = {
    "ta_position_pkey": "You have already applied to this section.",
    "student_pkey": "A student with this ERP already exists.",
    "student_email_key": "That email is already used by another student.",
    "staff_email_key": "That email is already used by another staff member.",
    "uq_week": "That week number already exists for this month.",
    "one_active_semester": "Only one semester can be active at a time.",
    "course_section_pkey": "That class ID is already taken.",
    "course_pkey": "That course code already exists.",
    "department_dept_name_key": "That department already exists.",
    "department_dept_code_key": "That department code already exists.",
    "semester_semester_name_key": "A semester with that name already exists.",
    "chk_staff_dept": "Admins have no department; every other staff member needs one.",
    "task_log_hours_worked_check": "Hours must be more than 0 and at most 24.",
    "fk_task_position": "This TA has logged tasks, so they can't be deleted.",
    "chk_application_form": "Please fill in the whole application form.",
    "department_ta_weekly_hours_check": "TA hours a week must be more than 0 and at most 20.",
    "student_cgpa_check": "CGPA must be between 0 and 4.",
    "student_current_semester_check": "Semester must be between 1 and 12.",
    "ta_position_grade_check": "Pick a grade from the list.",
}


def friendly_error(e):
    diag = getattr(e, "diag", None)
    name = diag.constraint_name if diag else None
    if name in FRIENDLY:
        return FRIENDLY[name]
    # our own RAISE EXCEPTION messages from triggers/procedures are already readable
    if diag and diag.message_primary:
        return diag.message_primary
    return str(e)


def active_semester():
    return query_one("SELECT * FROM semester WHERE is_active")
