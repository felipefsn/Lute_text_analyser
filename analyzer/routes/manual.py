"""User manual / help route for the analyzer addon."""

from __future__ import annotations

from flask import Blueprint, render_template

bp = Blueprint("manual", __name__, url_prefix="/manual")


@bp.route("")
def index():
    """Render the addon manual page."""
    return render_template("manual.html")
