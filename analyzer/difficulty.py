"""Personal difficulty scoring using term statuses and hybrid lemma awareness."""

from __future__ import annotations

import sqlite3

from analyzer.lemmatizer import Lemmatizer


STATUS_IGNORED = 98
STATUS_WELLKNOWN = 99


# Granular status buckets used by score_tokens and the UI breakdown.
BUCKET_KEYS = [
    "well_known",   # status 99
    "level5",       # status 5 (Learned)
    "level4",       # status 4
    "level3",       # status 3
    "level2",       # status 2
    "level1",       # status 1
    "lemma_known",  # status 0 with a known lemma (any level)
    "unknown",      # status 0 with no known lemma
    "ignored",      # status 98
    "stopword",     # filtered before scoring
]


def empty_breakdown() -> dict[str, int]:
    """Return a fresh zeroed breakdown counter dictionary."""
    return {k: 0 for k in BUCKET_KEYS}


def categorize_token(
    token_lc: str,
    knowledge: dict[str, int],
    lemmatizer: Lemmatizer,
) -> tuple[str, float | None]:
    """Categorize and score a single token.

    Returns (bucket_name, difficulty_score). When the bucket is "ignored",
    the difficulty score is None (excluded from the average).

    Difficulty is in [0, 1] where 0 = trivial, 1 = hardest.
    """
    status = knowledge.get(token_lc)

    if status == STATUS_IGNORED:
        return "ignored", None

    if status == STATUS_WELLKNOWN:
        return "well_known", 0.0
    if status == 5:
        return "level5", 0.05
    if status == 4:
        return "level4", 0.20
    if status == 3:
        return "level3", 0.40
    if status == 2:
        return "level2", 0.60
    if status == 1:
        return "level1", 0.80

    # status 0 or None — try to recover via lemma
    lemma = lemmatizer.get_lemma(token_lc)
    if lemma != token_lc:
        lemma_status = knowledge.get(lemma)
        if lemma_status is not None and lemma_status > 0:
            if lemma_status >= 5 or lemma_status == STATUS_WELLKNOWN:
                # Lemma well-known: "jungen" with known "jung" — recognizable
                return "lemma_known", 0.15
            # Lemma being learned: harder, but still bucketed as lemma_known
            lemma_diff = 1.0 - (lemma_status * 0.20)
            return "lemma_known", min(lemma_diff + 0.10, 0.90)

    return "unknown", 1.0


def token_difficulty(
    token_lc: str,
    knowledge: dict[str, int],
    lemmatizer: Lemmatizer,
) -> float | None:
    """Return only the difficulty score for a token (kept for callers)."""
    _, diff = categorize_token(token_lc, knowledge, lemmatizer)
    return diff


def is_stopword(token_lc: str, lemmatizer: Lemmatizer) -> bool:
    """Check if a token is a stopword using spaCy's lexicon."""
    nlp = lemmatizer._nlp
    if nlp is None:
        return False
    return nlp.vocab[token_lc].is_stop


# Backward-compatible alias used by other modules.
_is_stopword = is_stopword


def score_tokens(
    tokens: list[str],
    knowledge: dict[str, int],
    lemmatizer: Lemmatizer,
) -> tuple[list[float], dict[str, int]]:
    """Score tokens, skipping stopwords. Returns (scores, breakdown)."""
    scores: list[float] = []
    breakdown = empty_breakdown()

    for token in tokens:
        token_lc = token.lower()

        if is_stopword(token_lc, lemmatizer):
            breakdown["stopword"] += 1
            continue

        bucket, diff = categorize_token(token_lc, knowledge, lemmatizer)
        breakdown[bucket] += 1
        if diff is not None:
            scores.append(diff)

    return scores, breakdown


def aggregate_difficulty(scores: list[float]) -> tuple[float, float]:
    """Combine token scores into (difficulty, unknown_ratio).

    difficulty = 0.6 * mean(scores) + 0.4 * unknown_ratio
    unknown_ratio = fraction of scores >= 0.9
    """
    if not scores:
        return 0.0, 0.0
    mean_difficulty = sum(scores) / len(scores)
    unknown_ratio = sum(1 for d in scores if d >= 0.9) / len(scores)
    return 0.6 * mean_difficulty + 0.4 * unknown_ratio, unknown_ratio


def scored_total(breakdown: dict[str, int]) -> int:
    """Total token count across scored buckets (excludes ignored / stopword)."""
    return sum(
        breakdown.get(k, 0)
        for k in (
            "well_known", "level5", "level4", "level3", "level2", "level1",
            "lemma_known", "unknown",
        )
    )


def build_knowledge_map(
    conn: sqlite3.Connection, language_id: int
) -> dict[str, int]:
    """Map WoTextLC -> WoStatus for all terms in the language."""
    rows = conn.execute(
        "SELECT WoTextLC, WoStatus FROM words WHERE WoLgID = ?",
        (language_id,),
    ).fetchall()
    return {row[0]: row[1] for row in rows}


# Backward-compatible alias for older callers.
_build_knowledge_map = build_knowledge_map
