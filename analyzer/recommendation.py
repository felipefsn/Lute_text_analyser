"""Book recommendation ranking — importance and difficulty-based learning zone."""

from __future__ import annotations

import math
import sqlite3
from dataclasses import dataclass

from analyzer.difficulty import (
    aggregate_difficulty,
    build_knowledge_map,
    is_stopword,
    score_tokens,
    scored_total,
)
from analyzer.lemmatizer import Lemmatizer


SWEET_WIDTH = 0.10              # Bell-curve width — informational only (UI color coding)
DEFAULT_TARGET_DIFFICULTY = 0.25  # Default: aim for ~25% difficulty
TOLERANCE = 0.05                # Half-width of the in-zone band for the hard-bin sort


@dataclass
class BookRecommendation:
    """Recommendation data for a single book."""

    book_id: int
    book_title: str
    importance_score: float
    readability_score: float
    learning_zone_score: float
    final_score: float
    imp_norm: float
    difficulty_score: float
    unknown_ratio: float
    level1_ratio: float
    total_tokens: int
    unique_tokens: int
    pages: int
    status_breakdown: dict[str, int]
    bin: str  # "in_zone" | "below_zone" | "above_zone"


def learning_zone_score(difficulty_score: float, target_difficulty: float) -> float:
    """Bell curve peaking when difficulty ≈ target_difficulty."""
    z = (difficulty_score - target_difficulty) / SWEET_WIDTH
    return math.exp(-(z * z))


def importance_from_tokens(
    tokens: list[str],
    lemma_importance: dict[str, float],
    lemmatizer: Lemmatizer,
) -> float:
    """Average per-token importance using the U-score table for the corpus.

    Stopwords are skipped.
    """
    tokens_lc = [t.lower() for t in tokens]
    unique_lc = list(set(tokens_lc))
    lemma_map = lemmatizer.batch_lemmatize(unique_lc)

    total = 0.0
    count = 0
    for token_lc in tokens_lc:
        if is_stopword(token_lc, lemmatizer):
            continue
        lemma = lemma_map.get(token_lc, token_lc)
        total += lemma_importance.get(lemma, 0.0)
        count += 1

    if count == 0:
        return 0.0
    return total / count


def rank_books_by_recommendation(
    conn: sqlite3.Connection,
    book_ids: list[int],
    lemmatizer: Lemmatizer,
    tokens_by_book: dict[int, dict[int, list[str]]],
    lemma_importance: dict[str, float],
    target_difficulty: float = DEFAULT_TARGET_DIFFICULTY,
) -> tuple[list[BookRecommendation], dict[str, float]]:
    """Rank selected books by hard-binning around target_difficulty, then importance.

    Books are partitioned into three bins by the signed distance from
    `target_difficulty`:
        in_zone     |distance| <= TOLERANCE       (priority 0)
        below_zone  distance <  -TOLERANCE        (priority 1, too easy)
        above_zone  distance >   TOLERANCE        (priority 2, frustration zone)

    Sort key (ascending): (bin_priority, distance_from_zone_edge, -imp_norm).
    In-zone books always rank above out-of-zone books; importance breaks ties
    within a bin. `learning_zone_score` is still computed for UI color coding.

    Returns (rankings, weights_used) so the UI can display the active parameters.
    """
    knowledge = build_knowledge_map(conn, lemmatizer._language_id)

    placeholders = ",".join("?" * len(book_ids))
    titles: dict[int, str] = {}
    for row in conn.execute(
        f"SELECT BkID, BkTitle FROM books WHERE BkID IN ({placeholders})",
        book_ids,
    ).fetchall():
        titles[row["BkID"]] = row["BkTitle"]

    results: list[BookRecommendation] = []

    for book_id in book_ids:
        pages = tokens_by_book.get(book_id, {})

        all_tokens: list[str] = []
        for tokens in pages.values():
            all_tokens.extend(tokens)

        if not all_tokens:
            continue

        scores, breakdown = score_tokens(all_tokens, knowledge, lemmatizer)
        difficulty_score, unknown_ratio = aggregate_difficulty(scores)

        total = scored_total(breakdown)
        if total == 0:
            level1_ratio = 0.0
            unknown_ratio_local = 0.0
        else:
            level1_ratio = breakdown["level1"] / total
            unknown_ratio_local = breakdown["unknown"] / total

        importance = importance_from_tokens(all_tokens, lemma_importance, lemmatizer)
        readability = 1.0 - difficulty_score
        zone = learning_zone_score(difficulty_score, target_difficulty)

        distance = difficulty_score - target_difficulty
        if abs(distance) <= TOLERANCE:
            book_bin = "in_zone"
        elif distance < 0:
            book_bin = "below_zone"
        else:
            book_bin = "above_zone"

        results.append(
            BookRecommendation(
                book_id=book_id,
                book_title=titles.get(book_id, f"Book {book_id}"),
                importance_score=importance,
                readability_score=readability,
                learning_zone_score=zone,
                final_score=0.0,  # computed in pass 2
                imp_norm=0.0,     # computed in pass 2
                difficulty_score=difficulty_score,
                unknown_ratio=unknown_ratio_local,
                level1_ratio=level1_ratio,
                total_tokens=len(all_tokens),
                unique_tokens=len(set(t.lower() for t in all_tokens)),
                pages=len(pages),
                status_breakdown=breakdown,
                bin=book_bin,
            )
        )

    # Pass 2: normalize importance across the batch. final_score is informational
    # (used by some UI elements) — the actual ordering is the lexicographic sort below.
    if results:
        imp_scores = [r.importance_score for r in results]
        imp_min, imp_max = min(imp_scores), max(imp_scores)
        imp_range = imp_max - imp_min
        for r in results:
            r.imp_norm = (r.importance_score - imp_min) / imp_range if imp_range > 0 else 1.0
            r.final_score = r.imp_norm  # in-bin tiebreaker; cross-bin order set by sort key

    bin_priority = {"in_zone": 0, "below_zone": 1, "above_zone": 2}

    def sort_key(r: BookRecommendation) -> tuple[int, float, float]:
        distance = abs(r.difficulty_score - target_difficulty)
        edge_distance = max(0.0, distance - TOLERANCE)
        return (bin_priority[r.bin], edge_distance, -r.imp_norm)

    results.sort(key=sort_key)

    weights = {
        "target_difficulty": target_difficulty,
        "tolerance": TOLERANCE,
        "sweet_width": SWEET_WIDTH,
    }
    return results, weights
