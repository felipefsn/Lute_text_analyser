"""Analysis trigger and results routes."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request

from analyzer.analyzer_service import analyze_books
from analyzer.db import get_db
from analyzer.difficulty import STATUS_IGNORED, is_stopword
from analyzer.lemmatizer import Lemmatizer
from analyzer.recommendation import DEFAULT_TARGET_DIFFICULTY, rank_books_by_recommendation
from analyzer.tokenizer import get_tokens_for_book

bp = Blueprint("analysis", __name__, url_prefix="/analysis")


@bp.route("/analyze", methods=["POST"])
def analyze():
    """Analyze selected books — frequency, dispersion, importance, readability."""
    conn = get_db(current_app.config["DB_PATH"])
    payload = request.get_json(silent=True) or {}
    book_ids = payload.get("book_ids", [])

    if not book_ids:
        return jsonify({"error": "No books selected"}), 400

    try:
        target_difficulty = float(payload.get("target_difficulty", DEFAULT_TARGET_DIFFICULTY))
    except (TypeError, ValueError):
        target_difficulty = DEFAULT_TARGET_DIFFICULTY
    target_difficulty = max(0.0, min(1.0, target_difficulty))

    scope = payload.get("scope", "selected")  # "selected" or "language"

    row = conn.execute(
        "SELECT b.BkLgID, l.LgName FROM books b JOIN languages l ON l.LgID = b.BkLgID WHERE b.BkID = ?",
        (book_ids[0],),
    ).fetchone()
    if row is None:
        return jsonify({"error": "Book not found"}), 404

    language_id = row["BkLgID"]
    language_name = row["LgName"]

    placeholders = ",".join("?" * len(book_ids))
    other = conn.execute(
        f"SELECT BkID FROM books WHERE BkID IN ({placeholders}) AND BkLgID != ?",
        [*book_ids, language_id],
    ).fetchall()
    if other:
        return jsonify({"error": "All selected books must be the same language"}), 400

    spacy_models = current_app.config.get("SPACY_MODELS", {})
    lemmatizer = Lemmatizer(conn, language_id, spacy_models, language_name)

    tokens_by_book: dict[int, dict[int, list[str]]] = {}
    for book_id in book_ids:
        tokens_by_book[book_id] = get_tokens_for_book(conn, book_id)

    # Determine which books to use for frequency/dispersion computation
    if scope == "language":
        all_lang_rows = conn.execute(
            "SELECT BkID FROM books WHERE BkLgID = ?", (language_id,)
        ).fetchall()
        analysis_book_ids = [r["BkID"] for r in all_lang_rows]
        for book_id in analysis_book_ids:
            if book_id not in tokens_by_book:
                tokens_by_book[book_id] = get_tokens_for_book(conn, book_id)
    else:
        analysis_book_ids = book_ids

    result = analyze_books(conn, analysis_book_ids, lemmatizer, tokens_by_book)
    lemma_importance = {s.lemma: s.u_score for s in result.lemma_stats}

    recommendations, weights = rank_books_by_recommendation(
        conn,
        book_ids,
        lemmatizer,
        tokens_by_book,
        lemma_importance,
        target_difficulty,
    )

    lemmas = []
    count = 0
    for s in result.lemma_stats:
        if count >= 500:
            break
        if s.user_status == STATUS_IGNORED:
            continue
        if is_stopword(s.lemma, lemmatizer):
            continue
        forms = sorted(s.word_forms.items(), key=lambda x: -x[1])
        forms_str = ", ".join(f"{w} ({c})" for w, c in forms[:5])
        lemmas.append({
            "lemma": s.lemma,
            "frequency": s.frequency,
            "dispersion": round(s.dispersion, 4),
            "u_score": round(s.u_score, 4),
            "user_status": s.user_status,
            "word_forms": forms_str,
        })
        count += 1

    rankings = []
    for d in recommendations:
        rankings.append({
            "book_id": d.book_id,
            "book_title": d.book_title,
            "importance_score": round(d.importance_score, 4),
            "imp_norm": round(d.imp_norm, 4),
            "readability_score": round(d.readability_score, 4),
            "learning_zone_score": round(d.learning_zone_score, 4),
            "final_score": round(d.final_score, 4),
            "difficulty": round(d.difficulty_score, 4),
            "unknown_ratio": round(d.unknown_ratio, 4),
            "level1_ratio": round(d.level1_ratio, 4),
            "total_tokens": d.total_tokens,
            "unique_tokens": d.unique_tokens,
            "pages": d.pages,
            "breakdown": d.status_breakdown,
            "bin": d.bin,
        })

    return jsonify({
        "status": "ok",
        "scope": scope,
        "total_tokens": result.total_tokens,
        "total_unique_lemmas": result.total_unique_lemmas,
        "total_texts": result.total_texts,
        "language": language_name,
        "lemmas": lemmas,
        "recommendations": rankings,
        "weights": {k: round(v, 4) for k, v in weights.items()},
    })
