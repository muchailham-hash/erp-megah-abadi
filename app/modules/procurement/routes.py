from flask import Blueprint, render_template, request, redirect, url_for, flash
from app.extensions import get_db_connection, fetch_dashboard_queries
from app.modules.auth.routes import role_required
from app.modules.inventory.services import generate_doc_no

procurement_bp = Blueprint("procurement", __name__)

@procurement_bp.route("/")
def index():
    prs, pos, vendors = fetch_dashboard_queries([
        """
        SELECT pr.id, pr.pr_no, pr.status, mr.mr_no, mri.item_id,
               mri.short_gram AS requested_gram, m.item_code, m.item_name, m.kadar_permil
        FROM purchase_requests pr
        JOIN material_requests mr ON mr.id = pr.mr_id
        JOIN material_request_items mri ON mri.mr_id = mr.id
        JOIN master_items m ON m.id = mri.item_id
        ORDER BY pr.id DESC
        """,
        """
        SELECT po.po_no, po.status, v.vendor_name, poi.weight_gram, poi.kadar_permil, m.item_code
        FROM purchase_orders po
        JOIN vendors v ON v.id = po.vendor_id
        JOIN purchase_order_items poi ON poi.po_id = po.id
        JOIN master_items m ON m.id = poi.item_id
        ORDER BY po.id DESC
        """,
        "SELECT * FROM vendors",
    ])
    return render_template("procurement.html", prs=prs, pos=pos, vendors=vendors)

@procurement_bp.route("/create-po", methods=["POST"])
@role_required("purchasing_staff", redirect_endpoint="procurement.index", message="Hanya Purchasing Staff yang boleh menerbitkan Purchase Order.")
def create_po():
    pr_id = int(request.form["pr_id"])
    vendor_id = int(request.form["vendor_id"])
    item_id = int(request.form["item_id"])
    weight_gram = float(request.form["weight_gram"])
    kadar_permil = int(request.form["kadar_permil"])
    unit_price = float(request.form["unit_price"])

    po_no = generate_doc_no("PO")
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO purchase_orders (po_no, vendor_id, pr_id, status) VALUES (%s, %s, %s, 'Open')",
                        (po_no, vendor_id, pr_id))
            po_id = cur.lastrowid
            cur.execute("""
                INSERT INTO purchase_order_items (po_id, item_id, qty_pcs, weight_gram, kadar_permil, unit_price_per_gram)
                VALUES (%s, %s, 0, %s, %s, %s)
            """, (po_id, item_id, weight_gram, kadar_permil, unit_price))
            cur.execute("UPDATE purchase_requests SET status = 'Converted to PO' WHERE id = %s", (pr_id,))
        conn.commit()
        flash(f"Purchase Order {po_no} berhasil diterbitkan dan langsung muncul di antrean Goods Receipt Inventory!", "success")
    finally:
        conn.close()
    return redirect(url_for("procurement.index"))
