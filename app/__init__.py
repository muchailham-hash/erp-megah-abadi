from flask import Flask, redirect, url_for, session, request
from app.config import Config


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    from app.modules.auth.routes import auth_bp, ROLE_META, LOGIN_ROLE_ORDER, get_role_home
    from app.modules.inventory.routes import inventory_bp
    from app.modules.production.routes import production_bp
    from app.modules.procurement.routes import procurement_bp
    from app.modules.sales.routes import sales_bp
    from app.modules.finance.routes import finance_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(inventory_bp, url_prefix="/inventory")
    app.register_blueprint(production_bp, url_prefix="/production")
    app.register_blueprint(procurement_bp, url_prefix="/procurement")
    app.register_blueprint(sales_bp, url_prefix="/sales")
    app.register_blueprint(finance_bp, url_prefix="/finance")

    @app.before_request
    def require_login():
        endpoint = request.endpoint or ""
        if endpoint == "static" or endpoint.startswith("auth."):
            return None
        if not session.get("user_id"):
            next_path = request.full_path.rstrip("?")
            if next_path and next_path != "/":
                return redirect(url_for("auth.login", next=next_path))
            return redirect(url_for("auth.login"))

    @app.context_processor
    def inject_user_context():
        role = session.get("role")
        meta = ROLE_META.get(role, {})
        return {
            "current_role": role,
            "current_role_meta": meta,
            "all_roles": ROLE_META,
            "role_order": LOGIN_ROLE_ORDER,
            "is_admin": role == "admin",
        }

    @app.after_request
    def add_security_headers(response):
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response

    @app.route("/")
    def index():
        if not session.get("user_id"):
            return redirect(url_for("auth.login"))
        return redirect(get_role_home(session.get("role")))

    return app
