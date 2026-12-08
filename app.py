from datetime import datetime
from typing import Any
import uuid

from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from auth import current_user, hash_password, login_required, role_required, verify_password
from config import Config
from services.storage import (
    create_storage,
    enrich_medicine,
    trigger_stock_alert_if_needed,
    utc_now_iso,
)

MEDICINE_CATEGORIES = [
    "Antibiotics",
    "Analgesics",
    "Antivirals",
    "Cardiovascular",
    "Diabetes Care",
    "Emergency / ICU",
    "Vaccines",
    "Vitamins & Supplements",
    "Other",
]

MEDICINE_UNITS = ["tablets", "capsules", "vials", "bottles", "syringes", "boxes", "ampoules"]


def _parse_medicine_form(form: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Validate and extract medicine fields from a submitted HTML form."""
    name = form.get("name", "").strip()
    category = form.get("category", "Other").strip() or "Other"
    batch_number = form.get("batch_number", "").strip().upper()
    manufacturer = form.get("manufacturer", "").strip()
    unit = form.get("unit", "units").strip() or "units"
    expiry_date = form.get("expiry_date", "").strip()

    if not name or not batch_number or not expiry_date:
        return None, "Medicine name, batch number, and expiry date are required."

    try:
        datetime.strptime(expiry_date, "%Y-%m-%d")
    except ValueError:
        return None, "Expiry date must be in YYYY-MM-DD format."

    try:
        quantity = int(form.get("quantity", "0"))
        threshold = int(form.get("threshold", "10"))
    except ValueError:
        return None, "Quantity and minimum threshold must be whole numbers."

    if quantity < 0 or threshold < 1:
        return None, "Quantity cannot be negative and threshold must be at least 1."

    return {
        "name": name,
        "category": category,
        "batch_number": batch_number,
        "manufacturer": manufacturer or "General Pharma",
        "quantity": quantity,
        "threshold": threshold,
        "unit": unit,
        "expiry_date": expiry_date,
    }, None


def create_app(config_override: dict[str, Any] | None = None, storage_override: Any = None) -> Flask:
    """Create and configure the MediStock Flask application."""
    app = Flask(__name__)
    app.config.from_object(Config)
    if config_override:
        app.config.update(config_override)

    # Build a lightweight config view reflecting overrides
    class _CfgView:
        STORAGE_MODE = app.config.get("STORAGE_MODE", "local")
        AWS_REGION = app.config.get("AWS_REGION", "us-east-1")
        DYNAMODB_USERS_TABLE = app.config.get("DYNAMODB_USERS_TABLE", "MediStock_Users")
        DYNAMODB_MEDICINES_TABLE = app.config.get("DYNAMODB_MEDICINES_TABLE", "MediStock_Medicines")
        DYNAMODB_ALERTS_TABLE = app.config.get("DYNAMODB_ALERTS_TABLE", "MediStock_Alerts")
        SNS_TOPIC_ARN = app.config.get("SNS_TOPIC_ARN", "")
        EXPIRY_WARNING_DAYS = int(app.config.get("EXPIRY_WARNING_DAYS", 30))
        LOCAL_DATA_DIR = app.config.get("LOCAL_DATA_DIR", Config.LOCAL_DATA_DIR)

    storage = storage_override if storage_override is not None else create_storage(_CfgView)
    expiry_days = _CfgView.EXPIRY_WARNING_DAYS
    app.extensions["storage"] = storage

    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        return {
            "active_user": current_user(),
            "storage_mode_label": storage.mode_label,
            "categories": MEDICINE_CATEGORIES,
            "units": MEDICINE_UNITS,
        }

    @app.errorhandler(403)
    def forbidden(_err):
        return render_template("error.html", code=403, title="Access Denied", message="Admin privileges are required for this action."), 403

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("error.html", code=404, title="Page Not Found", message="The requested resource could not be found."), 404

    @app.route("/")
    def index():
        if "user_email" in session:
            return redirect(url_for("dashboard"))
        return redirect(url_for("login"))

    @app.route("/health")
    def health():
        return jsonify(storage.health_check()), 200

    # --- Authentication ---
    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm_password", "")

            if not name or not email or not password:
                flash("All fields are required.", "danger")
                return render_template("register.html")

            if len(password) < 6:
                flash("Password must be at least 6 characters long.", "danger")
                return render_template("register.html")

            if password != confirm:
                flash("Passwords do not match.", "danger")
                return render_template("register.html")

            if storage.get_user_by_email(email):
                flash("An account with this email already exists.", "danger")
                return render_template("register.html")

            # First registered user becomes Admin automatically; subsequent users default to Pharmacist
            is_first_user = storage.count_users() == 0
            role = "admin" if is_first_user else "pharmacist"

            storage.create_user(
                {
                    "email": email,
                    "name": name,
                    "password_hash": hash_password(password),
                    "role": role,
                    "created_at": utc_now_iso(),
                }
            )
            flash(
                f"Account created as {role.title()}. Please log in.",
                "success",
            )
            return redirect(url_for("login"))

        is_first_setup = storage.count_users() == 0
        return render_template("register.html", is_first_setup=is_first_setup)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            user = storage.get_user_by_email(email)

            if not user or not verify_password(user.get("password_hash", ""), password):
                flash("Invalid email or password.", "danger")
                return render_template("login.html")

            session["user_email"] = user["email"]
            session["user_name"] = user["name"]
            session["user_role"] = user.get("role", "pharmacist")
            flash(f"Welcome back, {user['name']}!", "success")
            return redirect(url_for("dashboard"))

        return render_template("login.html")

    @app.route("/logout", methods=["GET", "POST"])
    def logout():
        session.clear()
        flash("You have been logged out securely.", "info")
        return redirect(url_for("login"))

    # --- Dashboard ---
    @app.route("/dashboard")
    @login_required
    def dashboard():
        raw_meds = storage.list_medicines()
        medicines = [enrich_medicine(m, expiry_warning_days=expiry_days) for m in raw_meds]
        alerts = storage.list_alerts()[:5]

        low_stock_meds = [m for m in medicines if m["stock_status"] in ("low_stock", "out_of_stock")]
        expiring_meds = [m for m in medicines if m["expiry_status"] in ("expired", "expiring_soon")]

        stats = {
            "total_medicines": len(medicines),
            "total_units": sum(m["quantity"] for m in medicines),
            "low_stock_count": sum(1 for m in medicines if m["stock_status"] == "low_stock"),
            "out_of_stock_count": sum(1 for m in medicines if m["stock_status"] == "out_of_stock"),
            "expiring_soon_count": sum(1 for m in medicines if m["expiry_status"] == "expiring_soon"),
            "expired_count": sum(1 for m in medicines if m["expiry_status"] == "expired"),
        }

        return render_template(
            "dashboard.html",
            stats=stats,
            low_stock_meds=low_stock_meds[:6],
            expiring_meds=expiring_meds[:6],
            recent_alerts=alerts,
        )

    # --- Inventory Management ---
    @app.route("/inventory")
    @login_required
    def inventory():
        query = request.args.get("q", "").strip().lower()
        category_filter = request.args.get("category", "").strip()
        status_filter = request.args.get("status", "all").strip()

        medicines = [enrich_medicine(m, expiry_warning_days=expiry_days) for m in storage.list_medicines()]

        if query:
            medicines = [
                m
                for m in medicines
                if query in m["name"].lower()
                or query in m["batch_number"].lower()
                or query in m.get("manufacturer", "").lower()
            ]
        if category_filter:
            medicines = [m for m in medicines if m.get("category") == category_filter]

        if status_filter == "low":
            medicines = [m for m in medicines if m["stock_status"] == "low_stock"]
        elif status_filter == "out":
            medicines = [m for m in medicines if m["stock_status"] == "out_of_stock"]
        elif status_filter == "expiring":
            medicines = [m for m in medicines if m["expiry_status"] == "expiring_soon"]
        elif status_filter == "expired":
            medicines = [m for m in medicines if m["expiry_status"] == "expired"]

        return render_template(
            "inventory.html",
            medicines=medicines,
            query=query,
            category_filter=category_filter,
            status_filter=status_filter,
        )

    @app.route("/inventory/add", methods=["GET", "POST"])
    @role_required("admin")
    def add_medicine():
        if request.method == "POST":
            parsed, error = _parse_medicine_form(request.form)
            if error or parsed is None:
                flash(error or "Invalid form submission.", "danger")
                return render_template("medicine_form.html", mode="add", medicine=request.form)

            now = utc_now_iso()
            record = {
                "medicine_id": str(uuid.uuid4())[:8].upper(),
                **parsed,
                "created_at": now,
                "updated_at": now,
                "updated_by": session["user_email"],
            }
            storage.create_medicine(record)
            alert = trigger_stock_alert_if_needed(
                storage, record, triggered_by=session["user_email"], expiry_warning_days=expiry_days
            )
            if alert:
                flash(
                    f"Medicine '{record['name']}' added, and low-stock alert triggered ({alert['delivery_status']}).",
                    "warning",
                )
            else:
                flash(f"Medicine '{record['name']}' added to inventory.", "success")
            return redirect(url_for("inventory"))

        return render_template("medicine_form.html", mode="add", medicine={})

    @app.route("/inventory/edit/<medicine_id>", methods=["GET", "POST"])
    @role_required("admin")
    def edit_medicine(medicine_id: str):
        existing = storage.get_medicine(medicine_id)
        if not existing:
            flash("Medicine not found.", "danger")
            return redirect(url_for("inventory"))

        if request.method == "POST":
            parsed, error = _parse_medicine_form(request.form)
            if error or parsed is None:
                flash(error or "Invalid form submission.", "danger")
                return render_template("medicine_form.html", mode="edit", medicine={**existing, **request.form})

            updates = {
                **parsed,
                "updated_at": utc_now_iso(),
                "updated_by": session["user_email"],
            }
            updated = storage.update_medicine(medicine_id, updates)
            if updated:
                alert = trigger_stock_alert_if_needed(
                    storage, updated, triggered_by=session["user_email"], expiry_warning_days=expiry_days
                )
                if alert:
                    flash(
                        f"'{updated['name']}' updated — low-stock notification triggered ({alert['delivery_status']}).",
                        "warning",
                    )
                else:
                    flash(f"'{updated['name']}' updated successfully.", "success")
            return redirect(url_for("inventory"))

        return render_template("medicine_form.html", mode="edit", medicine=existing)

    @app.route("/inventory/adjust/<medicine_id>", methods=["POST"])
    @login_required
    def adjust_stock(medicine_id: str):
        existing = storage.get_medicine(medicine_id)
        if not existing:
            flash("Medicine not found.", "danger")
            return redirect(url_for("inventory"))

        action = request.form.get("action", "dispense")
        try:
            amount = int(request.form.get("amount", "0"))
        except ValueError:
            flash("Quantity adjustment must be a whole number.", "danger")
            return redirect(url_for("inventory"))

        if amount <= 0:
            flash("Adjustment amount must be greater than zero.", "danger")
            return redirect(url_for("inventory"))

        current_qty = int(existing.get("quantity", 0))
        if action == "dispense":
            if amount > current_qty:
                flash(f"Cannot dispense {amount} units; only {current_qty} available.", "danger")
                return redirect(url_for("inventory"))
            new_qty = current_qty - amount
        elif action == "restock":
            new_qty = current_qty + amount
        else:
            flash("Invalid stock adjustment action.", "danger")
            return redirect(url_for("inventory"))

        updated = storage.update_medicine(
            medicine_id,
            {
                "quantity": new_qty,
                "updated_at": utc_now_iso(),
                "updated_by": session["user_email"],
            },
        )
        if updated:
            alert = trigger_stock_alert_if_needed(
                storage, updated, triggered_by=session["user_email"], expiry_warning_days=expiry_days
            )
            if alert:
                flash(
                    f"Stock updated for {updated['name']} ({new_qty} left). Alert sent: {alert['delivery_status']}",
                    "warning",
                )
            else:
                flash(f"Stock updated for {updated['name']} (New quantity: {new_qty}).", "success")

        return redirect(url_for("inventory"))

    @app.route("/inventory/delete/<medicine_id>", methods=["POST"])
    @role_required("admin")
    def delete_medicine(medicine_id: str):
        if storage.delete_medicine(medicine_id):
            flash("Medicine removed from inventory.", "info")
        else:
            flash("Medicine not found.", "danger")
        return redirect(url_for("inventory"))

    # --- Alerts & Audit ---
    @app.route("/alerts")
    @login_required
    def alerts():
        all_alerts = storage.list_alerts()
        return render_template("alerts.html", alerts=all_alerts)

    @app.route("/alerts/audit", methods=["POST"])
    @role_required("admin")
    def run_audit():
        meds = [enrich_medicine(m, expiry_warning_days=expiry_days) for m in storage.list_medicines()]
        low_meds = [m for m in meds if m["is_below_threshold"]]
        exp_meds = [m for m in meds if m["expiry_status"] in ("expired", "expiring_soon")]

        if not low_meds and not exp_meds:
            flash("Audit complete: All stock levels and expiry dates are healthy!", "success")
            return redirect(url_for("alerts"))

        lines = [
            "MediStock Scheduled / Manual Inventory Audit Report",
            "===================================================",
            f"Generated By : {session['user_email']}",
            f"Timestamp    : {utc_now_iso()}",
            "",
            f"Low / Out-of-Stock Items ({len(low_meds)}):",
        ]
        for m in low_meds:
            lines.append(f"  - {m['name']} (Batch {m['batch_number']}): {m['quantity']} / min {m['threshold']}")

        lines.append("")
        lines.append(f"Expired / Expiring Soon Items ({len(exp_meds)}):")
        for m in exp_meds:
            lines.append(f"  - {m['name']} (Batch {m['batch_number']}): Expiry {m['expiry_date']} [{m['expiry_status']}]")

        subject = f"[MediStock Audit] {len(low_meds)} Low-Stock & {len(exp_meds)} Expiry Alerts"
        message = "\n".join(lines)
        sent_ok, delivery_status = storage.send_notification(subject, message)

        storage.log_alert(
            {
                "alert_id": str(uuid.uuid4()),
                "medicine_id": "AUDIT",
                "medicine_name": "Full Inventory Audit",
                "batch_number": "-",
                "alert_type": "AUDIT_REPORT",
                "quantity": len(low_meds),
                "threshold": len(exp_meds),
                "subject": subject,
                "message": message,
                "delivery_status": delivery_status,
                "delivered": sent_ok,
                "triggered_by": session["user_email"],
                "created_at": utc_now_iso(),
            }
        )
        flash(f"Audit completed and alert dispatched ({delivery_status}).", "warning")
        return redirect(url_for("alerts"))

    # --- RBAC User Management ---
    @app.route("/users")
    @role_required("admin")
    def users():
        all_users = storage.list_users()
        return render_template("users.html", users=all_users)

    @app.route("/users/role", methods=["POST"])
    @role_required("admin")
    def update_user_role():
        target_email = request.form.get("email", "").strip().lower()
        new_role = request.form.get("role", "").strip()

        if new_role not in ("admin", "pharmacist"):
            flash("Invalid role specified.", "danger")
            return redirect(url_for("users"))

        if target_email == session["user_email"] and new_role != "admin":
            flash("You cannot demote your own active admin account.", "danger")
            return redirect(url_for("users"))

        if storage.update_user_role(target_email, new_role):
            flash(f"Updated {target_email} role to {new_role}.", "success")
        else:
            flash("User not found.", "danger")
        return redirect(url_for("users"))

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
