
from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash
)
import sqlite3
import os
from gmail_auth import send_otp_email as send_gmail_otp_email
from gmail_auth import send_transaction_email as send_transaction_alert
import smtplib
import base64
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from google_auth_oauthlib.flow import InstalledAppFlow
import secrets
from email.message import EmailMessage
from dotenv import load_dotenv

load_dotenv()
from datetime import date, timedelta
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["MAIL_SERVER"] = "smtp.gmail.com"
app.config["MAIL_PORT"] = 587
app.config["MAIL_USE_TLS"] = True
app.config["MAIL_USERNAME"] = os.getenv("MAIL_USERNAME")
app.config["MAIL_PASSWORD"] = os.getenv("MAIL_PASSWORD")
app.secret_key = os.environ.get(
    "SECRET_KEY", "flowbank-local-secret-change-before-deploy"
)
app.permanent_session_lifetime = timedelta(days=30)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "database", "flowbank.db")


# DATABASE CONNECTION
def get_db():
    os.makedirs(os.path.dirname(DATABASE), exist_ok=True)
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection

def send_otp_email(receiver_email, otp):
    msg = EmailMessage()
    msg["Subject"] = "FLOWBANK - Password Reset OTP"
    msg["From"] = app.config["MAIL_USERNAME"]
    msg["To"] = receiver_email

    msg.set_content(
        f"""
Hello,

Your FLOWBANK password reset OTP is: {otp}

This OTP is valid for 5 minutes.

If you did not request this, ignore this email.

FLOWBANK Team
"""
    )

    with smtplib.SMTP(
        app.config["MAIL_SERVER"],
        app.config["MAIL_PORT"],
        timeout=30
    ) as server:
        server.ehlo()
        server.starttls()
        server.ehlo()

        server.login(
            app.config["MAIL_USERNAME"],
            app.config["MAIL_PASSWORD"],
            initial_response_ok=False
        )

        server.send_message(msg)


def current_user_id():
    return session.get("user_id")
# FORGOT PASSWORD - SEND OTP
@app.route("/forgot_password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()

        connection = get_db()
        user = connection.execute(
            "SELECT id FROM users WHERE email=?", (email,)
        ).fetchone()
        connection.close()

        if not user:
            flash("If this email is registered, an OTP will be sent.", "info")
            return redirect(url_for("forgot_password"))

        otp = str(secrets.randbelow(900000) + 100000)

        try:
            send_gmail_otp_email(email, otp)

            session["reset_email"] = email
            session["reset_otp_hash"] = generate_password_hash(otp)
            session["reset_otp_expiry"] = (
                date.today().isoformat()
            )
            session["reset_otp_time"] = __import__("time").time()

            return redirect(url_for("verify_otp"))

        except Exception:
            app.logger.exception("OTP email sending failed")
            flash("Unable to send OTP. Please check email configuration.", "error")

    return render_template("forgot_password.html")
# VERIFY OTP
@app.route("/verify_otp", methods=["GET", "POST"])
def verify_otp():
    import time

    if "reset_email" not in session:
        return redirect(url_for("forgot_password"))

    if request.method == "POST":
        entered_otp = request.form.get("otp", "").strip()

        otp_hash = session.get("reset_otp_hash")
        otp_time = session.get("reset_otp_time", 0)

        if time.time() - otp_time > 300:
            session.pop("reset_email", None)
            session.pop("reset_otp_hash", None)
            session.pop("reset_otp_time", None)
            flash("OTP expired. Please request a new OTP.", "error")
            return redirect(url_for("forgot_password"))

        if otp_hash and check_password_hash(otp_hash, entered_otp):
            session["reset_verified"] = True
            session.pop("reset_otp_hash", None)
            session.pop("reset_otp_time", None)
            return redirect(url_for("reset_password"))

        flash("Invalid OTP. Please try again.", "error")

    return render_template("verify_otp.html")
# RESET PASSWORD
@app.route("/reset_password", methods=["GET", "POST"])
def reset_password():

    if not session.get("reset_verified") or not session.get("reset_email"):
        flash("Please verify your OTP first.", "error")
        return redirect(url_for("forgot_password"))

    if request.method == "POST":

        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "error")
            return render_template("reset_password.html")

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("reset_password.html")

        email = session["reset_email"]

        connection = get_db()

        connection.execute("""
            UPDATE users
            SET password_hash=?
            WHERE email=?
        """, (generate_password_hash(password), email))

        connection.commit()
        connection.close()

        session.clear()

        flash("Password reset successful! Please login.", "success")
        return redirect(url_for("login"))

    return render_template("reset_password.html")


# LOGIN REQUIRED DECORATOR
def login_required(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        if not current_user_id():
            flash("Please login to continue.", "warning")
            return redirect(url_for("login"))
        return function(*args, **kwargs)
    return wrapper


# DATABASE INITIALIZATION AND SAFE MIGRATION
def init_db():
    connection = get_db()

    connection.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            description TEXT NOT NULL,
            amount REAL NOT NULL,
            status TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'Expense',
            expense_category TEXT NOT NULL DEFAULT 'Other'
        )
    """)

    connection.execute("""
        CREATE TABLE IF NOT EXISTS savings_goals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            goal_name TEXT NOT NULL,
            target_amount REAL NOT NULL,
            saved_amount REAL NOT NULL DEFAULT 0
        )
    """)

    # Add user_id to existing tables without deleting old records
    for table in ("transactions", "savings_goals"):
        columns = [
            row["name"] for row in connection.execute(
                f"PRAGMA table_info({table})"
            ).fetchall()
        ]
        if "user_id" not in columns:
            connection.execute(
                f"ALTER TABLE {table} ADD COLUMN user_id INTEGER"
            )

    # Rebuild budgets table to support separate budgets per user
    budget_columns = [
        row["name"] for row in connection.execute(
            "PRAGMA table_info(budgets)"
        ).fetchall()
    ]

    if not budget_columns:
        connection.execute("""
            CREATE TABLE budgets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                month TEXT NOT NULL,
                amount REAL NOT NULL,
                user_id INTEGER,
                UNIQUE(user_id, month)
            )
        """)
    elif "user_id" not in budget_columns:
        connection.execute("""
            CREATE TABLE budgets_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                month TEXT NOT NULL,
                amount REAL NOT NULL,
                user_id INTEGER,
                UNIQUE(user_id, month)
            )
        """)

        connection.execute("""
            INSERT INTO budgets_new (id, month, amount, user_id)
            SELECT id, month, amount, NULL FROM budgets
        """)

        connection.execute("DROP TABLE budgets")
        connection.execute("ALTER TABLE budgets_new RENAME TO budgets")

    # Add missing transaction columns from older versions
    transaction_columns = [
        row["name"] for row in connection.execute(
            "PRAGMA table_info(transactions)"
        ).fetchall()
    ]

    if "category" not in transaction_columns:
        connection.execute("""
            ALTER TABLE transactions
            ADD COLUMN category TEXT NOT NULL DEFAULT 'Expense'
        """)

    if "expense_category" not in transaction_columns:
        connection.execute("""
            ALTER TABLE transactions
            ADD COLUMN expense_category TEXT NOT NULL DEFAULT 'Other'
        """)

    connection.commit()
    connection.close()


# SPENDING PREDICTION
def calculate_spending_prediction(connection, user_id):
    monthly_data = connection.execute("""
        SELECT
            strftime('%Y-%m', date) AS month,
            SUM(amount) AS total
        FROM transactions
        WHERE category='Expense' AND user_id=?
        GROUP BY strftime('%Y-%m', date)
        ORDER BY month DESC
        LIMIT 3
    """, (user_id,)).fetchall()

    monthly_data = list(reversed(monthly_data))

    if monthly_data:
        average_expense = sum(row["total"] or 0 for row in monthly_data) / len(monthly_data)
    else:
        average_expense = 0

    spending_trend = "Insufficient Data"

    if len(monthly_data) >= 2:
        previous = monthly_data[-2]["total"] or 0
        latest = monthly_data[-1]["total"] or 0

        if latest > previous:
            spending_trend = "Increasing"
        elif latest < previous:
            spending_trend = "Decreasing"
        else:
            spending_trend = "Stable"

    recommendations = {
        "Increasing": "Your spending is increasing. Review non-essential expenses.",
        "Decreasing": "Great! Your spending is decreasing. Maintain your savings habits.",
        "Stable": "Your spending is stable. Continue monitoring your monthly expenses.",
        "Insufficient Data": "Add expenses across at least two different months to generate a spending trend."
    }

    return {
        "predicted_expense": average_expense,
        "average_expense": average_expense,
        "spending_trend": spending_trend,
        "monthly_data": monthly_data,
        "recommendation": recommendations[spending_trend]
    }


# HOME
@app.route("/")
def home():
    if current_user_id():
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


# REGISTER
@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user_id():
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not name or not email or not password:
            flash("Please fill in all required fields.", "error")
            return render_template("register.html")

        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "error")
            return render_template("register.html")

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("register.html")

        connection = get_db()

        existing = connection.execute(
            "SELECT id FROM users WHERE email=?", (email,)
        ).fetchone()

        if existing:
            connection.close()
            flash("This email is already registered. Please login.", "error")
            return redirect(url_for("login"))

        old_user_count = connection.execute(
            "SELECT COUNT(*) FROM users"
        ).fetchone()[0]

        cursor = connection.execute("""
            INSERT INTO users (name, email, password_hash)
            VALUES (?, ?, ?)
        """, (name, email, generate_password_hash(password)))

        new_user_id = cursor.lastrowid

        # Assign existing legacy records to the first registered account
        if old_user_count == 0:
            connection.execute(
                "UPDATE transactions SET user_id=? WHERE user_id IS NULL",
                (new_user_id,)
            )
            connection.execute(
                "UPDATE budgets SET user_id=? WHERE user_id IS NULL",
                (new_user_id,)
            )
            connection.execute(
                "UPDATE savings_goals SET user_id=? WHERE user_id IS NULL",
                (new_user_id,)
            )

        connection.commit()
        connection.close()

        session.clear()
        session["user_id"] = new_user_id
        session["user_name"] = name
        session.permanent = True

        flash("Your FLOWBANK account has been created successfully!", "success")
        return redirect(url_for("dashboard"))

    return render_template("register.html")


# LOGIN
@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user_id():
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        connection = get_db()
        user = connection.execute(
            "SELECT * FROM users WHERE email=?", (email,)
        ).fetchone()
        connection.close()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            session.permanent = True

            return redirect(url_for("dashboard"))

        flash("Invalid email or password.", "error")

    return render_template("login.html")


# LOGOUT
@app.route("/logout")
@login_required
def logout():
    session.clear()
    flash("You have been logged out successfully.", "success")
    return redirect(url_for("login"))


# DASHBOARD
@app.route("/dashboard")
@login_required
def dashboard():
    user_id = current_user_id()
    current_month = date.today().strftime("%Y-%m")
    connection = get_db()

    records = connection.execute("""
        SELECT * FROM transactions
        WHERE user_id=?
        ORDER BY id DESC
    """, (user_id,)).fetchall()

    income = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Income' AND user_id=?
    """, (user_id,)).fetchone()[0]

    expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Expense' AND user_id=?
    """, (user_id,)).fetchone()[0]

    budget_record = connection.execute("""
        SELECT amount FROM budgets
        WHERE month=? AND user_id=?
    """, (current_month, user_id)).fetchone()

    monthly_expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Expense' AND date LIKE ? AND user_id=?
    """, (current_month + "%", user_id)).fetchone()[0]

    prediction = calculate_spending_prediction(connection, user_id)
    connection.close()

    savings = income - expenses
    budget_amount = budget_record["amount"] if budget_record else 0
    remaining_budget = budget_amount - monthly_expenses

    budget_percentage = (
        monthly_expenses / budget_amount * 100
        if budget_amount > 0 else 0
    )

    if budget_amount <= 0:
        budget_status = "Set your monthly budget"
    elif budget_percentage >= 100:
        budget_status = "Budget Exceeded!"
    elif budget_percentage >= 80:
        budget_status = "Budget Almost Reached!"
    else:
        budget_status = "Within Budget"

    return render_template(
        "dashboard.html",
        records=records,
        income=income,
        expenses=expenses,
        savings=savings,
        budget_amount=budget_amount,
        monthly_expenses=monthly_expenses,
        remaining_budget=remaining_budget,
        budget_percentage=budget_percentage,
        budget_status=budget_status,
        predicted_expense=prediction["predicted_expense"],
        average_expense=prediction["average_expense"],
        spending_trend=prediction["spending_trend"],
        monthly_data=prediction["monthly_data"],
        recommendation=prediction["recommendation"]
    )


# TRANSACTIONS
@app.route("/transactions", methods=["GET", "POST"])
@login_required
def transactions():
    user_id = current_user_id()

    if request.method == "POST":
        try:
            date_value = request.form["date"]
            description = request.form["description"].strip()
            amount = float(request.form["amount"])
            category = request.form.get("category", "Expense")
            expense_category = request.form.get("expense_category", "Other")

            if amount <= 0 or not description:
                flash("Enter a valid description and amount.", "error")
                return redirect(url_for("transactions"))

            if category not in ("Income", "Expense"):
                category = "Expense"

            connection = get_db()
            connection.execute("""
                INSERT INTO transactions
                (date, description, amount, status, category, expense_category, user_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                date_value, description, amount, "Completed",
                category, expense_category, user_id
            ))
            connection.commit()

            user = connection.execute(
                "SELECT name, email FROM users WHERE id=?",
                (user_id,)
            ).fetchone()

            connection.close()

            try:
                send_transaction_alert(
                    user["email"],
                    user["name"],
                    description,
                    amount,
                    category,
                    date_value
                )
                flash(
                    "Transaction added successfully. Email alert sent!",
                    "success"
                )
            except Exception:
                app.logger.exception("Transaction email alert failed")
                flash(
                    "Transaction added successfully, but email alert could not be sent.",
                    "warning"
                )
        except (ValueError, KeyError):
            flash("Please enter valid transaction details.", "error")

        return redirect(url_for("transactions"))

    category_filter = request.args.get("category", "All")
    search_query = request.args.get("search", "").strip()

    connection = get_db()

    if category_filter == "All":
        records = connection.execute("""
            SELECT * FROM transactions
            WHERE user_id=? AND description LIKE ?
            ORDER BY id DESC
        """, (user_id, "%" + search_query + "%")).fetchall()
    else:
        records = connection.execute("""
            SELECT * FROM transactions
            WHERE user_id=? AND category=? AND description LIKE ?
            ORDER BY id DESC
        """, (user_id, category_filter, "%" + search_query + "%")).fetchall()

    connection.close()
    return render_template("transactions.html", records=records)


# ANALYTICS
@app.route("/analytics")
@login_required
def analytics():
    connection = get_db()
    user_id = current_user_id()

    income = connection.execute("""
        SELECT COALESCE(SUM(amount), 0) FROM transactions
        WHERE category='Income' AND user_id=?
    """, (user_id,)).fetchone()[0]

    expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0) FROM transactions
        WHERE category='Expense' AND user_id=?
    """, (user_id,)).fetchone()[0]

    connection.close()

    return render_template(
        "analytics.html",
        income=income,
        expenses=expenses,
        savings=income - expenses
    )


# EXPENSE BREAKDOWN
@app.route("/expense_breakdown")
@login_required
def expense_breakdown():
    connection = get_db()
    user_id = current_user_id()

    category_data = connection.execute("""
        SELECT expense_category, COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Expense' AND user_id=?
        GROUP BY expense_category
        ORDER BY SUM(amount) DESC
    """, (user_id,)).fetchall()

    total_expenses = sum(row[1] for row in category_data)
    highest_category = category_data[0][0] if category_data else "No expenses yet"
    highest_amount = category_data[0][1] if category_data else 0

    connection.close()

    return render_template(
        "expense_breakdown.html",
        category_data=category_data,
        total_expenses=total_expenses,
        highest_category=highest_category,
        highest_amount=highest_amount
    )


# BUDGET MANAGEMENT
@app.route("/budget", methods=["GET", "POST"])
@login_required
def budget():
    user_id = current_user_id()
    current_month = date.today().strftime("%Y-%m")

    if request.method == "POST":
        try:
            month = request.form["month"]
            amount = float(request.form["amount"])

            if amount <= 0:
                flash("Budget amount must be greater than zero.", "error")
                return redirect(url_for("budget"))

            connection = get_db()
            connection.execute("""
                INSERT INTO budgets (month, amount, user_id)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id, month)
                DO UPDATE SET amount=excluded.amount
            """, (month, amount, user_id))
            connection.commit()
            connection.close()

            return redirect(url_for("budget", month=month))
        except (ValueError, KeyError):
            flash("Please enter a valid budget amount.", "error")
            return redirect(url_for("budget"))

    month = request.args.get("month", current_month)
    connection = get_db()

    budget_record = connection.execute("""
        SELECT amount FROM budgets
        WHERE month=? AND user_id=?
    """, (month, user_id)).fetchone()

    monthly_expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Expense' AND date LIKE ? AND user_id=?
    """, (month + "%", user_id)).fetchone()[0]

    connection.close()

    budget_amount = budget_record["amount"] if budget_record else 0
    remaining_budget = budget_amount - monthly_expenses
    spending_percentage = (
        monthly_expenses / budget_amount * 100
        if budget_amount > 0 else 0
    )

    if budget_amount <= 0:
        budget_status = "Set your monthly budget"
    elif spending_percentage >= 100:
        budget_status = "Budget Exceeded!"
    elif spending_percentage >= 80:
        budget_status = "Warning: Budget almost reached!"
    else:
        budget_status = "Within Budget"

    return render_template(
        "budget.html",
        month=month,
        budget_amount=budget_amount,
        monthly_expenses=monthly_expenses,
        remaining_budget=remaining_budget,
        spending_percentage=spending_percentage,
        budget_status=budget_status
    )


# SAVINGS GOALS
@app.route("/savings_goals", methods=["GET", "POST"])
@login_required
def savings_goals():
    user_id = current_user_id()

    if request.method == "POST":
        try:
            goal_name = request.form["goal_name"].strip()
            target_amount = float(request.form["target_amount"])
            saved_amount = float(request.form.get("saved_amount", 0))

            if (
                not goal_name or target_amount <= 0
                or saved_amount < 0 or saved_amount > target_amount
            ):
                flash("Please enter valid savings goal details.", "error")
                return redirect(url_for("savings_goals"))

            connection = get_db()
            connection.execute("""
                INSERT INTO savings_goals
                (goal_name, target_amount, saved_amount, user_id)
                VALUES (?, ?, ?, ?)
            """, (goal_name, target_amount, saved_amount, user_id))
            connection.commit()
            connection.close()

            flash("Savings goal added successfully.", "success")
        except (ValueError, KeyError):
            flash("Please enter valid savings goal details.", "error")

        return redirect(url_for("savings_goals"))

    connection = get_db()
    goals = connection.execute("""
        SELECT * FROM savings_goals
        WHERE user_id=?
        ORDER BY id DESC
    """, (user_id,)).fetchall()
    connection.close()

    total_goals = len(goals)
    total_target = sum(goal["target_amount"] for goal in goals)
    total_saved = sum(goal["saved_amount"] for goal in goals)
    total_remaining = total_target - total_saved

    overall_progress = (
        total_saved / total_target * 100
        if total_target > 0 else 0
    )

    return render_template(
        "savings_goals.html",
        goals=goals,
        total_goals=total_goals,
        total_target=total_target,
        total_saved=total_saved,
        total_remaining=total_remaining,
        overall_progress=overall_progress
    )


# UPDATE SAVINGS GOAL
@app.route("/update_savings_goal/<int:id>", methods=["POST"])
@login_required
def update_savings_goal(id):
    user_id = current_user_id()

    try:
        saved_amount = float(request.form["saved_amount"])
    except (ValueError, KeyError):
        return redirect(url_for("savings_goals"))

    connection = get_db()
    goal = connection.execute("""
        SELECT target_amount FROM savings_goals
        WHERE id=? AND user_id=?
    """, (id, user_id)).fetchone()

    if goal and 0 <= saved_amount <= goal["target_amount"]:
        connection.execute("""
            UPDATE savings_goals SET saved_amount=?
            WHERE id=? AND user_id=?
        """, (saved_amount, id, user_id))
        connection.commit()

    connection.close()
    return redirect(url_for("savings_goals"))


# DELETE SAVINGS GOAL
@app.route("/delete_savings_goal/<int:id>", methods=["POST"])
@login_required
def delete_savings_goal(id):
    connection = get_db()
    connection.execute("""
        DELETE FROM savings_goals
        WHERE id=? AND user_id=?
    """, (id, current_user_id()))
    connection.commit()
    connection.close()
    return redirect(url_for("savings_goals"))


# MONTHLY REPORT
@app.route("/monthly_report")
@login_required
def monthly_report():
    connection = get_db()

    monthly_data = connection.execute("""
        SELECT
            strftime('%Y-%m', date) AS month,
            SUM(CASE WHEN category='Income' THEN amount ELSE 0 END) AS income,
            SUM(CASE WHEN category='Expense' THEN amount ELSE 0 END) AS expenses
        FROM transactions
        WHERE user_id=?
        GROUP BY strftime('%Y-%m', date)
        ORDER BY month DESC
    """, (current_user_id(),)).fetchall()

    connection.close()

    reports = []

    for row in monthly_data:
        income = row["income"] or 0
        expenses = row["expenses"] or 0

        reports.append({
            "month": row["month"],
            "income": income,
            "expenses": expenses,
            "savings": income - expenses
        })

    return render_template("monthly_report.html", reports=reports)


# DELETE TRANSACTION
@app.route("/delete_transaction/<int:id>")
@login_required
def delete_transaction(id):
    connection = get_db()
    connection.execute("""
        DELETE FROM transactions
        WHERE id=? AND user_id=?
    """, (id, current_user_id()))
    connection.commit()
    connection.close()
    return redirect(url_for("transactions"))


# EDIT TRANSACTION
@app.route("/edit_transaction/<int:id>", methods=["GET", "POST"])
@login_required
def edit_transaction(id):
    user_id = current_user_id()
    connection = get_db()

    if request.method == "POST":
        try:
            date_value = request.form["date"]
            description = request.form["description"].strip()
            amount = float(request.form["amount"])
            category = request.form.get("category", "Expense")
            expense_category = request.form.get("expense_category", "Other")

            if amount <= 0 or not description:
                connection.close()
                flash("Enter valid transaction details.", "error")
                return redirect(url_for("transactions"))

            connection.execute("""
                UPDATE transactions
                SET date=?, description=?, amount=?,
                    category=?, expense_category=?
                WHERE id=? AND user_id=?
            """, (
                date_value, description, amount,
                category, expense_category, id, user_id
            ))

            connection.commit()
            connection.close()
            return redirect(url_for("transactions"))

        except (ValueError, KeyError):
            connection.close()
            flash("Please enter valid transaction details.", "error")
            return redirect(url_for("transactions"))

    record = connection.execute("""
        SELECT * FROM transactions
        WHERE id=? AND user_id=?
    """, (id, user_id)).fetchone()

    connection.close()

    if record is None:
        return redirect(url_for("transactions"))

    return render_template("edit_transaction.html", record=record)


# AI INSIGHTS
@app.route("/insights")
@login_required
def insights():
    connection = get_db()
    user_id = current_user_id()

    income = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions WHERE category='Income' AND user_id=?
    """, (user_id,)).fetchone()[0]

    expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions WHERE category='Expense' AND user_id=?
    """, (user_id,)).fetchone()[0]

    connection.close()

    savings = income - expenses
    savings_rate = savings / income * 100 if income > 0 else 0

    if savings < 0:
        recommendation = "Your expenses are higher than your income. Reduce unnecessary spending."
    elif savings_rate < 20:
        recommendation = "Try to save at least 20% of your income every month."
    else:
        recommendation = "Great job! Maintain your savings habit and monitor your expenses."

    return render_template(
        "insights.html",
        income=income,
        expenses=expenses,
        savings=savings,
        savings_rate=savings_rate,
        recommendation=recommendation
    )


# AI SMART SPENDING PREDICTION
@app.route("/spending_prediction")
@login_required
def spending_prediction():
    connection = get_db()
    prediction = calculate_spending_prediction(
        connection, current_user_id()
    )
    connection.close()

    return render_template(
        "spending_prediction.html",
        predicted_expense=prediction["predicted_expense"],
        average_expense=prediction["average_expense"],
        spending_trend=prediction["spending_trend"],
        monthly_data=prediction["monthly_data"],
        recommendation=prediction["recommendation"]
    )


# FINANCIAL HEALTH
@app.route("/financial_health")
@login_required
def financial_health():
    connection = get_db()
    user_id = current_user_id()

    income = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Income' AND user_id=?
    """, (user_id,)).fetchone()[0]

    expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Expense' AND user_id=?
    """, (user_id,)).fetchone()[0]

    savings = income - expenses
    current_month = date.today().strftime("%Y-%m")

    budget_row = connection.execute("""
        SELECT amount FROM budgets
        WHERE month=? AND user_id=?
    """, (current_month, user_id)).fetchone()

    budget_amount = budget_row["amount"] if budget_row else 0

    monthly_expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Expense'
        AND strftime('%Y-%m', date)=? AND user_id=?
    """, (current_month, user_id)).fetchone()[0]

    connection.close()

    savings_rate = savings / income * 100 if income > 0 else 0
    savings_score = min(25, max(0, round(savings_rate / 40 * 25)))

    if income <= 0:
        expense_score = 0
    else:
        expense_ratio = expenses / income * 100
        if expense_ratio <= 50:
            expense_score = 25
        elif expense_ratio <= 70:
            expense_score = 20
        elif expense_ratio <= 85:
            expense_score = 15
        elif expense_ratio <= 100:
            expense_score = 10
        else:
            expense_score = 0

    if budget_amount <= 0:
        budget_score = 10
    else:
        budget_usage = monthly_expenses / budget_amount * 100
        if budget_usage <= 50:
            budget_score = 25
        elif budget_usage <= 75:
            budget_score = 20
        elif budget_usage <= 90:
            budget_score = 15
        elif budget_usage <= 100:
            budget_score = 10
        else:
            budget_score = 0

    if income <= 0:
        stability_score = 0
    elif savings_rate >= 20:
        stability_score = 25
    elif savings_rate >= 10:
        stability_score = 20
    elif savings > 0:
        stability_score = 15
    else:
        stability_score = 5

    score = (
        savings_score + expense_score
        + budget_score + stability_score
    )

    if score >= 80:
        health_status = "Excellent"
        health_message = "Your financial habits are looking strong!"
    elif score >= 60:
        health_status = "Good"
        health_message = "You are managing your finances well."
    elif score >= 40:
        health_status = "Fair"
        health_message = "There is room to improve your financial habits."
    else:
        health_status = "Needs Improvement"
        health_message = "Start building better savings and spending habits."

    if income <= 0:
        suggestion = "Add your income transactions to analyse your financial health."
    elif expenses > income:
        suggestion = "Your expenses are higher than your income. Try reducing unnecessary spending."
    elif budget_amount <= 0:
        suggestion = "Set a monthly budget to improve your financial management."
    elif monthly_expenses > budget_amount * 0.8:
        suggestion = "You are using more than 80% of your monthly budget. Control your spending."
    elif savings_rate < 20:
        suggestion = "Try saving at least 20% of your income every month."
    else:
        suggestion = "Great work! Continue saving regularly and tracking your expenses."

    return render_template(
        "financial_health.html",
        score=score,
        health_status=health_status,
        health_message=health_message,
        savings_score=savings_score,
        expense_score=expense_score,
        budget_score=budget_score,
        stability_score=stability_score,
        suggestion=suggestion
    )


# START APPLICATION
init_db()

if __name__ == "__main__":
    app.run(debug=True)

