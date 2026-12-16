from functools import wraps
from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from werkzeug.security import check_password_hash
from app.extensions import fetch_one_ro

auth_bp = Blueprint("auth", __name__)

ROLE_META = {
    "warehouse_supervisor": {
        "label": "Warehouse Supervisor",
        "short": "SPV Gudang",
        "department": "Inventory & Warehouse",
        "description": "Menyetujui Material Request (MR -> PR) serta memverifikasi investigasi susut produksi.",
        "duties": ["Approve MR -> PR", "Approve Investigasi Susut"],
        "home_endpoint": "inventory.dashboard",
        "accent": "#c69749",
        "icon": "bi-shield-check",
        "demo_user": "spv_gudang",
    },
    "warehouse_staff": {
        "label": "Warehouse Staff",
        "short": "Staf Gudang",
        "department": "Inventory & Warehouse",
        "description": "Mencatat penerimaan barang PO (Goods Receipt & QC Kadar) dan mengeluarkan bahan baku SPK (Goods Issue).",
        "duties": ["Goods Receipt & QC Kadar", "Goods Issue Bahan Baku SPK"],
        "home_endpoint": "inventory.dashboard",
        "accent": "#3b6ea5",
        "icon": "bi-box-seam",
        "demo_user": "gudang1",
    },
    "production_staff": {
        "label": "Production Staff",
        "short": "Staf Produksi",
        "department": "Production Planning",
        "description": "Merilis Surat Perintah Kerja (SPK) baru dan melaporkan hasil Barang Jadi (FG) serta scrap produksi.",
        "duties": ["Rilis SPK Baru", "Setor FG & Scrap Produksi"],
        "home_endpoint": "production.index",
        "accent": "#6d597a",
        "icon": "bi-gear-wide-connected",
        "demo_user": "produksi1",
    },
    "purchasing_staff": {
        "label": "Purchasing Staff",
        "short": "Staf Procurement",
        "department": "Procurement",
        "description": "Mengonversi Purchase Request (PR) dari gudang menjadi Purchase Order (PO) ke vendor resmi.",
        "duties": ["Konversi PR menjadi PO"],
        "home_endpoint": "procurement.index",
        "accent": "#2f6f73",
        "icon": "bi-bag-check",
        "demo_user": "purchasing1",
    },
    "sales_staff": {
        "label": "Sales Staff",
        "short": "Staf Sales",
        "department": "Sales & Distribution",
        "description": "Membuat Sales Order (SO) berbasis ATP serta memproses pengiriman Surat Jalan dan faktur penjualan.",
        "duties": ["Buat Sales Order (SO)", "Kirim Barang & Terbitkan Faktur"],
        "home_endpoint": "sales.index",
        "accent": "#8c5a3c",
        "icon": "bi-graph-up-arrow",
        "demo_user": "sales1",
    },
    "finance_staff": {
        "label": "Finance Staff",
        "short": "Staf Finance",
        "department": "Finance & Accounting",
        "description": "Mengaudit buku jurnal umum otomatis lintas modul, arus WIP, HPP, piutang, dan beban susut.",
        "duties": ["Audit & Rekonsiliasi Jurnal Umum"],
        "home_endpoint": "finance.index",
        "accent": "#334e68",
        "icon": "bi-journal-text",
        "demo_user": "finance1",
    },
    "admin": {
        "label": "System Administrator",
        "short": "Admin",
        "department": "Seluruh Modul",
        "description": "Akses penuh lintas seluruh modul ERP.",
        "duties": ["Akses Penuh Seluruh Modul"],
        "home_endpoint": "inventory.dashboard",
        "accent": "#b48332",
        "icon": "bi-layers",
        "demo_user": "",
    },
}

LOGIN_ROLE_ORDER = [
    "warehouse_supervisor",
    "warehouse_staff",
    "production_staff",
    "purchasing_staff",
    "sales_staff",
    "finance_staff",
]


def get_role_home(role):
    meta = ROLE_META.get(role) or ROLE_META["warehouse_supervisor"]
    return url_for(meta["home_endpoint"])


def verify_password(stored_hash, plain_password):
    if not stored_hash:
        return False
    if stored_hash.startswith(("pbkdf2:", "scrypt:", "argon2:")):
        return check_password_hash(stored_hash, plain_password)
    return stored_hash == plain_password


def role_required(*allowed_roles, redirect_endpoint=None, message=None):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            current_role = session.get("role")
            if current_role != "admin" and current_role not in allowed_roles:
                role_names = ", ".join(ROLE_META.get(r, {}).get("label", r) for r in allowed_roles)
                flash(message or f"Akses ditolak: tugas ini khusus untuk {role_names}.", "danger")
                target = redirect_endpoint or request.referrer or get_role_home(current_role)
                return redirect(url_for(target) if "." in target and not target.startswith("http") else target)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id") and request.method == "GET":
        return redirect(get_role_home(session.get("role")))

    selected_role = request.args.get("role") or request.form.get("selected_role") or "warehouse_supervisor"
    if selected_role not in ROLE_META:
        selected_role = "warehouse_supervisor"

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        enforce_role = request.form.get("enforce_role") == "1"

        if not username or not password:
            flash("Masukkan username dan kata sandi terlebih dahulu.", "warning")
            return render_template(
                "login.html",
                roles=ROLE_META,
                role_order=LOGIN_ROLE_ORDER,
                selected_role=selected_role,
                username=username,
            )

        user = fetch_one_ro(
            "SELECT id, username, full_name, role, password_hash FROM users WHERE username = %s LIMIT 1",
            (username,),
        )

        if not user or not verify_password(user["password_hash"], password):
            flash("Username atau kata sandi tidak valid.", "danger")
            return render_template(
                "login.html",
                roles=ROLE_META,
                role_order=LOGIN_ROLE_ORDER,
                selected_role=selected_role,
                username=username,
            )

        if enforce_role and user["role"] != "admin" and user["role"] != selected_role:
            expected_label = ROLE_META.get(selected_role, {}).get("label", selected_role)
            actual_label = ROLE_META.get(user["role"], {}).get("label", user["role"])
            flash(
                f"Akun '{username}' terdaftar sebagai {actual_label}, bukan {expected_label}. Pilih portal role yang sesuai.",
                "warning",
            )
            return render_template(
                "login.html",
                roles=ROLE_META,
                role_order=LOGIN_ROLE_ORDER,
                selected_role=user["role"] if user["role"] in ROLE_META else selected_role,
                username=username,
            )

        session.clear()
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        session["full_name"] = user["full_name"]
        session["role"] = user["role"]

        role_label = ROLE_META.get(user["role"], {}).get("label", user["role"])
        flash(f"Selamat datang, {user['full_name']} ({role_label}).", "success")

        next_url = request.args.get("next")
        if next_url and next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect(get_role_home(user["role"]))

    return render_template(
        "login.html",
        roles=ROLE_META,
        role_order=LOGIN_ROLE_ORDER,
        selected_role=selected_role,
        username="",
    )


@auth_bp.route("/switch-role", methods=["POST"])
def switch_role():
    if not session.get("user_id"):
        return redirect(url_for("auth.login"))

    target_role = (request.form.get("role") or "").strip()
    if target_role not in LOGIN_ROLE_ORDER:
        flash("Role tujuan tidak valid.", "warning")
        return redirect(request.referrer or get_role_home(session.get("role")))

    user = fetch_one_ro(
        "SELECT id, username, full_name, role FROM users WHERE role = %s ORDER BY id ASC LIMIT 1",
        (target_role,),
    )

    if not user:
        flash("Akun untuk role tersebut tidak ditemukan di database.", "danger")
        return redirect(request.referrer or get_role_home(session.get("role")))

    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["full_name"] = user["full_name"]
    session["role"] = user["role"]

    role_label = ROLE_META.get(user["role"], {}).get("label", user["role"])
    flash(f"Berhasil beralih sesi ke {user['full_name']} ({role_label}).", "info")
    return redirect(get_role_home(user["role"]))


@auth_bp.route("/logout", methods=["POST", "GET"])
def logout():
    name = session.get("full_name")
    session.clear()
    if name:
        flash(f"Anda telah keluar dari sesi {name}.", "info")
    return redirect(url_for("auth.login"))
