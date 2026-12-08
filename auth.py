from functools import wraps
from typing import Callable

from flask import abort, flash, redirect, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash


def hash_password(raw_password: str) -> str:
    """Hash a plaintext password using Werkzeug PBKDF2/scrypt."""
    return generate_password_hash(raw_password)


def verify_password(password_hash: str, raw_password: str) -> bool:
    """Verify a plaintext password against its stored hash."""
    return check_password_hash(password_hash, raw_password)


def current_user() -> dict | None:
    """Return the active logged-in user summary from the Flask session."""
    if "user_email" not in session:
        return None
    return {
        "email": session["user_email"],
        "name": session.get("user_name", "User"),
        "role": session.get("user_role", "pharmacist"),
    }


def login_required(view_func: Callable) -> Callable:
    """Require an authenticated user session before accessing the route."""

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if "user_email" not in session:
            flash("Please log in to access MediStock.", "warning")
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    return wrapped


def role_required(*allowed_roles: str) -> Callable:
    """Enforce role-based access control (RBAC) for protected routes."""

    def decorator(view_func: Callable) -> Callable:
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            if "user_email" not in session:
                flash("Please log in to continue.", "warning")
                return redirect(url_for("login"))
            user_role = session.get("user_role", "pharmacist")
            if user_role not in allowed_roles:
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator
