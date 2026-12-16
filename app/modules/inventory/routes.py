from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from app.extensions import get_db_connection, fetch_dashboard_queries
from app.modules.auth.routes import role_required
from app.modules.inventory.services import generate_doc_no
from app.modules.finance.services import post_journal

inventory_bp = Blueprint("inventory", __name__)

@inventory_bp.route("/")
def dashboard():
    stocks, mrs, open_pos, shrinkages, movements, active_spks = fetch_dashboard_queries([
        """
        SELECT m.id, m.item_code, m.item_name, m.item_type, m.kadar_permil, m.min_stock_gram,
               COALESCE(SUM(s.qty_pcs), 0) AS phys_pcs,
               COALESCE(SUM(s.weight_gram), 0) AS phys_gram,
               COALESCE(SUM(s.reserved_pcs), 0) AS res_pcs,
               COALESCE(SUM(s.reserved_gram), 0) AS res_gram
        FROM master_items m
        LEFT JOIN inventory_stock s ON s.item_id = m.id AND s.stock_status = 'BEBAS'
        GROUP BY m.id
        ORDER BY m.item_type, m.item_code
        """,
        """
        SELECT mr.id, mr.mr_no, mr.reason, mr.status, s.spk_no,
               mri.short_gram AS requested_gram, m.item_code, m.item_name
        FROM material_requests mr
        JOIN spk_orders s ON s.id = mr.spk_id
        JOIN material_request_items mri ON mri.mr_id = mr.id
        JOIN master_items m ON m.id = mri.item_id
        ORDER BY mr.id DESC
        """,
        """
        SELECT po.id, po.po_no, v.vendor_name, poi.id AS po_item_id,
               m.id AS item_id, m.item_code, m.item_name, poi.weight_gram, poi.kadar_permil, poi.unit_price_per_gram
        FROM purchase_orders po
        JOIN vendors v ON v.id = po.vendor_id
        JOIN purchase_order_items poi ON poi.po_id = po.id
        JOIN master_items m ON m.id = poi.item_id
        WHERE po.status != 'Closed'
        """,
        """
        SELECT sh.id, sh.issued_gram, sh.accounted_gram, sh.diff_gram AS shrinkage_gram,
               sh.diff_percent AS shrinkage_pct, sh.status, s.spk_no
        FROM shrinkage_logs sh
        JOIN spk_orders s ON s.id = sh.spk_id
        ORDER BY sh.id DESC
        """,
        """
        SELECT sm.id, sm.moved_at, sm.movement_type, sm.qty_pcs AS qty_pcs_delta,
               sm.weight_gram AS weight_gram_delta, sm.journal_id, sm.lot_no AS ref_no, m.item_code
        FROM stock_movements sm
        JOIN master_items m ON m.id = sm.item_id
        ORDER BY sm.id DESC LIMIT 20
        """,
        """
        SELECT s.id, s.spk_no, s.target_qty_pcs, s.status, m.item_code, m.item_name
        FROM spk_orders s
        JOIN master_items m ON m.id = s.fg_item_id
        WHERE s.status != 'Selesai Produksi'
        ORDER BY s.id DESC
        """,
    ])
    return render_template(
        "inventory.html",
        stocks=stocks, mrs=mrs, open_pos=open_pos, shrinkages=shrinkages,
        movements=movements, active_spks=active_spks
    )

@inventory_bp.route("/approve-mr/<int:mr_id>", methods=["POST"])
@role_required("warehouse_supervisor", redirect_endpoint="inventory.dashboard", message="Hanya Warehouse Supervisor yang boleh menyetujui MR.")
def approve_mr(mr_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE material_requests SET status = 'APPROVED', approved_by = %s, approved_at = NOW() WHERE id = %s",
                        (session.get("user_id", 2), mr_id))
            pr_no = generate_doc_no("PR")
            cur.execute("INSERT INTO purchase_requests (pr_no, mr_id, status) VALUES (%s, %s, 'Open')",
                        (pr_no, mr_id))
        conn.commit()
        flash(f"MR disetujui! Purchase Request {pr_no} otomatis terkirim ke modul Procurement.", "success")
    finally:
        conn.close()
    return redirect(url_for("inventory.dashboard"))

@inventory_bp.route("/goods-receipt", methods=["POST"])
@role_required("warehouse_staff", redirect_endpoint="inventory.dashboard", message="Akses ditolak: Goods Receipt & QC Kadar adalah tugas khusus Warehouse Staff.")
def goods_receipt():
    po_id = int(request.form["po_id"])
    po_item_id = int(request.form["po_item_id"])
    item_id = int(request.form["item_id"])
    actual_gram = float(request.form["actual_gram"])
    actual_kadar = int(request.form["actual_kadar"])
    expected_kadar = int(request.form["expected_kadar"])
    unit_price = float(request.form["unit_price"])

    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            qc_pass = abs(actual_kadar - expected_kadar) <= 5
            gr_no = generate_doc_no("GR")
            cur.execute("""
                INSERT INTO goods_receipts (gr_no, po_id, vendor_id, received_at, status, created_by)
                SELECT %s, id, vendor_id, NOW(), %s, %s FROM purchase_orders WHERE id = %s
            """, (gr_no, "POSTED" if qc_pass else "DITAHAN", session.get("user_id", 1), po_id))
            gr_id = cur.lastrowid

            lot_no = f"LOT-{gr_no}"
            cur.execute("""
                INSERT INTO goods_receipt_items
                (gr_id, po_item_id, item_id, qty_pcs, weight_gram, kadar_po_permil, kadar_terukur_permil, qc_result, lot_no, putaway_location_id, unit_cost_per_gram)
                VALUES (%s, %s, %s, 0, %s, %s, %s, %s, %s, 1, %s)
            """, (gr_id, po_item_id, item_id, actual_gram, expected_kadar, actual_kadar, "LULUS" if qc_pass else "DITAHAN", lot_no, unit_price))

            if qc_pass:
                cur.execute("""
                    INSERT INTO inventory_stock
                    (item_id, location_id, lot_no, stock_status, qty_pcs, weight_gram, reserved_pcs, reserved_gram, avg_cost_per_gram)
                    VALUES (%s, 1, %s, 'BEBAS', 0, %s, 0, 0, %s)
                    ON DUPLICATE KEY UPDATE weight_gram = weight_gram + VALUES(weight_gram)
                """, (item_id, lot_no, actual_gram, unit_price))

                cur.execute("SELECT id FROM inventory_stock WHERE item_id = %s AND lot_no = %s LIMIT 1", (item_id, lot_no))
                stk_id = cur.fetchone()["id"]

                val = actual_gram * unit_price
                jrn_id = post_journal(cur, "INVENTORY", gr_no, f"Penerimaan PO {gr_no}", "Persediaan Bahan Baku", "GR/IR", val)

                cur.execute("""
                    INSERT INTO stock_movements
                    (movement_type, item_id, stock_id, location_id, lot_no, qty_pcs, weight_gram, unit_cost_per_gram, ref_type, ref_id, journal_id, created_by)
                    VALUES ('GR_PO', %s, %s, 1, %s, 0, %s, %s, 'GR', %s, %s, %s)
                """, (item_id, stk_id, lot_no, actual_gram, unit_price, gr_id, jrn_id, session.get("user_id", 1)))

                cur.execute("UPDATE purchase_orders SET status = 'Closed' WHERE id = %s", (po_id,))
                flash(f"Goods Receipt {gr_no} LOLOS QC ({actual_kadar} permil). Stok bertambah {actual_gram} g & jurnal tercatat!", "success")
            else:
                flash(f"QC GAGAL! Kadar terukur {actual_kadar} menyimpang dari PO {expected_kadar}. Barang berstatus DITAHAN.", "danger")
        conn.commit()
    finally:
        conn.close()
    return redirect(url_for("inventory.dashboard"))

@inventory_bp.route("/approve-shrinkage/<int:sh_id>", methods=["POST"])
@role_required("warehouse_supervisor", redirect_endpoint="inventory.dashboard", message="Hanya Warehouse Supervisor yang boleh menyetujui investigasi susut.")
def approve_shrinkage(sh_id):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE shrinkage_logs SET status = 'DISETUJUI', approved_by = %s WHERE id = %s",
                        (session.get("user_id", 2), sh_id))
        conn.commit()
        flash("Investigasi selisih gramasi telah disetujui Supervisor.", "success")
    finally:
        conn.close()
    return redirect(url_for("inventory.dashboard"))
