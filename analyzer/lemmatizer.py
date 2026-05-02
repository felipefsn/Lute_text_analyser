"""Hybrid lemmatization: Lute wordparents first, spaCy fallback."""

from __future__ import annotations

import sqlite3
from functools import lru_cache


class Lemmatizer:
    """Two-tier lemmatizer: Lute manual parents, then spaCy automatic."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        language_id: int,
        spacy_models: dict[str, str] | None = None,
        language_name: str = "",
    ):
        self._conn = conn
        self._language_id = language_id
        self._parent_map = self._build_parent_map()
        self._nlp = self._load_spacy(spacy_models or {}, language_name)
        self._spacy_cache: dict[str, str] = {}

    def _build_parent_map(self) -> dict[str, str]:
        """Build {child_lc: parent_lc} from Lute's wordparents table."""
        rows = self._conn.execute(
            """
            SELECT child.WoTextLC, parent.WoTextLC
            FROM wordparents wp
            JOIN words child ON child.WoID = wp.WpWoID
            JOIN words parent ON parent.WoID = wp.WpParentWoID
            WHERE child.WoLgID = ?
            """,
            (self._language_id,),
        ).fetchall()
        return {row[0]: row[1] for row in rows}

    def _load_spacy(
        self, spacy_models: dict[str, str], language_name: str
    ):
        """Load the spaCy model for this language, if configured."""
        model_name = spacy_models.get(language_name)
        if not model_name:
            return None

        try:
            import spacy

            nlp = spacy.load(model_name)
            for pipe_name in ("parser", "ner", "textcat"):
                if pipe_name in nlp.pipe_names:
                    nlp.disable_pipe(pipe_name)
            return nlp
        except (ImportError, OSError) as e:
            print(f"Warning: Could not load spaCy model '{model_name}': {e}")
            return None

    def get_lemma(self, token_lc: str) -> str:
        """Get the lemma for a lowercase token.

        Priority:
        1. Lute's wordparents table (user's manual mappings)
        2. spaCy automatic lemmatization
        3. The token itself (no lemma found)
        """
        # 1. Check Lute parents
        parent = self._parent_map.get(token_lc)
        if parent:
            return parent

        # 2. spaCy fallback
        if self._nlp is not None:
            if token_lc not in self._spacy_cache:
                doc = self._nlp(token_lc)
                if doc and len(doc) > 0:
                    lemma = doc[0].lemma_.strip().lower()
                    if lemma and lemma != "-pron-":
                        self._spacy_cache[token_lc] = lemma
                    else:
                        self._spacy_cache[token_lc] = token_lc
                else:
                    self._spacy_cache[token_lc] = token_lc
            return self._spacy_cache[token_lc]

        # 3. No lemma found
        return token_lc

    def batch_lemmatize(self, tokens_lc: list[str]) -> dict[str, str]:
        """Lemmatize a batch of tokens efficiently.

        Uses spaCy's pipe() for batch processing when available.
        Returns {token_lc: lemma_lc}.
        """
        result: dict[str, str] = {}
        need_spacy: list[str] = []

        for tok in tokens_lc:
            parent = self._parent_map.get(tok)
            if parent:
                result[tok] = parent
            elif tok in self._spacy_cache:
                result[tok] = self._spacy_cache[tok]
            else:
                need_spacy.append(tok)

        if need_spacy and self._nlp is not None:
            for doc in self._nlp.pipe(need_spacy, batch_size=256):
                token_text = doc.text.strip().lower()
                if doc and len(doc) > 0:
                    lemma = doc[0].lemma_.strip().lower()
                    if not lemma or lemma == "-pron-":
                        lemma = token_text
                else:
                    lemma = token_text
                self._spacy_cache[token_text] = lemma
                result[token_text] = lemma
        elif need_spacy:
            for tok in need_spacy:
                result[tok] = tok

        return result
