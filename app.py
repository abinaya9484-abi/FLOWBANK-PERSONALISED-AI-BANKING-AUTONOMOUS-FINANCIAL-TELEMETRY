
from flask import Flask, render_template, request, redirect, url_for
import sqlite3
import os
from datetime import date

app = Flask(__name__)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DATABASE = os.path.join(BASE_DIR, "database", "flowbank.db")


# DATABASE CONNECTION
def get_db():
    os.makedirs(os.path.dirname(DATABASE), exist_ok=True)
    return sqlite3.connect(DATABASE)


# DATABASE INITIALIZATION
def init_db():
    connection = get_db()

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
        CREATE TABLE IF NOT EXISTS budgets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            month TEXT NOT NULL UNIQUE,
            amount REAL NOT NULL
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

    columns = [
        row[1] for row in connection.execute(
            "PRAGMA table_info(transactions)"
        ).fetchall()
    ]

    if "category" not in columns:
        connection.execute("""
            ALTER TABLE transactions
            ADD COLUMN category TEXT NOT NULL DEFAULT 'Expense'
        """)

    if "expense_category" not in columns:
        connection.execute("""
            ALTER TABLE transactions
            ADD COLUMN expense_category TEXT NOT NULL DEFAULT 'Other'
        """)

    connection.commit()
    connection.close()


# SPENDING PREDICTION CALCULATION
def calculate_spending_prediction(connection):

    monthly_data = connection.execute("""
        SELECT
            strftime('%Y-%m', date) AS month,
            SUM(amount) AS total
        FROM transactions
        WHERE category='Expense'
        GROUP BY strftime('%Y-%m', date)
        ORDER BY month DESC
        LIMIT 3
    """).fetchall()

    monthly_data = list(reversed(monthly_data))

    if monthly_data:
        average_expense = sum(
            row[1] for row in monthly_data
        ) / len(monthly_data)
    else:
        average_expense = 0

    predicted_expense = average_expense
    spending_trend = "Insufficient Data"

    if len(monthly_data) >= 2:

        previous_expense = monthly_data[-2][1]
        latest_expense = monthly_data[-1][1]

        if latest_expense > previous_expense:
            spending_trend = "Increasing"

        elif latest_expense < previous_expense:
            spending_trend = "Decreasing"

        else:
            spending_trend = "Stable"

    if spending_trend == "Increasing":
        recommendation = (
            "Your spending is increasing. Review non-essential "
            "expenses and reduce unnecessary purchases."
        )

    elif spending_trend == "Decreasing":
        recommendation = (
            "Great! Your spending is decreasing. Continue "
            "maintaining your savings habits."
        )

    elif spending_trend == "Stable":
        recommendation = (
            "Your spending is stable. Continue monitoring "
            "your monthly expenses and maintain your budget."
        )

    else:
        recommendation = (
            "Add expenses across at least two different months "
            "to generate a spending trend."
        )

    return {
        "predicted_expense": predicted_expense,
        "average_expense": average_expense,
        "spending_trend": spending_trend,
        "monthly_data": monthly_data,
        "recommendation": recommendation
    }


# HOME PAGE
@app.route("/")
def home():
    return render_template("index.html")


# DASHBOARD
@app.route("/dashboard")
def dashboard():

    current_month = date.today().strftime("%Y-%m")
    connection = get_db()

    records = connection.execute(
        "SELECT * FROM transactions ORDER BY id DESC"
    ).fetchall()

    income = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Income'
    """).fetchone()[0]

    expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Expense'
    """).fetchone()[0]

    budget_record = connection.execute(
        "SELECT amount FROM budgets WHERE month=?",
        (current_month,)
    ).fetchone()

    monthly_expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Expense' AND date LIKE ?
    """, (current_month + '%',)).fetchone()[0]

    prediction = calculate_spending_prediction(connection)

    connection.close()

    savings = income - expenses

    budget_amount = budget_record[0] if budget_record else 0
    remaining_budget = budget_amount - monthly_expenses

    if budget_amount > 0:
        budget_percentage = (
            monthly_expenses / budget_amount
        ) * 100
    else:
        budget_percentage = 0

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


# TRANSACTION MANAGEMENT
@app.route("/transactions", methods=["GET", "POST"])
def transactions():

    if request.method == "POST":

        date_value = request.form["date"]
        description = request.form["description"]
        amount = float(request.form["amount"])
        category = request.form.get("category", "Expense")
        expense_category = request.form.get(
            "expense_category", "Other"
        )

        connection = get_db()

        connection.execute("""
            INSERT INTO transactions
            (date, description, amount, status, category, expense_category)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            date_value,
            description,
            amount,
            "Completed",
            category,
            expense_category
        ))

        connection.commit()
        connection.close()

        return redirect(url_for("transactions"))

    connection = get_db()

    category_filter = request.args.get("category", "All")
    search_query = request.args.get("search", "").strip()

    if category_filter == "All":

        records = connection.execute("""
            SELECT * FROM transactions
            WHERE description LIKE ?
            ORDER BY id DESC
        """, ('%' + search_query + '%',)).fetchall()

    else:

        records = connection.execute("""
            SELECT * FROM transactions
            WHERE category=? AND description LIKE ?
            ORDER BY id DESC
        """, (
            category_filter,
            '%' + search_query + '%'
        )).fetchall()

    connection.close()

    return render_template(
        "transactions.html",
        records=records
    )


# ANALYTICS
@app.route("/analytics")
def analytics():

    connection = get_db()

    income = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions WHERE category='Income'
    """).fetchone()[0]

    expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions WHERE category='Expense'
    """).fetchone()[0]

    savings = income - expenses

    connection.close()

    return render_template(
        "analytics.html",
        income=income,
        expenses=expenses,
        savings=savings
    )


# EXPENSE BREAKDOWN
@app.route("/expense_breakdown")
def expense_breakdown():

    connection = get_db()

    category_data = connection.execute("""
        SELECT expense_category, COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Expense'
        GROUP BY expense_category
        ORDER BY SUM(amount) DESC
    """).fetchall()

    total_expenses = sum(row[1] for row in category_data)

    highest_category = "No expenses yet"
    highest_amount = 0

    if category_data:
        highest_category = category_data[0][0]
        highest_amount = category_data[0][1]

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
def budget():

    current_month = date.today().strftime("%Y-%m")

    if request.method == "POST":

        month = request.form["month"]
        amount = float(request.form["amount"])

        connection = get_db()

        connection.execute("""
            INSERT INTO budgets (month, amount)
            VALUES (?, ?)
            ON CONFLICT(month)
            DO UPDATE SET amount=excluded.amount
        """, (month, amount))

        connection.commit()
        connection.close()

        return redirect(url_for("budget", month=month))

    month = request.args.get("month", current_month)

    connection = get_db()

    budget_record = connection.execute(
        "SELECT amount FROM budgets WHERE month=?",
        (month,)
    ).fetchone()

    monthly_expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Expense' AND date LIKE ?
    """, (month + '%',)).fetchone()[0]

    connection.close()

    budget_amount = budget_record[0] if budget_record else 0
    remaining_budget = budget_amount - monthly_expenses

    if budget_amount > 0:
        spending_percentage = (
            monthly_expenses / budget_amount
        ) * 100
    else:
        spending_percentage = 0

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


# SAVINGS GOAL TRACKERp
@app.route("/savings_goals", methods=["GET", "POST"])
def savings_goals():

    if request.method == "POST":

        goal_name = request.form["goal_name"].strip()
        target_amount = float(request.form["target_amount"])
        saved_amount = float(request.form.get("saved_amount", 0))

        if not goal_name or target_amount <= 0:
            return redirect(url_for("savings_goals"))

        if saved_amount < 0 or saved_amount > target_amount:
            return redirect(url_for("savings_goals"))

        connection = get_db()

        connection.execute("""
            INSERT INTO savings_goals
            (goal_name, target_amount, saved_amount)
            VALUES (?, ?, ?)
        """, (goal_name, target_amount, saved_amount))

        connection.commit()
        connection.close()

        return redirect(url_for("savings_goals"))

    connection = get_db()

    goals = connection.execute("""
        SELECT * FROM savings_goals
        ORDER BY id DESC
    """).fetchall()

    connection.close()

    # SAVINGS SUMMARY CALCULATION

    total_goals = len(goals)

    total_target = sum(goal[2] for goal in goals)

    total_saved = sum(goal[3] for goal in goals)

    total_remaining = total_target - total_saved

    if total_target > 0:
        overall_progress = (total_saved / total_target) * 100
    else:
        overall_progress = 0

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
def update_savings_goal(id):

    saved_amount = float(request.form["saved_amount"])

    connection = get_db()

    goal = connection.execute(
        "SELECT target_amount FROM savings_goals WHERE id=?",
        (id,)
    ).fetchone()

    if goal is not None and 0 <= saved_amount <= goal[0]:

        connection.execute(
            "UPDATE savings_goals SET saved_amount=? WHERE id=?",
            (saved_amount, id)
        )

        connection.commit()

    connection.close()

    return redirect(url_for("savings_goals"))


# DELETE SAVINGS GOAL
@app.route("/delete_savings_goal/<int:id>", methods=["POST"])
def delete_savings_goal(id):

    connection = get_db()

    connection.execute(
        "DELETE FROM savings_goals WHERE id=?",
        (id,)
    )

    connection.commit()
    connection.close()

    return redirect(url_for("savings_goals"))


# MONTHLY REPORT
@app.route("/monthly_report")
def monthly_report():

    connection = get_db()

    monthly_data = connection.execute("""
        SELECT
            strftime('%Y-%m', date) AS month,
            SUM(CASE WHEN category='Income' THEN amount ELSE 0 END),
            SUM(CASE WHEN category='Expense' THEN amount ELSE 0 END)
        FROM transactions
        GROUP BY strftime('%Y-%m', date)
        ORDER BY month DESC
    """).fetchall()

    connection.close()

    reports = []

    for row in monthly_data:

        income = row[1] or 0
        expenses = row[2] or 0
        savings = income - expenses

        reports.append({
            "month": row[0],
            "income": income,
            "expenses": expenses,
            "savings": savings
        })

    return render_template(
        "monthly_report.html",
        reports=reports
    )


# DELETE TRANSACTION
@app.route("/delete_transaction/<int:id>")
def delete_transaction(id):

    connection = get_db()

    connection.execute(
        "DELETE FROM transactions WHERE id=?",
        (id,)
    )

    connection.commit()
    connection.close()

    return redirect(url_for("transactions"))


# EDIT TRANSACTION
@app.route("/edit_transaction/<int:id>", methods=["GET", "POST"])
def edit_transaction(id):

    connection = get_db()

    if request.method == "POST":

        date_value = request.form["date"]
        description = request.form["description"]
        amount = float(request.form["amount"])
        category = request.form.get("category", "Expense")
        expense_category = request.form.get(
            "expense_category", "Other"
        )

        connection.execute("""
            UPDATE transactions
            SET date=?,
                description=?,
                amount=?,
                category=?,
                expense_category=?
            WHERE id=?
        """, (
            date_value,
            description,
            amount,
            category,
            expense_category,
            id
        ))

        connection.commit()
        connection.close()

        return redirect(url_for("transactions"))

    record = connection.execute(
        "SELECT * FROM transactions WHERE id=?",
        (id,)
    ).fetchone()

    connection.close()

    if record is None:
        return redirect(url_for("transactions"))

    return render_template(
        "edit_transaction.html",
        record=record
    )


# AI INSIGHTS
@app.route("/insights")
def insights():

    connection = get_db()

    income = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions WHERE category='Income'
    """).fetchone()[0]

    expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions WHERE category='Expense'
    """).fetchone()[0]

    connection.close()

    savings = income - expenses

    if income > 0:
        savings_rate = (savings / income) * 100
    else:
        savings_rate = 0

    if savings < 0:
        recommendation = (
            "Your expenses are higher than your income. "
            "Reduce unnecessary spending."
        )

    elif savings_rate < 20:
        recommendation = (
            "Try to save at least 20% of your income every month."
        )

    else:
        recommendation = (
            "Great job! Maintain your savings habit "
            "and monitor your expenses."
        )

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
def spending_prediction():

    connection = get_db()

    prediction = calculate_spending_prediction(connection)

    connection.close()

    return render_template(
        "spending_prediction.html",
        predicted_expense=prediction["predicted_expense"],
        average_expense=prediction["average_expense"],
        spending_trend=prediction["spending_trend"],
        monthly_data=prediction["monthly_data"],
        recommendation=prediction["recommendation"]
    )
@app.route("/financial_health")
def financial_health():

    from datetime import date

    connection = sqlite3.connect(DATABASE)

    # Total income and expenses
    income = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Income'
    """).fetchone()[0]

    expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Expense'
    """).fetchone()[0]

    savings = income - expenses

    # Current month budget
    current_month = date.today().strftime("%Y-%m")

    budget_row = connection.execute(
        "SELECT amount FROM budgets WHERE month=?",
        (current_month,)
    ).fetchone()

    budget_amount = budget_row[0] if budget_row else 0

    monthly_expenses = connection.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE category='Expense'
        AND strftime('%Y-%m', date)=?
    """, (current_month,)).fetchone()[0]

    connection.close()

    # 1. Savings Performance
    savings_rate = (savings / income * 100) if income > 0 else 0

    savings_score = min(25, max(0, round(savings_rate / 40 * 25)))

    # 2. Expense Control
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

    # 3. Budget Management
    if budget_amount <= 0:
        budget_score = 10
    else:
        budget_usage = (monthly_expenses / budget_amount) * 100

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

    # 4. Financial Stability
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

    # Overall score
    score = (
        savings_score
        + expense_score
        + budget_score
        + stability_score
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

    # Improvement suggestion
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
        suggestion=suggestion,
    )


# INITIALIZE DATABASE
init_db()


# RUN APPLICATION
if __name__ == "__main__":
    app.run(debug=True)
