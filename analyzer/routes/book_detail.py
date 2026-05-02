"""Book detail analysis with rich data for charts."""

from __future__ import annotations

from collections import Counter

from flask import Blueprint, current_app, jsonify, render_template

from analyzer.db import get_db
from analyzer.difficulty import (
    aggregate_difficulty,
    build_knowledge_map,
    is_stopword,
    score_tokens,
    token_difficulty,
)
from analyzer.lemmatizer import Lemmatizer
from analyzer.tokenizer import get_tokens_for_book

bp = Blueprint("book_detail", __name__, url_prefix="/book")


@bp.route("/<int:book_id>")
def detail(book_id: int):
    """Render the book detail page (charts loaded via JS from the API)."""
    conn = get_db(current_app.config["DB_PATH"])

    row = conn.execute(
        """SELECT b.BkID, b.BkTitle, l.LgName, l.LgID
           FROM books b JOIN languages l ON l.LgID = b.BkLgID
           WHERE b.BkID = ?""",
        (book_id,),
    ).fetchone()

    if row is None:
        return "Book not found", 404

    return render_template(
        "book_detail.html",
        book_id=row["BkID"],
        book_title=row["BkTitle"],
        language=row["LgName"],
        lute_url=current_app.config["LUTE_URL"],
    )


@bp.route("/<int:book_id>/data")
def detail_data(book_id: int):
    """JSON API returning all analysis data for charts."""
    conn = get_db(current_app.config["DB_PATH"])

    row = conn.execute(
        """SELECT b.BkID, b.BkTitle, l.LgName, l.LgID
           FROM books b JOIN languages l ON l.LgID = b.BkLgID
           WHERE b.BkID = ?""",
        (book_id,),
    ).fetchone()

    if row is None:
        return jsonify({"error": "Book not found"}), 404

    language_id = row["LgID"]
    language_name = row["LgName"]
    book_title = row["BkTitle"]

    spacy_models = current_app.config.get("SPACY_MODELS", {})
    lemmatizer = Lemmatizer(conn, language_id, spacy_models, language_name)
    knowledge = build_knowledge_map(conn, language_id)

    pages_tokens = get_tokens_for_book(conn, book_id)
    page_orders: dict[int, int] = {}
    for r in conn.execute(
        "SELECT TxID, TxOrder FROM texts WHERE TxBkID = ? ORDER BY TxOrder",
        (book_id,),
    ).fetchall():
        page_orders[r["TxID"]] = r["TxOrder"]
    sorted_tx_ids = sorted(pages_tokens.keys(), key=lambda tid: page_orders.get(tid, 0))

    # Pre-compute lemma map for the entire book — saves repeated spaCy calls
    all_tokens: list[str] = []
    for tokens in pages_tokens.values():
        all_tokens.extend(tokens)
    all_tokens_lc = [t.lower() for t in all_tokens]
    unique_lc = list(set(all_tokens_lc))
    lemma_map = lemmatizer.batch_lemmatize(unique_lc)

    # === 1. Overall knowledge distribution + difficulty ===
    scores, breakdown = score_tokens(all_tokens, knowledge, lemmatizer)
    overall_difficulty, unknown_ratio = aggregate_difficulty(scores)

    # === 2. Per-page difficulty progression ===
    page_progression = []
    for tx_id in sorted_tx_ids:
        tokens = pages_tokens.get(tx_id, [])
        if not tokens:
            continue
        pg_scores, pg_breakdown = score_tokens(tokens, knowledge, lemmatizer)
        pg_diff, _ = aggregate_difficulty(pg_scores)
        page_progression.append({
            "page": page_orders.get(tx_id, 0),
            "difficulty": round(pg_diff, 4),
            "tokens": len(tokens),
            "breakdown": pg_breakdown,
        })

    # === 3. Top unknown words — grouped by LEMMA ===
    # Counter keys are lemmas. word_forms tracks the surface forms seen.
    unknown_lemma_counts: Counter[str] = Counter()
    unknown_lemma_forms: dict[str, Counter[str]] = {}
    learning_word_counts: Counter[str] = Counter()

    for token_lc in all_tokens_lc:
        if is_stopword(token_lc, lemmatizer):
            continue
        diff = token_difficulty(token_lc, knowledge, lemmatizer)
        if diff is None:
            continue
        if diff >= 0.9:
            lemma = lemma_map.get(token_lc, token_lc)
            unknown_lemma_counts[lemma] += 1
            unknown_lemma_forms.setdefault(lemma, Counter())[token_lc] += 1
        elif 0.15 < diff < 0.9:
            learning_word_counts[token_lc] += 1

    top_unknown = []
    for lemma, count in unknown_lemma_counts.most_common(50):
        forms = unknown_lemma_forms[lemma].most_common(5)
        top_unknown.append({
            "lemma": lemma,
            "count": count,
            "forms": [{"word": w, "count": c} for w, c in forms],
        })

    top_learning = [
        {"word": w, "count": c, "status": knowledge.get(w, 0)}
        for w, c in learning_word_counts.most_common(30)
    ]

    # === 4. Vocabulary coverage curve ===
    non_stop_tokens = [t for t in all_tokens_lc if not is_stopword(t, lemmatizer)]
    word_freq = Counter(non_stop_tokens)
    sorted_by_freq = sorted(word_freq.items(), key=lambda x: -x[1])
    total_non_stop = len(non_stop_tokens)

    coverage_curve = []
    cumulative = 0
    sample_step = max(1, len(sorted_by_freq) // 100)
    for i, (word, count) in enumerate(sorted_by_freq):
        cumulative += count
        pct = cumulative / total_non_stop if total_non_stop else 0.0
        if i < 50 or i % sample_step == 0 or pct >= 0.999:
            status = knowledge.get(word)
            coverage_curve.append({
                "rank": i + 1,
                "word": word,
                "frequency": count,
                "coverage_pct": round(pct, 4),
                "known": status is not None and status > 0 and status != 98,
            })
            if pct >= 0.999:
                break

    # === 5. New unique words per page ===
    seen_words: set[str] = set()
    new_words_per_page = []
    for tx_id in sorted_tx_ids:
        tokens = pages_tokens.get(tx_id, [])
        page_unique_lc = {
            t.lower() for t in tokens if not is_stopword(t.lower(), lemmatizer)
        }
        new_this_page = page_unique_lc - seen_words
        seen_words.update(page_unique_lc)
        new_unknown = sum(
            1 for w in new_this_page
            if knowledge.get(w) is None or knowledge.get(w) == 0
        )
        new_words_per_page.append({
            "page": page_orders.get(tx_id, 0),
            "new_unique": len(new_this_page),
            "new_unknown": new_unknown,
            "total_unique_so_far": len(seen_words),
        })

    # === 6. Status distribution by frequency tier ===
    tier_specs = [
        ("Top 50", 0, 50),
        ("51-200", 50, 200),
        ("201-500", 200, 500),
        ("501-1000", 500, 1000),
        ("1001+", 1000, None),
    ]
    tier_data = []
    for label, start, end in tier_specs:
        tier_words = sorted_by_freq[start:end] if end else sorted_by_freq[start:]
        known_count = learning_count = unknown_count = 0
        for word, _ in tier_words:
            status = knowledge.get(word)
            if status is not None and (status >= 5 or status == 99):
                known_count += 1
            elif status is not None and status > 0 and status != 98:
                learning_count += 1
            else:
                unknown_count += 1
        tier_data.append({
            "tier": label,
            "total": len(tier_words),
            "known": known_count,
            "learning": learning_count,
            "unknown": unknown_count,
        })

    return jsonify({
        "book_id": book_id,
        "book_title": book_title,
        "language": language_name,
        "overall": {
            "difficulty": round(overall_difficulty, 4),
            "unknown_ratio": round(unknown_ratio, 4),
            "total_tokens": len(all_tokens),
            "unique_tokens": len(set(all_tokens_lc)),
            "pages": len(sorted_tx_ids),
            "breakdown": breakdown,
        },
        "page_progression": page_progression,
        "top_unknown": top_unknown,
        "top_learning": top_learning,
        "coverage_curve": coverage_curve,
        "new_words_per_page": new_words_per_page,
        "frequency_tiers": tier_data,
    })
