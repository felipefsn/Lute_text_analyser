"""Extract tokens from Lute's pre-parsed sentences table."""

from __future__ import annotations

import re
import sqlite3

ZWS = "​"

# Strip leading/trailing characters that aren't letters or digits.
# Keeps internal apostrophes/hyphens (e.g. "don't", "well-known").
_STRIP_BOUNDARY = re.compile(r"^[^\w]+|[^\w]+$", re.UNICODE)


def _clean_token(raw: str) -> str:
    """Trim boundary punctuation. Returns '' if the result has no letters."""
    cleaned = _STRIP_BOUNDARY.sub("", raw)
    if not cleaned or not any(c.isalpha() for c in cleaned):
        return ""
    return cleaned


def get_tokens_for_text(conn: sqlite3.Connection, tx_id: int) -> list[str]:
    """Extract word tokens from the sentences table for a given text/page.

    Lute stores parsed sentences as zero-width-space-joined token strings.
    Splitting on ZWS recovers the exact tokens Lute produced.
    """
    rows = conn.execute(
        "SELECT SeText FROM sentences WHERE SeTxID = ? ORDER BY SeOrder",
        (tx_id,),
    ).fetchall()

    tokens: list[str] = []
    for row in rows:
        se_text = row["SeText"]
        if se_text is None:
            continue
        for part in se_text.split(ZWS):
            cleaned = _clean_token(part)
            if cleaned:
                tokens.append(cleaned)
    return tokens


def get_tokens_for_text_fallback(
    conn: sqlite3.Connection, tx_id: int
) -> list[str]:
    """Fallback: split TxText on whitespace for texts with no parsed sentences."""
    row = conn.execute("SELECT TxText FROM texts WHERE TxID = ?", (tx_id,)).fetchone()
    if row is None or row["TxText"] is None:
        return []
    tokens: list[str] = []
    for word in row["TxText"].split():
        cleaned = _clean_token(word)
        if cleaned:
            tokens.append(cleaned)
    return tokens


def get_tokens_for_book(
    conn: sqlite3.Connection, book_id: int
) -> dict[int, list[str]]:
    """Get tokens for all texts/pages in a book.

    Returns {tx_id: [token, token, ...]} for every text in the book.
    Uses sentence-based extraction, falling back to whitespace split.
    """
    texts = conn.execute(
        "SELECT TxID FROM texts WHERE TxBkID = ? ORDER BY TxOrder",
        (book_id,),
    ).fetchall()

    result: dict[int, list[str]] = {}
    for row in texts:
        tx_id = row["TxID"]
        tokens = get_tokens_for_text(conn, tx_id)
        if not tokens:
            tokens = get_tokens_for_text_fallback(conn, tx_id)
        result[tx_id] = tokens

    return result
