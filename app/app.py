# app.py
# main file - run with:  flask --app app run --debug
# sets up flask, the login page and registers the pages for each role

import os
from dotenv import load_dotenv

load_dotenv()  # reads .env so DATABASE_URL and SECRET_KEY are set before db.py is imported

from flask import Flask, render_template, request, redirect, url_for, session, flash
from db import query_one, close_db, active_semester
from auth import HOME, nav_for
from routes.student import bp as student_bp
from routes.faculty import bp as faculty_bp
from routes.da import bp as da_bp
from routes.admin import bp as admin_bp

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me")  # needed for sessions (login)
app.teardown_appcontext(close_db)

app.register_blueprint(student_bp)
app.register_blueprint(faculty_bp)
app.register_blueprint(da_bp)
app.register_blueprint(admin_bp)


# ---------- little helpers for the templates ----------
@app.template_filter("money")
def money(v):
    return "Rs {:,.0f}".format(v or 0)


@app.template_filter("hrs")
def hrs(v):
    return "{:.1f}".format(v or 0)


@app.template_filter("d")
def nice_date(v):
    # 2026-12-08 -> 8 Dec 2026
    return f"{v.day} {v.strftime('%b %Y')}" if v else "—"


@app.context_processor
def inject_layout():
    # every page needs the sidebar links + the active semester for the top pill
    role = session.get("role")
    return {"nav": nav_for(role) if role else [], "semester": active_semester() if role else None}


# ---------- login / logout ----------
@app.route("/", methods=["GET", "POST"])
def login():
    if session.get("role"):
        return redirect(url_for(HOME[session["role"]]))

    mode = request.values.get("mode", "student")  # student or staff tab
    if request.method == "POST":
        user_id = request.form.get("user_id", "").strip()
        password = request.form.get("password", "")

        if mode == "student":
            # crypt(typed password, stored hash) gives back the same hash only if the password is right
            if not user_id.isdigit():
                flash("ERP should be a number.", "error")
                return render_template("login.html", mode=mode)
            user = query_one("""
                SELECT erp, full_name FROM student
                WHERE erp = %s AND password_hash = crypt(%s, password_hash)
            """, (int(user_id), password))
            if user:
                session.clear()
                session.update(role="Student", user_id=user["erp"], name=user["full_name"])
                return redirect(url_for("student.dashboard"))
        else:
            user = query_one("""
                SELECT staff_id, full_name, role, department_id FROM staff
                WHERE email = %s AND is_active AND password_hash = crypt(%s, password_hash)
            """, (user_id.lower(), password))
            if user:
                session.clear()
                session.update(role=user["role"], user_id=user["staff_id"],
                               name=user["full_name"], dept=user["department_id"])
                return redirect(url_for(HOME[user["role"]]))

        flash("Wrong login details, please try again.", "error")
    return render_template("login.html", mode=mode)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


if __name__ == "__main__":
    app.run(debug=True)
