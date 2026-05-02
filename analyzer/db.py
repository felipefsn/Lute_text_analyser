"""Read-only SQLite connection management."""

from __future__ import annotations

import sqlite3

from flask import g


def get_db(db_path: str) -> sqlite3.Connection:
    """Get a read-only database connection for the current request."""
    if "db" not in g:
        g.db = sqlite3.connect(
            f"file:{db_path}?mode=ro",
            uri=True,
            detect_types=sqlite3.PARSE_DECLTYPES,
        )
        g.db.row_factory = sqlite3.Row
    return g.db


def close_db(e=None):
    """Close the database connection at the end of the request."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_app(app):
    """Register teardown handler with the Flask app."""
    app.teardown_appcontext(close_db)
