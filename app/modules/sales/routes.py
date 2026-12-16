from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from app.extensions import get_db_connection, fetch_dashboard_queries
from app.modules.auth.routes import role_required
from app.modules.inventory.services import generate_doc_no
from app.modules.finance.services import post_journal

sales_bp = Blueprint("sales", __name__)

@sales_bp.route("/")
def index():
    fg_atp, orders = fetch_dashboard_queries([
        """
        SELECT m.id, m.item_code, m.item_name,
               COALESCE(SUM(s.qty_pcs - s.reserved_pcs), 0) AS atp_pcs,
               COALESCE(SUM(s.weight_gram - s.reserved_gram), 0) AS atp_gram
        FROM master_items m
        LEFT JOIN inventory_stock s ON s.item_id = m.id AND s.stock_status = 'BEBAS'
        WHERE m.item_type = 'FG'
        GROUP BY m.id
        """,
        """
        SELECT so.*, soi.item_id, soi.qty_pcs, soi.unit_price, m.item_code, m.item_name
        FROM sales_orders so
        JOIN sales_order_items soi ON soi.so_id = so.id
        JOIN master_items m ON m.id = soi.item_id
        ORDER BY so.id DESC
        """,
    ])
    return render_template("sales.html", fg_atp=fg_atp, orders=orders)

@sales_bp.route("/create-so", methods=["POST"])
@role_required("sales_staff", redirect_endpoint="sales.index", message="Hanya Sales Staff yang boleh membuat Sales Order.")
def create_so():
    customer = request.form["customer_name"]
    item_id = int(request.form["item_id"])
    qty_pcs = int(request.form["qty_pcs"])
    unit_price = float(request.form["unit_price"])
    so_no = generate_doc_no("SO")

    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, (qty_pcs - reserved_pcs) AS avail
                FROM inventory_stock
                WHERE item_id = %s AND stock_status = 'BEBAS'
                LIMIT 1 FOR UPDATE
            """, (item_id,))
            stk = cur.fetchone()
            if not stk or int(stk["avail"]) < qty_pcs:
                flash("Stok FG (ATP) di Inventory tidak mencukupi untuk pesanan ini.", "danger")
                return redirect(url_for("sales.index"))

            cur.execute("UPDATE inventory_stock SET reserved_pcs = reserved_pcs + %s WHERE id = %s",
                        (qty_pcs, stk["id"]))
            total = qty_pcs * unit_price
            cur.execute("INSERT INTO sales_orders (so_no, customer_name, status, total_amount) VALUES (%s, %s, 'Confirmed', %s)",
                        (so_no, customer, total))
            so_id = cur.lastrowid
            cur.execute("INSERT INTO sales_order_items (so_id, item_id, qty_pcs, unit_price) VALUES (%s, %s, %s, %s)",
                        (so_id, item_id, qty_pcs, unit_price))
        conn.commit()
        flash(f"{so_no} dibuat! {qty_pcs} pcs FG otomatis direservasi di modul Inventory.", "success")
    finally:
        conn.close()
    return redirect(url_for("sales.index"))

@sales_bp.route("/deliver/<int:so_id>", methods=["POST"])
@role_required("sales_staff", redirect_endpoint="sales.index", message="Akses ditolak: Pengiriman barang & penerbitan faktur adalah tugas khusus Sales Staff.")
def deliver_so(so_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT so.so_no, so.customer_name, so.total_amount, soi.item_id, soi.qty_pcs
                FROM sales_orders so
                JOIN sales_order_items soi ON soi.so_id = so.id
                WHERE so.id = %s
            """, (so_id,))
            order = cur.fetchone()

            cur.execute("""
                SELECT id, location_id, lot_no, qty_pcs, weight_gram
                FROM inventory_stock
                WHERE item_id = %s AND stock_status = 'BEBAS'
                LIMIT 1 FOR UPDATE
            """, (order["item_id"],))
            stk = cur.fetchone()

            avg_gram = (float(stk["weight_gram"]) / int(stk["qty_pcs"])) * int(order["qty_pcs"]) if int(stk["qty_pcs"]) > 0 else 0
            cur.execute("""
                UPDATE inventory_stock
                SET qty_pcs = qty_pcs - %s,
                    reserved_pcs = GREATEST(0, reserved_pcs - %s),
                    weight_gram = GREATEST(0, weight_gram - %s)
                WHERE id = %s
            """, (order["qty_pcs"], order["qty_pcs"], avg_gram, stk["id"]))

            deliv_no = generate_doc_no("SJ")
            cur.execute("INSERT INTO deliveries (delivery_no, so_id, status) VALUES (%s, %s, 'Delivered')",
                        (deliv_no, so_id))
            deliv_id = cur.lastrowid

            gi_no = generate_doc_no("GI-SLS")
            cur.execute("INSERT INTO goods_issues (gi_no, issue_type, delivery_id, status, created_by, posted_at) VALUES (%s, 'SALES', %s, 'POSTED', %s, NOW())",
                        (gi_no, deliv_id, session.get("user_id", 5)))
            gi_id = cur.lastrowid

            hpp_val = avg_gram * 1000000.0
            jrn_hpp = post_journal(cur, "INVENTORY", gi_no, f"HPP Pengiriman {order['so_no']}", "HPP (Harga Pokok Penjualan)", "Persediaan Barang Jadi", hpp_val)
            post_journal(cur, "SALES", order["so_no"], f"Faktur Penjualan {order['customer_name']}", "Piutang Usaha", "Penjualan", float(order["total_amount"]))

            cur.execute("""
                INSERT INTO stock_movements
                (movement_type, item_id, stock_id, location_id, lot_no, qty_pcs, weight_gram, unit_cost_per_gram, ref_type, ref_id, journal_id, created_by)
                VALUES ('GI_SALES', %s, %s, %s, %s, %s, %s, 1000000, 'GI', %s, %s, %s)
            """, (order["item_id"], stk["id"], stk["location_id"], stk["lot_no"], -int(order["qty_pcs"]), -avg_gram, gi_id, jrn_hpp, session.get("user_id", 5)))

            cur.execute("UPDATE sales_orders SET status = 'Invoiced' WHERE id = %s", (so_id,))
        conn.commit()
        flash(f"Surat Jalan {deliv_no} terbit! Stok FG dipotong & Faktur + Jurnal HPP otomatis tercatat di Finance.", "success")
    finally:
        conn.close()
    return redirect(url_for("sales.index"))
