import os
import sqlite3
import smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage
from flask import Flask, render_template, request, redirect, url_for, session, flash, g, jsonify
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "change-this-secret-key")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV", "development") == "production",
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=30),
    PREFERRED_URL_SCHEME="https",
)

DATABASE = os.path.join(app.root_path, "database.db")
STATUS_TIMEOUT_SECONDS = 300
schema_initialized = False


def get_db():
    db = getattr(g, "_database", None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db


@app.teardown_appcontext
def close_db(error):
    db = getattr(g, "_database", None)
    if db is not None:
        db.close()


@app.before_request
def initialize_schema():
    global schema_initialized
    if not schema_initialized:
        ensure_schema()
        schema_initialized = True


def query_db(query, args=(), one=False):
    cur = get_db().execute(query, args)
    rows = cur.fetchall()
    cur.close()
    return rows[0] if one and rows else rows


def execute_db(query, args=()):
    conn = get_db()
    cur = conn.execute(query, args)
    conn.commit()
    cur.close()


def ensure_schema():
    try:
        conn = get_db()
        cur = conn.execute("PRAGMA table_info(attendance)")
        columns = [row[1] for row in cur.fetchall()]
        cur.close()
        if "period" not in columns:
            conn.execute(
                "ALTER TABLE attendance ADD COLUMN period TEXT NOT NULL DEFAULT 'Morning'"
            )
            conn.commit()

        cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='announcements'")
        table_exists = cur.fetchone() is not None
        cur.close()
        if not table_exists:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS announcements ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "title TEXT NOT NULL, "
                "content TEXT NOT NULL, "
                "created_by TEXT NOT NULL, "
                "created_at TEXT NOT NULL"
                ")"
            )
            conn.commit()
    except Exception:
        pass


def format_timestamp(timestamp):
    if not timestamp:
        return "N/A"
    try:
        dt = datetime.fromisoformat(timestamp)
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        return timestamp


def compute_status(last_activity):
    if not last_activity:
        return "Inactive"
    try:
        last = datetime.fromisoformat(last_activity)
    except ValueError:
        return "Inactive"
    return "Active" if datetime.utcnow() - last <= timedelta(seconds=STATUS_TIMEOUT_SECONDS) else "Inactive"


def get_attendance_by_date(date):
    rows = query_db(
        "SELECT student_id, period, status FROM attendance WHERE date = ?",
        [date],
    )
    attendance = {}
    for row in rows:
        attendance.setdefault(row["student_id"], {})[row["period"]] = row["status"]
    return attendance


def compose_parent_notification(student, attendance_by_period, date):
    if not attendance_by_period:
        return None

    def student_name():
        return student.get('name') or student.get('username')

    morning_absent = attendance_by_period.get("Morning") == "Absent"
    midday_absent = attendance_by_period.get("Midday") == "Absent"
    afternoon_absent = attendance_by_period.get("Afternoon") == "Absent"
    evening_absent = attendance_by_period.get("Evening") == "Absent"
    midday_present = attendance_by_period.get("Midday") == "Present"
    evening_present = attendance_by_period.get("Evening") == "Present"

    if morning_absent and midday_absent:
        return (
            f"Dear Parent, {student_name()} is absent from college/school in the morning section today ({date})."
        )
    if morning_absent and midday_present:
        return (
            f"Dear Parent, {student_name()} arrived late to college today ({date})."
        )
    if afternoon_absent and evening_absent:
        return (
            f"Dear Parent, {student_name()} is absent from college/school in the afternoon section today ({date})."
        )
    if afternoon_absent and evening_present:
        return (
            f"Dear Parent, {student_name()} arrived late to college in the afternoon section today ({date})."
        )

    return None


def get_latest_activity(student_id):
    return query_db(
        "SELECT * FROM activity_logs WHERE student_id = ? ORDER BY login_time DESC LIMIT 1",
        [student_id],
        one=True,
    )


def send_announcement_email(subject, body, recipients):
    smtp_server = os.environ.get("SMTP_SERVER", "smtp.gmail.com")
    smtp_port = int(os.environ.get("SMTP_PORT", 587))
    email_user = os.environ.get("EMAIL_USER")
    email_password = os.environ.get("EMAIL_PASSWORD")
    if not email_user or not email_password:
        return False

    message = EmailMessage()
    message["From"] = email_user
    message["To"] = ", ".join(recipients)
    message["Subject"] = subject
    message.set_content(body)

    try:
        with smtplib.SMTP(smtp_server, smtp_port) as server:
            server.starttls()
            server.login(email_user, email_password)
            server.send_message(message)
        return True
    except Exception:
        return False


def refresh_activity(student_id):
    now = datetime.utcnow().isoformat()
    log = get_latest_activity(student_id)
    if log:
        execute_db(
            "UPDATE activity_logs SET last_activity = ?, status = ? WHERE id = ?",
            [now, "Active", log["id"]],
        )
    else:
        execute_db(
            "INSERT INTO activity_logs (student_id, login_time, last_activity, status) VALUES (?, ?, ?, ?)",
            [student_id, now, now, "Active"],
        )


def login_required(role=None):
    if "user_id" not in session:
        return False
    if role:
        if isinstance(role, (tuple, list)):
            return session.get("role") in role
        return session.get("role") == role
    return True


@app.before_request
def before_request():
    if request.endpoint in ("static", None):
        return
    if login_required(role=("student", "cr")) and request.endpoint not in ("logout", "login", "login_role", "index"):
        refresh_activity(session["user_id"])


@app.after_request
def set_security_headers(response):
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


@app.route("/")
def index():
    if "user_id" in session:
        if session.get("role") in ("student", "cr"):
            return redirect(url_for("dashboard"))
        elif session.get("role") == "teacher":
            return redirect(url_for("teacher"))
        elif session.get("role") == "admin":
            return redirect(url_for("admin"))
    return render_template("role_selection.html")


@app.route("/login", methods=["GET", "POST"])
@app.route("/login/<role>", methods=["GET", "POST"])
def login_role(role=None):
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        user = query_db("SELECT * FROM users WHERE username = ?", [username], one=True)

        if not user:
            flash("Invalid username or password", "error")
            return redirect(url_for("login_role", role=role))

        if not check_password_hash(user["password"], password):
            flash("Invalid username or password", "error")
            return redirect(url_for("login_role", role=role))

        # Verify role matches if provided
        if role and user["role"] != role:
            flash(f"This account is registered as {user['role']}, not {role}", "error")
            return redirect(url_for("login_role", role=role))

        # Check if student or class representative is approved
        if user["role"] in ("student", "cr") and not user["is_approved"]:
            flash("Your account is pending admin approval. Please wait for confirmation.", "warning")
            return redirect(url_for("login_role", role=role))

        session.permanent = True
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["role"] = user["role"]
        session["name"] = user["name"]

        if user["role"] in ("student", "cr"):
            refresh_activity(user["id"])
            return redirect(url_for("dashboard"))
        elif user["role"] == "teacher":
            return redirect(url_for("teacher"))
        elif user["role"] == "admin":
            return redirect(url_for("admin"))

    # Route to appropriate login template based on role
    if role in ("student", "cr"):
        return render_template("login_student.html")
    elif role == "teacher":
        return render_template("login_teacher.html")
    elif role == "admin":
        return render_template("login_admin.html")
    else:
        return redirect(url_for("index"))


@app.route("/login_old", methods=["GET", "POST"])
def login():
    # Legacy route - redirect to role selection
    return redirect(url_for("index"))


@app.route("/dashboard")
def dashboard():
    if not login_required(role="student"):
        flash("Please log in as a student to view the dashboard.", "error")
        return redirect(url_for("login"))

    student_id = session["user_id"]
    attendance_records = query_db(
        "SELECT date, period, status FROM attendance WHERE student_id = ? ORDER BY date DESC, period",
        [student_id],
    )
    activity = get_latest_activity(student_id)
    current_status = compute_status(activity["last_activity"] if activity else None)
    present_count = sum(1 for row in attendance_records if row["status"] == "Present")
    absent_count = sum(1 for row in attendance_records if row["status"] == "Absent")
    total_count = len(attendance_records)
    activity_display = {
        "login_time": format_timestamp(activity["login_time"]) if activity else "N/A",
        "last_activity": format_timestamp(activity["last_activity"]) if activity else "N/A",
    }

    attendance_chart = {
        "present": present_count,
        "absent": absent_count,
        "pending": max(0, total_count - present_count - absent_count),
    }
    total_chart = attendance_chart["present"] + attendance_chart["absent"] + attendance_chart["pending"]
    if total_chart:
        attendance_chart["present_pct"] = round(attendance_chart["present"] / total_chart * 100)
        attendance_chart["absent_pct"] = round(attendance_chart["absent"] / total_chart * 100)
        attendance_chart["pending_pct"] = round(attendance_chart["pending"] / total_chart * 100)
    else:
        attendance_chart["present_pct"] = 0
        attendance_chart["absent_pct"] = 0
        attendance_chart["pending_pct"] = 0

    return render_template(
        "dashboard.html",
        attendance_records=attendance_records,
        activity=activity_display,
        status=current_status,
        attendance_chart=attendance_chart,
    )


@app.route("/teacher", methods=["GET", "POST"])
def teacher():
    if not login_required(role="teacher"):
        flash("Please log in as a teacher to access the teacher panel.", "error")
        return redirect(url_for("login"))

    students = query_db(
        "SELECT id, username, name, mobile FROM users WHERE role = 'student' ORDER BY username"
    )
    sessions = ["Morning", "Midday", "Afternoon", "Evening"]
    selected_period = request.values.get("period", sessions[0])
    if selected_period not in sessions:
        selected_period = sessions[0]

    today = datetime.utcnow().date().isoformat()

    if request.method == "POST":
        selected_period = request.form.get("period", selected_period)
        for student in students:
            student_id = student["id"] if isinstance(student, dict) or hasattr(student, "keys") else student[0]
            status = request.form.get(f"status_{student_id}", "Absent")
            existing = query_db(
                "SELECT id FROM attendance WHERE student_id = ? AND date = ? AND period = ?",
                [student_id, today, selected_period],
                one=True,
            )
            if existing:
                execute_db(
                    "UPDATE attendance SET status = ? WHERE id = ?",
                    [status, existing["id"]],
                )
            else:
                execute_db(
                    "INSERT INTO attendance (student_id, date, period, status) VALUES (?, ?, ?, ?)",
                    [student_id, today, selected_period, status],
                )

        flash(f"Attendance taken for the {selected_period} session on {today}.", "success")
        return redirect(url_for("teacher", period=selected_period))

    attendance_rows = query_db(
        "SELECT student_id, status FROM attendance WHERE date = ? AND period = ?",
        [today, selected_period],
    )
    attendance_map = {row["student_id"]: row["status"] for row in attendance_rows}
    present_count = sum(1 for status in attendance_map.values() if status == "Present")
    absent_count = sum(1 for status in attendance_map.values() if status == "Absent")

    daily_attendance = get_attendance_by_date(today)
    notifications = []
    for student in students:
        student_attendance = daily_attendance.get(student["id"], {})
        message = compose_parent_notification(student, student_attendance, today)
        if message and student.get("mobile"):
            notifications.append(
                {
                    "student": student["username"],
                    "mobile": student["mobile"],
                    "message": message,
                }
            )

    return render_template(
        "teacher.html",
        students=students,
        sessions=sessions,
        selected_period=selected_period,
        today=today,
        attendance_map=attendance_map,
        present_count=present_count,
        absent_count=absent_count,
        notifications=notifications,
    )


@app.route("/admin")
def admin():
    if not login_required(role="admin"):
        flash("Admin login required", "error")
        return redirect(url_for("login"))

    students_rows = query_db(
        """
        SELECT u.id, u.username,
               COALESCE(al.login_time, '') AS login_time,
               COALESCE(al.last_activity, '') AS last_activity,
               COALESCE(al.status, 'Inactive') AS status
        FROM users u
        LEFT JOIN (
            SELECT * FROM activity_logs
            WHERE id IN (
                SELECT MAX(id) FROM activity_logs GROUP BY student_id
            )
        ) al ON u.id = al.student_id
        WHERE u.role = 'student'
        ORDER BY u.username
        """
    )

    students = []
    status_summary = {"Active": 0, "Inactive": 0}
    for student in students_rows:
        active_status = compute_status(student["last_activity"])
        students.append(
            {
                "id": student["id"],
                "username": student["username"],
                "login_time": format_timestamp(student["login_time"]),
                "last_activity": format_timestamp(student["last_activity"]),
                "status": active_status,
            }
        )
        status_summary[active_status] += 1

    all_attendance = query_db(
        """
        SELECT a.id, u.username AS student_name, a.date, a.period, a.status
        FROM attendance a
        JOIN users u ON a.student_id = u.id
        ORDER BY a.date DESC, a.period, u.username
        """
    )

    return render_template(
        "admin.html",
        students=students,
        attendance_records=all_attendance,
        status_summary=status_summary,
    )


@app.route("/admin/announcements", methods=["GET", "POST"])
def admin_announcements():
    if not login_required(role="admin"):
        flash("Admin login required", "error")
        return redirect(url_for("login"))

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()

        if not title or not content:
            flash("Announcement title and content are required.", "error")
            return redirect(url_for("admin_announcements"))

        execute_db(
            "INSERT INTO announcements (title, content, created_by, created_at) VALUES (?, ?, ?, ?)",
            [title, content, session.get("username", "admin"), datetime.utcnow().isoformat()],
        )

        recipients = [row["email"] for row in query_db(
            "SELECT email FROM users WHERE role IN ('student', 'cr') AND is_approved = 1 AND email IS NOT NULL AND email != ''",
        )]

        if recipients:
            email_sent = send_announcement_email(title, content, recipients)
            if email_sent:
                flash("Announcement created and emails sent successfully.", "success")
            else:
                flash("Announcement saved, but email delivery failed. Check SMTP settings.", "warning")
        else:
            flash("Announcement saved, but no active recipients were found.", "info")

        return redirect(url_for("admin_announcements"))

    announcements = query_db(
        "SELECT id, title, content, created_by, created_at FROM announcements ORDER BY created_at DESC"
    )

    return render_template("admin_announcements.html", announcements=announcements)


@app.route("/admin/users")
def admin_users():
    if not login_required(role="admin"):
        flash("Admin login required", "error")
        return redirect(url_for("login"))

    users = query_db(
        """
        SELECT id, username, role, roll_no, name, email, mobile, section, domain, is_approved
        FROM users
        WHERE role != 'admin'
        ORDER BY role, username
        """
    )

    role_counts = {"student": 0, "cr": 0, "teacher": 0}
    for user in users:
        if user["role"] in role_counts:
            role_counts[user["role"]] += 1

    return render_template(
        "admin_users.html",
        users=users,
        role_counts=role_counts,
        total_users=len(users),
    )


@app.route("/logout")
def logout():
    if "user_id" in session and session.get("role") == "student":
        execute_db(
            "UPDATE activity_logs SET status = ?, last_activity = ? "
            "WHERE id = (SELECT MAX(id) FROM activity_logs WHERE student_id = ?)",
            ["Inactive", datetime.utcnow().isoformat(), session["user_id"]],
        )
    session.clear()
    flash("You have been logged out successfully.", "success")
    return redirect(url_for("login"))


@app.route("/api/status")
def api_status():
    if not login_required(role="student"):
        return jsonify({"error": "Unauthorized"}), 401
    activity = get_latest_activity(session["user_id"])
    status = compute_status(activity["last_activity"] if activity else None)
    return jsonify(
        {
            "status": status,
            "last_activity": format_timestamp(activity["last_activity"]) if activity else "N/A",
            "login_time": format_timestamp(activity["login_time"]) if activity else "N/A",
        }
    )


@app.route("/admin/approvals", methods=["GET", "POST"])
def admin_approvals():
    if not login_required(role="admin"):
        flash("Admin login required", "error")
        return redirect(url_for("login"))

    if request.method == "POST":
        student_id = request.form.get("student_id")
        action = request.form.get("action")
        
        if action == "approve":
            execute_db("UPDATE users SET is_approved = 1 WHERE id = ?", [student_id])
            flash("Student account approved successfully", "success")
        elif action == "reject":
            execute_db("DELETE FROM users WHERE id = ?", [student_id])
            flash("Student account rejected and deleted", "info")
        
        return redirect(url_for("admin_approvals"))

    # Get pending students (not approved)
    pending_students = query_db(
        """
            SELECT id, username, roll_no, name, email, mobile, section, domain, role
            FROM users
            WHERE role IN ('student', 'cr') AND is_approved = 0
        """,
        [],
    )

    # Get approved students
    approved_students = query_db(
        """
            SELECT id, username, roll_no, name, email, mobile, section, domain, role
            FROM users
            WHERE role IN ('student', 'cr') AND is_approved = 1
        """,
        [],
    )

    return render_template(
        "admin_approvals.html",
        pending_students=pending_students,
        approved_students=approved_students,
        pending_count=len(pending_students),
        approved_count=len(approved_students),
    )


@app.route("/admin/user/<int:user_id>", methods=["GET", "POST"])
def admin_user_profile(user_id):
    if not login_required(role="admin"):
        flash("Admin login required", "error")
        return redirect(url_for("login"))

    user = query_db(
        "SELECT id, username, role, roll_no, name, email, mobile, section, domain, is_approved FROM users WHERE id = ?",
        [user_id],
        one=True,
    )

    if not user:
        flash("User not found", "error")
        return redirect(url_for("admin_approvals"))

    if request.method == "POST":
        new_role = request.form.get("role")
        is_approved = 1 if request.form.get("is_approved") == "1" else 0

        if new_role not in ("student", "teacher", "admin", "cr"):
            new_role = user["role"]

        execute_db(
            "UPDATE users SET role = ?, is_approved = ? WHERE id = ?",
            [new_role, is_approved, user_id],
        )
        flash("User profile updated successfully", "success")
        return redirect(url_for("admin_user_profile", user_id=user_id))

    return render_template("admin_user_profile.html", user=user)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()
        confirm_password = request.form.get("confirm_password", "").strip()
        role = request.form.get("role", "student")

        if role in ("student", "cr"):
            roll_no = request.form.get("roll_no", "").strip()
            name = request.form.get("name", "").strip()
            mobile = request.form.get("mobile", "").strip()
            email = request.form.get("email", "").strip()
            section = request.form.get("section", "").strip()
            domain = request.form.get("domain", "").strip()
        else:
            roll_no = name = mobile = email = section = domain = None

        if not username or not password:
            flash("Username and password are required", "error")
            return redirect(url_for("register"))

        if password != confirm_password:
            flash("Passwords do not match", "error")
            return redirect(url_for("register"))

        if len(password) < 6:
            flash("Password must be at least 6 characters long", "error")
            return redirect(url_for("register"))

        existing_user = query_db("SELECT id FROM users WHERE username = ?", [username], one=True)
        if existing_user:
            flash("Username already exists. Please choose a different one.", "error")
            return redirect(url_for("register"))

        if role in ("student", "cr"):
            if not all([roll_no, name, mobile, email, section, domain]):
                flash("All registration fields are required", "error")
                return redirect(url_for("register"))

            existing_roll = query_db("SELECT id FROM users WHERE roll_no = ?", [roll_no], one=True)
            if existing_roll:
                flash("Roll number already registered", "error")
                return redirect(url_for("register"))

        hashed_password = generate_password_hash(password)
        try:
            if role in ("student", "cr"):
                execute_db(
                    "INSERT INTO users (username, password, role, roll_no, name, mobile, email, section, domain, is_approved) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [username, hashed_password, role, roll_no, name, mobile, email, section, domain, 0],
                )
                flash("Account created! Your registration is pending admin approval.", "success")
            else:
                execute_db(
                    "INSERT INTO users (username, password, role) VALUES (?, ?, ?)",
                    [username, hashed_password, role],
                )
                flash("Account created successfully! Please log in.", "success")
            return redirect(url_for("index"))
        except Exception:
            flash("Error creating account. Please try again.", "error")
            return redirect(url_for("register"))

    return render_template("register.html")


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        user = query_db("SELECT id FROM users WHERE username = ?", [username], one=True)

        if not user:
            flash("If this account exists, you will receive reset instructions.", "info")
            return redirect(url_for("login"))

        flash("Password reset instructions have been sent. Please contact your administrator.", "success")
        return redirect(url_for("login"))

    return render_template("forgot_password.html")


@app.route("/help")
def help():
    return render_template("help.html")


@app.route("/edit-attendance/<int:record_id>", methods=["GET", "POST"])
def edit_attendance(record_id):
    if not login_required(role="admin"):
        flash("Only admins can edit attendance records", "error")
        return redirect(url_for("login"))

    record = query_db(
        """
        SELECT a.id, u.username AS student_name, a.date, a.period, a.status
        FROM attendance a
        JOIN users u ON a.student_id = u.id
        WHERE a.id = ?
        """,
        [record_id],
        one=True,
    )

    if not record:
        flash("Attendance record not found", "error")
        return redirect(url_for("admin"))

    if request.method == "POST":
        new_status = request.form.get("status", "").strip()
        
        if new_status not in ["Present", "Absent", "Leave"]:
            flash("Invalid status selected", "error")
            return redirect(url_for("edit_attendance", record_id=record_id))

        try:
            execute_db(
                "UPDATE attendance SET status = ? WHERE id = ?",
                [new_status, record_id],
            )
            flash(f"✓ Attendance record updated successfully to {new_status}", "success")
            return redirect(url_for("admin"))
        except Exception as e:
            flash("Error updating record. Please try again.", "error")
            return redirect(url_for("edit_attendance", record_id=record_id))

    return render_template("edit_attendance.html", record=record)


if __name__ == "__main__":
    ensure_schema()
    app.run(debug=True)
