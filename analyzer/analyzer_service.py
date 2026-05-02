"""Frequency, dispersion, and U-score computation."""

from __future__ import annotations

import math
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from analyzer.lemmatizer import Lemmatizer
from analyzer.tokenizer import get_tokens_for_book


@dataclass
class LemmaStats:
    """Statistics for a single lemma across analyzed texts."""

    lemma: str
    frequency: int = 0
    word_forms: Counter = field(default_factory=Counter)
    per_text_counts: Counter = field(default_factory=Counter)
    dispersion: float = 0.0
    u_score: float = 0.0
    user_status: int | None = None


@dataclass
class AnalysisResult:
    """Full analysis result for a set of books."""

    lemma_stats: list[LemmaStats] = field(default_factory=list)
    total_tokens: int = 0
    total_unique_lemmas: int = 0
    total_texts: int = 0
    book_ids: list[int] = field(default_factory=list)


def compute_dispersion_index(
    per_doc_counts: Counter, total_docs: int
) -> float:
    """Normalized Shannon entropy in [0, 1].

    1.0 = evenly distributed across all texts.
    0.0 = concentrated in one text.

    Reused from extract_lemma_frequency.py:177-197.
    """
    if total_docs <= 1:
        return 1.0

    total = sum(per_doc_counts.values())
    if total <= 0:
        return 0.0

    entropy = 0.0
    for count in per_doc_counts.values():
        p = count / total
        entropy -= p * math.log(p)

    normalized = entropy / math.log(total_docs)
    return max(0.0, min(1.0, normalized))


def analyze_books(
    conn: sqlite3.Connection,
    book_ids: list[int],
    lemmatizer: Lemmatizer,
    tokens_by_book: dict[int, dict[int, list[str]]] | None = None,
) -> AnalysisResult:
    """Run frequency/dispersion analysis on a set of books.

    Extracts tokens from all pages of the selected books, resolves lemmas
    via the hybrid lemmatizer, and computes frequency, dispersion, and U-score.

    If tokens_by_book is provided, uses those instead of re-extracting.
    """
    lemma_counts: Counter[str] = Counter()
    lemma_word_forms: dict[str, Counter[str]] = defaultdict(Counter)
    lemma_per_text: dict[str, Counter[int]] = defaultdict(Counter)
    total_tokens = 0
    text_index = 0

    for book_id in book_ids:
        if tokens_by_book and book_id in tokens_by_book:
            book_tokens = tokens_by_book[book_id]
        else:
            book_tokens = get_tokens_for_book(conn, book_id)

        for tx_id, tokens in book_tokens.items():
            # Get lowercase and unique tokens for batch lemmatization
            tokens_lc = [t.lower() for t in tokens]
            unique_tokens_lc = list(set(tokens_lc))
            lemma_map = lemmatizer.batch_lemmatize(unique_tokens_lc)

            for token, token_lc in zip(tokens, tokens_lc):
                lemma = lemma_map.get(token_lc, token_lc)
                lemma_counts[lemma] += 1
                lemma_word_forms[lemma][token_lc] += 1
                lemma_per_text[lemma][text_index] += 1
                total_tokens += 1

            text_index += 1

    total_texts = text_index

    # Build knowledge map for user statuses
    knowledge = _build_knowledge_map(conn, lemmatizer._language_id)

    # Compute dispersion and U-score
    stats_list: list[LemmaStats] = []
    sorted_lemmas = sorted(lemma_counts.items(), key=lambda x: -x[1])
    total_lemmas = len(sorted_lemmas)

    for rank, (lemma, freq) in enumerate(sorted_lemmas):
        dispersion = compute_dispersion_index(
            lemma_per_text[lemma], total_texts
        )
        freq_rank_percentile = 1.0 - (rank / total_lemmas) if total_lemmas > 0 else 0.0
        u_score = freq_rank_percentile * dispersion

        stats = LemmaStats(
            lemma=lemma,
            frequency=freq,
            word_forms=lemma_word_forms[lemma],
            per_text_counts=lemma_per_text[lemma],
            dispersion=dispersion,
            u_score=u_score,
            user_status=knowledge.get(lemma),
        )
        stats_list.append(stats)

    return AnalysisResult(
        lemma_stats=stats_list,
        total_tokens=total_tokens,
        total_unique_lemmas=total_lemmas,
        total_texts=total_texts,
        book_ids=book_ids,
    )


def _build_knowledge_map(
    conn: sqlite3.Connection, language_id: int
) -> dict[str, int]:
    """Map WoTextLC -> WoStatus for all terms in the language."""
    rows = conn.execute(
        "SELECT WoTextLC, WoStatus FROM words WHERE WoLgID = ?",
        (language_id,),
    ).fetchall()
    return {row[0]: row[1] for row in rows}
