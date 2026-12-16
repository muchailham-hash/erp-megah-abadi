from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from app.extensions import get_db_connection, fetch_dashboard_queries
from app.modules.auth.routes import role_required
from app.modules.inventory.services import (
    check_availability_and_reserve, post_goods_issue_spk, post_fg_and_shrinkage, generate_doc_no
)

production_bp = Blueprint("production", __name__)

@production_bp.route("/")
def index():
    spks, fg_items = fetch_dashboard_queries([
        """
        SELECT s.*, m.item_code, m.item_name
        FROM spk_orders s
        JOIN master_items m ON m.id = s.fg_item_id
        ORDER BY s.id DESC
        """,
        "SELECT id, item_code, item_name FROM master_items WHERE item_type = 'FG'",
    ])
    return render_template("production.html", spks=spks, fg_items=fg_items)

@production_bp.route("/create-spk", methods=["POST"])
@role_required("production_staff", redirect_endpoint="production.index", message="Hanya Production Staff yang boleh merilis SPK baru.")
def create_spk():
    fg_item_id = int(request.form["fg_item_id"])
    qty = int(request.form["target_qty_pcs"])
    spk_no = generate_doc_no("SPK")

    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO spk_orders (spk_no, fg_item_id, target_qty_pcs, status) VALUES (%s, %s, %s, 'Released')",
                        (spk_no, fg_item_id, qty))
            spk_id = cur.lastrowid
            status_stok = check_availability_and_reserve(cur, spk_id, session.get("user_id", 3))
        conn.commit()
        flash(f"{spk_no} diterbitkan! Cek stok otomatis Inventory: {status_stok}.", "success")
    finally:
        conn.close()
    return redirect(url_for("production.index"))

@production_bp.route("/issue-material/<int:spk_id>", methods=["POST"])
@role_required("warehouse_staff", redirect_endpoint="production.index", message="Akses ditolak: Pengeluaran bahan baku (Goods Issue) adalah tugas khusus Warehouse Staff.")
def issue_material(spk_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            gi_no = post_goods_issue_spk(cur, spk_id, session.get("user_id", 1))
        conn.commit()
        flash(f"Goods Issue {gi_no} diposting! Stok bahan baku berkurang & jurnal WIP otomatis tercatat.", "success")
    except ValueError as e:
        conn.rollback()
        flash(str(e), "danger")
    finally:
        conn.close()
    return redirect(request.referrer or url_for("production.index"))

@production_bp.route("/finish-production/<int:spk_id>", methods=["POST"])
@role_required("production_staff", redirect_endpoint="production.index", message="Hanya Production Staff yang boleh menyelesaikan produksi SPK.")
def finish_production(spk_id):
    fg_pcs = int(request.form["fg_pcs"])
    fg_gram = float(request.form["fg_gram"])
    scrap_gram = float(request.form["scrap_gram"])
    issued_gram = float(request.form["issued_gram"])

    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            lot_no, shrink_g, shrink_pct, st = post_fg_and_shrinkage(
                cur, spk_id, fg_pcs, fg_gram, scrap_gram, issued_gram, session.get("user_id", 3)
            )
        conn.commit()
        flash(f"FG masuk stok dengan lot {lot_no}. Susut: {shrink_g} g ({shrink_pct}% - {st}). Jurnal FG & Susut tercatat!", "success")
    finally:
        conn.close()
    return redirect(url_for("production.index"))
