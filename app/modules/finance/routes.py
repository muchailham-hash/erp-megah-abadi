from flask import Blueprint, render_template
from app.extensions import fetch_dashboard_queries

finance_bp = Blueprint("finance", __name__)


@finance_bp.route("/")
def index():
    (journals,) = fetch_dashboard_queries([
        "SELECT * FROM journal_entries ORDER BY id DESC"
    ])
    return render_template("finance.html", journals=journals)
