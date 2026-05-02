"""Book listing and filtering routes."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, render_template, request

from analyzer.db import get_db

bp = Blueprint("books", __name__)


@bp.route("/")
def index():
    """Main page — book listing with filters."""
    conn = get_db(current_app.config["DB_PATH"])

    languages = conn.execute(
        "SELECT LgID, LgName FROM languages ORDER BY LgName"
    ).fetchall()

    return render_template(
        "books.html",
        languages=languages,
        lute_url=current_app.config["LUTE_URL"],
    )


@bp.route("/api/books")
def api_books():
    """JSON endpoint for the book table with optional filters.

    `filter` param: space-separated tokens. Each token must match either the
    book title or one of its tags (case-insensitive). Multiple tokens are AND-ed.
    """
    conn = get_db(current_app.config["DB_PATH"])

    language_id = request.args.get("language_id", type=int)
    filter_text = request.args.get("filter", "").strip()

    query = """
        SELECT b.BkID, b.BkTitle, l.LgName, l.LgID,
               COUNT(DISTINCT t.TxID) as pages,
               COALESCE(SUM(t.TxWordCount), 0) as words,
               GROUP_CONCAT(DISTINCT t2.T2Text) as tags
        FROM books b
        JOIN languages l ON l.LgID = b.BkLgID
        LEFT JOIN texts t ON t.TxBkID = b.BkID
        LEFT JOIN booktags bt ON bt.BtBkID = b.BkID
        LEFT JOIN tags2 t2 ON t2.T2ID = bt.BtT2ID
        WHERE b.BkArchived = 0
    """
    params: list = []

    if language_id:
        query += " AND l.LgID = ?"
        params.append(language_id)

    if filter_text:
        for token in filter_text.split():
            like = f"%{token.lower()}%"
            query += (
                " AND ("
                "LOWER(b.BkTitle) LIKE ?"
                " OR EXISTS ("
                "  SELECT 1 FROM booktags bt2"
                "  JOIN tags2 t2b ON t2b.T2ID = bt2.BtT2ID"
                "  WHERE bt2.BtBkID = b.BkID AND LOWER(t2b.T2Text) LIKE ?"
                ")"
                ")"
            )
            params.extend([like, like])

    query += " GROUP BY b.BkID ORDER BY b.BkTitle"

    rows = conn.execute(query, params).fetchall()

    books = []
    for row in rows:
        books.append(
            {
                "id": row["BkID"],
                "title": row["BkTitle"],
                "language": row["LgName"],
                "language_id": row["LgID"],
                "pages": row["pages"],
                "words": row["words"],
                "tags": row["tags"] or "",
            }
        )

    return jsonify(books)
