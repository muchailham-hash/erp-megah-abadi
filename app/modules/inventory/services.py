from datetime import datetime
from app.modules.finance.services import post_journal

def generate_doc_no(prefix):
    return f"{prefix}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

def check_availability_and_reserve(cursor, spk_id, user_id):
    cursor.execute("""
        SELECT s.id, s.spk_no, s.target_qty_pcs, b.item_id,
               (b.qty_pcs_per_unit * s.target_qty_pcs) AS req_pcs,
               (b.weight_gram_per_unit * s.target_qty_pcs) AS req_gram,
               m.item_code, m.item_name
        FROM spk_orders s
        JOIN bom_items b ON b.fg_item_id = s.fg_item_id
        JOIN master_items m ON m.id = b.item_id
        WHERE s.id = %s
    """, (spk_id,))
    requirements = cursor.fetchall()

    overall_status = "Cukup"
    for req in requirements:
        cursor.execute("""
            SELECT id, COALESCE(SUM(qty_pcs - reserved_pcs), 0) AS avail_pcs,
                   COALESCE(SUM(weight_gram - reserved_gram), 0) AS avail_gram
            FROM inventory_stock
            WHERE item_id = %s AND stock_status = 'BEBAS'
            GROUP BY id LIMIT 1 FOR UPDATE
        """, (req["item_id"],))
        stock = cursor.fetchone()
        avail_gram = float(stock["avail_gram"]) if stock else 0.0
        req_gram = float(req["req_gram"])

        if avail_gram >= req_gram:
            cursor.execute("""
                UPDATE inventory_stock
                SET reserved_gram = reserved_gram + %s, reserved_pcs = reserved_pcs + %s
                WHERE id = %s
            """, (req_gram, req["req_pcs"], stock["id"]))
        else:
            shortage_gram = req_gram - avail_gram
            overall_status = "SEBAGIAN" if avail_gram > 0 else "KOSONG"
            if avail_gram > 0 and stock:
                cursor.execute("""
                    UPDATE inventory_stock
                    SET reserved_gram = reserved_gram + %s
                    WHERE id = %s
                """, (avail_gram, stock["id"]))

            mr_no = generate_doc_no("MR")
            cursor.execute("""
                INSERT INTO material_requests (mr_no, spk_id, reason, status, created_by)
                VALUES (%s, %s, %s, 'MENUNGGU_APPROVAL', %s)
            """, (mr_no, spk_id, overall_status, user_id))
            mr_id = cursor.lastrowid

            cursor.execute("""
                INSERT INTO material_request_items
                (mr_id, item_id, need_pcs, need_gram, on_hand_gram, short_pcs, short_gram)
                VALUES (%s, %s, %s, %s, %s, 0, %s)
            """, (mr_id, req["item_id"], req["req_pcs"], req_gram, avail_gram, shortage_gram))

    if overall_status == "Cukup":
        cursor.execute("UPDATE spk_orders SET status = 'Material Siap' WHERE id = %s", (spk_id,))
    return overall_status

def post_goods_issue_spk(cursor, spk_id, user_id):
    cursor.execute("SELECT spk_no FROM spk_orders WHERE id = %s", (spk_id,))
    spk = cursor.fetchone()

    cursor.execute("""
        SELECT b.item_id, (b.qty_pcs_per_unit * s.target_qty_pcs) AS req_pcs,
               (b.weight_gram_per_unit * s.target_qty_pcs) AS req_gram
        FROM spk_orders s
        JOIN bom_items b ON b.fg_item_id = s.fg_item_id
        WHERE s.id = %s
    """, (spk_id,))
    items = cursor.fetchall()

    gi_no = generate_doc_no("GI")
    cursor.execute("""
        INSERT INTO goods_issues (gi_no, issue_type, spk_id, status, created_by, posted_at)
        VALUES (%s, 'PRODUCTION', %s, 'POSTED', %s, NOW())
    """, (gi_no, spk_id, user_id))
    gi_id = cursor.lastrowid

    for it in items:
        cursor.execute("""
            SELECT id, location_id, lot_no, weight_gram, qty_pcs, reserved_gram, reserved_pcs, avg_cost_per_gram
            FROM inventory_stock
            WHERE item_id = %s AND stock_status = 'BEBAS'
            LIMIT 1 FOR UPDATE
        """, (it["item_id"],))
        stk = cursor.fetchone()
        if not stk or float(stk["weight_gram"]) < float(it["req_gram"]):
            raise ValueError("Stok fisik tidak mencukupi untuk Goods Issue SPK ini.")

        new_res_gram = max(0, float(stk["reserved_gram"]) - float(it["req_gram"]))
        new_res_pcs = max(0, int(stk["reserved_pcs"]) - int(it["req_pcs"]))

        cursor.execute("""
            UPDATE inventory_stock
            SET weight_gram = weight_gram - %s,
                qty_pcs = GREATEST(0, qty_pcs - %s),
                reserved_gram = %s,
                reserved_pcs = %s
            WHERE id = %s
        """, (it["req_gram"], it["req_pcs"], new_res_gram, new_res_pcs, stk["id"]))

        cursor.execute("""
            INSERT INTO goods_issue_items (gi_id, stock_id, item_id, qty_pcs, weight_gram)
            VALUES (%s, %s, %s, %s, %s)
        """, (gi_id, stk["id"], it["item_id"], it["req_pcs"], it["req_gram"]))

        unit_cost = float(stk["avg_cost_per_gram"]) or 1000000.0
        val = float(it["req_gram"]) * unit_cost

        jrn_id = post_journal(
            cursor, "INVENTORY", gi_no,
            f"Pengeluaran Bahan Baku SPK {spk['spk_no']}",
            "WIP (Barang Dalam Proses)", "Persediaan Bahan Baku", val
        )

        cursor.execute("""
            INSERT INTO stock_movements
            (movement_type, item_id, stock_id, location_id, lot_no, qty_pcs, weight_gram, unit_cost_per_gram, ref_type, ref_id, spk_id, journal_id, created_by)
            VALUES ('GI_PRODUCTION', %s, %s, %s, %s, %s, %s, %s, 'GI', %s, %s, %s, %s)
        """, (it["item_id"], stk["id"], stk["location_id"], stk["lot_no"], -int(it["req_pcs"]), -float(it["req_gram"]), unit_cost, gi_id, spk_id, jrn_id, user_id))

    cursor.execute("UPDATE spk_orders SET status = 'Material Siap' WHERE id = %s", (spk_id,))
    return gi_no

def post_fg_and_shrinkage(cursor, spk_id, fg_pcs, fg_gram, scrap_gram, issued_gram, user_id):
    cursor.execute("SELECT spk_no, fg_item_id FROM spk_orders WHERE id = %s", (spk_id,))
    spk = cursor.fetchone()

    accounted_gram = float(fg_gram) + float(scrap_gram)
    diff_gram = round(float(issued_gram) - accounted_gram, 3)
    diff_percent = round((diff_gram / float(issued_gram)) * 100, 4) if float(issued_gram) > 0 else 0
    tolerance_percent = 0.5000
    status_shrink = "INVESTIGASI" if diff_percent > tolerance_percent else "NORMAL"

    cursor.execute("""
        INSERT INTO shrinkage_logs
        (spk_id, check_type, issued_gram, accounted_gram, diff_gram, diff_percent, tolerance_percent, status)
        VALUES (%s, 'HASIL_PRODUKSI', %s, %s, %s, %s, %s, %s)
    """, (spk_id, issued_gram, accounted_gram, diff_gram, diff_percent, tolerance_percent, status_shrink))

    lot_no = f"LOT-{spk['spk_no']}"
    rate = 1000000.0
    cursor.execute("""
        INSERT INTO inventory_stock
        (item_id, location_id, lot_no, spk_id, stock_status, qty_pcs, weight_gram, reserved_pcs, reserved_gram, avg_cost_per_gram)
        VALUES (%s, 2, %s, %s, 'BEBAS', %s, %s, 0, 0, %s)
        ON DUPLICATE KEY UPDATE
            qty_pcs = qty_pcs + VALUES(qty_pcs),
            weight_gram = weight_gram + VALUES(weight_gram)
    """, (spk["fg_item_id"], lot_no, spk_id, fg_pcs, fg_gram, rate))

    post_journal(cursor, "INVENTORY", spk["spk_no"], f"Penerimaan FG {spk['spk_no']}", "Persediaan Barang Jadi", "WIP", float(fg_gram) * rate)
    if float(scrap_gram) > 0:
        post_journal(cursor, "INVENTORY", spk["spk_no"], f"Retur Scrap {spk['spk_no']}", "Persediaan Bahan Baku (Scrap)", "WIP", float(scrap_gram) * rate)
    if diff_gram > 0:
        post_journal(cursor, "INVENTORY", spk["spk_no"], f"Beban Susut {spk['spk_no']}", "Beban Susut Bahan", "WIP", diff_gram * rate)

    cursor.execute("UPDATE spk_orders SET status = 'Selesai Produksi' WHERE id = %s", (spk_id,))
    return lot_no, diff_gram, diff_percent, status_shrink
