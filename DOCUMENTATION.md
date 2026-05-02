# Lute Text Analyzer — Project Documentation

A standalone Flask addon that reads a [Lute v3](https://github.com/luteorg/lute-v3) SQLite database in **read-only** mode and ranks books by a personalized recommendation algorithm. Runs on its own port; doesn't share code with Lute.

---

## 1. What it does

When the user picks books in the UI and clicks **Analyze Selected**, the addon:

1. Pulls every page's tokens for those books from Lute's `sentences` table (zero-width-space split).
2. Resolves each token's lemma via a hybrid lookup: **Lute's `wordparents` table first** (user's manual mappings), **then spaCy** as fallback.
3. Scores every token's difficulty using the user's Lute statuses (1–5, 99=well-known, 98=ignored, 0=unseen) — including a "lemma is known" boost for unseen forms whose parent the user knows.
4. Computes three book-level scores (Importance, Readability, Learning zone), combines them into a Final score using slider-tuned weights, sorts.
5. Sends a JSON payload to the frontend, which renders: an overall doughnut, a books-vs-library bubble chart, a slim ranking table, and inline expandable per-book details.

There's also a **per-book full-page dashboard** (`/book/<id>`) with progression-across-pages, vocabulary coverage curve, top unknown lemmas, etc.

---

## 2. Project structure

```
lute-text-analyzer/
├── pyproject.toml
├── Dockerfile
├── docker-compose.yml
├── DOCUMENTATION.md          # This file
└── analyzer/
    ├── __init__.py
    ├── __main__.py           # `python -m analyzer`
    ├── app.py                # Flask factory, blueprint registration
    ├── config.py             # Env-driven Config (LUTE_DB_PATH, LUTE_URL, ANALYZER_PORT, SPACY_MODELS)
    ├── db.py                 # Read-only SQLite connection (`?mode=ro`) per request
    ├── tokenizer.py          # Pulls tokens from `sentences.SeText` (ZWS split). Whitespace fallback.
    ├── lemmatizer.py         # Lemmatizer class: wordparents table → spaCy fallback. Has batch_lemmatize().
    ├── difficulty.py         # Per-token scoring: categorize_token, score_tokens, aggregate_difficulty, BUCKET_KEYS, build_knowledge_map
    ├── analyzer_service.py   # Frequency, dispersion (Shannon entropy), U-score per lemma
    ├── recommendation.py     # Importance, Readability, Learning Zone → Final score; slider_weights()
    ├── routes/
    │   ├── books.py          # / and /api/books — book listing + filters
    │   ├── analysis.py       # POST /analysis/analyze
    │   ├── book_detail.py    # /book/<id> page + /book/<id>/data JSON
    │   └── manual.py         # /manual — user-facing explanation of the algorithms
    ├── templates/
    │   ├── base.html         # Header, nav, blocks
    │   ├── books.html        # Books tab + Analysis tab (the main UI)
    │   ├── book_detail.html  # Per-book full dashboard
    │   └── manual.html       # Algorithm reference
    └── static/css/style.css
```

---

## 3. Lute DB schema (the bits we read)

We never write. Tables consulted:

| Table          | Columns used                                                            |
|----------------|-------------------------------------------------------------------------|
| `languages`    | `LgID`, `LgName`, `LgParserType`                                        |
| `books`        | `BkID`, `BkLgID`, `BkTitle`, `BkArchived`                               |
| `texts`        | `TxID`, `TxBkID`, `TxText`, `TxOrder`, `TxWordCount`                    |
| `sentences`    | `SeTxID`, `SeOrder`, `SeText` (ZWS-joined tokens — `chr(0x200B)`)       |
| `words`        | `WoID`, `WoLgID`, `WoTextLC`, `WoStatus` (0/1-5/98/99)                  |
| `wordparents`  | `WpWoID` (child) → `WpParentWoID` (parent/lemma)                        |
| `tags2`        | `T2ID`, `T2Text` (book tags)                                            |
| `booktags`     | `BtBkID`, `BtT2ID`                                                      |

Lute's status meanings (don't change these unless Lute does):
- **0** unseen / unknown
- **1–5** learning stages (1 = just started, 5 = learned)
- **98** explicitly ignored — never scored
- **99** well-known — counts as fully easy

---

## 4. Pipeline & data shapes

### tokenizer.py
- `get_tokens_for_book(conn, book_id) → {tx_id: [token, ...]}`
- Pulls `SeText`, splits on `​`, strips boundary punctuation. Falls back to whitespace if no sentences exist.

### lemmatizer.py — `Lemmatizer` class
- Built once per analysis with `(conn, language_id, spacy_models, language_name)`.
- `_parent_map`: dict from `wordparents` lookup, built in `__init__`.
- `_nlp`: spaCy model if `language_name` is in `SPACY_MODELS` env var; else `None`.
- `get_lemma(token_lc)`: parent_map → spaCy → token itself.
- `batch_lemmatize(tokens_lc)` uses `nlp.pipe()` for speed; cached in `_spacy_cache`.

### difficulty.py
Core constants:
- `STATUS_IGNORED = 98`, `STATUS_WELLKNOWN = 99`
- `BUCKET_KEYS = ['well_known', 'level5', 'level4', 'level3', 'level2', 'level1', 'lemma_known', 'unknown', 'ignored', 'stopword']`

Functions:
- `categorize_token(token_lc, knowledge, lemmatizer) → (bucket, difficulty | None)` — central scoring logic. Returns `("ignored", None)` for ignored tokens.
- `score_tokens(tokens, knowledge, lemmatizer) → (scores, breakdown)` — iterates, skips stopwords, accumulates breakdown.
- `aggregate_difficulty(scores) → (difficulty, unknown_ratio)` where `difficulty = 0.6 * mean(scores) + 0.4 * unknown_ratio` and `unknown_ratio = fraction of scores >= 0.9`.
- `is_stopword(token_lc, lemmatizer)` — uses `nlp.vocab[token].is_stop`. Returns `False` if no spaCy model.
- `scored_total(breakdown)` — sums all non-stopword/non-ignored buckets.
- `build_knowledge_map(conn, lang_id) → {WoTextLC: WoStatus}`.

Difficulty mapping per status:
| Status | Difficulty | Bucket |
|--------|------------|--------|
| 99 | 0.00 | well_known |
| 5 | 0.05 | level5 |
| 4 | 0.20 | level4 |
| 3 | 0.40 | level3 |
| 2 | 0.60 | level2 |
| 1 | 0.80 | level1 |
| 0 + lemma well-known | 0.15 | lemma_known |
| 0 + lemma being learned | `(1 − ls·0.2) + 0.1` capped 0.9 | lemma_known |
| 0 + no known lemma | 1.00 | unknown |
| 98 | excluded | ignored |

### analyzer_service.py
- `analyze_books(conn, book_ids, lemmatizer, tokens_by_book=None) → AnalysisResult`
- Builds `lemma_counts`, `lemma_word_forms`, `lemma_per_text`. Computes `dispersion = normalized Shannon entropy` and `u_score = freq_rank_percentile × dispersion` per lemma.

### recommendation.py
Constants at top of file (the **tuning knobs**):
```python
DEFAULT_TARGET_DIFFICULTY = 0.25  # default target if the request doesn't specify one
TOLERANCE = 0.05                  # half-width of the in-zone band
SWEET_WIDTH = 0.10                # informational only — used by the UI for bubble-chart color coding
```

Functions:
- `learning_zone_score(difficulty_score, target_difficulty)` — Gaussian peaking when `difficulty_score == target_difficulty`. Computed for every book and exposed in JSON, but **does not** participate in the sort. Used by the frontend to color the bubble chart (green/orange/gray).
- `importance_from_tokens(tokens, lemma_importance, lemmatizer)` — average U-score over non-stopword tokens (lemma-resolved).
- `rank_books_by_recommendation(..., target_difficulty) → (list[BookRecommendation], weights_dict)`

Sort is **lexicographic**, not a single scalar:
```
bin = "in_zone"     if |difficulty_score − target_difficulty| ≤ TOLERANCE
    = "below_zone"  if difficulty_score <  target_difficulty − TOLERANCE
    = "above_zone"  if difficulty_score >  target_difficulty + TOLERANCE

bin_priority   = {in_zone: 0, below_zone: 1, above_zone: 2}
edge_distance  = max(0, |difficulty_score − target_difficulty| − TOLERANCE)
sort_key       = (bin_priority, edge_distance, −imp_norm)
```
Books are sorted ascending by `sort_key`. An `in_zone` book always outranks any `below_zone` / `above_zone` book regardless of importance. Within a bin, books closer to the target win; importance breaks any further ties. `imp_norm` (0–1, batch-normalized importance) is exposed in the JSON and used by the UI to render a 1–5 star vocabulary rating. `final_score` is currently set to `imp_norm` (kept for JSON shape compatibility); the actual rank is determined by the sort key, and the UI shows rank (#N of M).

---

## 5. UI layout

### `/` — Books tab + Analysis tab (single page, JS-controlled tabs)

**Books tab:**
- Filters: language dropdown, tag dropdown, title search.
- **Learning preference slider** (0–100, persisted in `localStorage` under `lute-text-analyzer.learningPreference`).
- Book listing table with checkboxes. **Analyze Selected** button posts to `/analysis/analyze`.

**Analysis tab** (hidden until first analysis):
- Summary banner.
- **Overall knowledge mix** doughnut — all 10 buckets across all selected books.
- **Books in your library** bubble chart — X=difficulty, Y=importance, size=tokens, color=learning-zone-fit (green/orange/gray), selected book has a thick blue border. Click a dot to open inline details.
- **Book ranking** table: only **#, Book, Difficulty, Action** columns. Default order = backend's final-score sort. Click *Difficulty* to re-sort. *Details* button toggles inline expansion.
- **Inline detail row** (inserted directly below the clicked row): per-book doughnut + scores + 10-bucket breakdown.
- **Important lemmas** table — top 500 lemmas, sortable.

### `/book/<id>` — Full per-book dashboard

- Overview cards (difficulty, % known, % unknown, totals).
- Knowledge donut.
- Knowledge by frequency tier (top 50 / 51-200 / 201-500 / 501-1000 / 1001+).
- Difficulty progression across pages (line chart).
- New unique words per page (bar chart).
- Vocabulary coverage curve (cumulative).
- **Top unknown lemmas** (grouped by lemma, with surface forms listed).
- **Words still being learned** (most-frequent learning words).

### `/manual` — explains all formulas, status mapping, slider effects, tuning hints.

---

## 6. JSON shapes

### `POST /analysis/analyze`
Request:
```json
{ "book_ids": [1, 2, 3], "target_difficulty": 0.25, "scope": "selected" }
```
Response (truncated):
```json
{
  "status": "ok",
  "language": "German",
  "total_tokens": 12345,
  "total_unique_lemmas": 4321,
  "total_texts": 47,
  "lemmas": [{ "lemma": "...", "frequency": 12, "dispersion": 0.85, "u_score": 0.42, "user_status": 5, "word_forms": "..." }, ...],
  "recommendations": [
    {
      "book_id": 7, "book_title": "...",
      "importance_score": 0.31, "imp_norm": 0.74, "readability_score": 0.72,
      "learning_zone_score": 0.88,
      "final_score": 0.74,
      "difficulty": 0.28, "unknown_ratio": 0.04, "level1_ratio": 0.06,
      "total_tokens": 3210, "unique_tokens": 892, "pages": 12,
      "breakdown": { "well_known": 1500, "level5": 200, "level4": 150, "level3": 80, "level2": 40, "level1": 60, "lemma_known": 90, "unknown": 30, "ignored": 5, "stopword": 1055 },
      "bin": "in_zone"
    }, ...
  ],
  "weights": { "target_difficulty": 0.25, "tolerance": 0.05, "sweet_width": 0.10 }
}
```

### `GET /book/<id>/data`
Returns: `book_id`, `book_title`, `language`, `overall {difficulty, unknown_ratio, total_tokens, unique_tokens, pages, breakdown}`, `page_progression []`, `top_unknown [{lemma, count, forms[]}]`, `top_learning []`, `coverage_curve []`, `new_words_per_page []`, `frequency_tiers []`.

---

## 7. Running

### Conda (development)
```bash
pip install -e .
LUTE_DB_PATH=/path/to/lute/data/lute.db \
LUTE_URL=http://localhost:5001 \
SPACY_MODELS='{"German": "de_core_news_sm"}' \
python -m analyzer
```

### Docker
```bash
cp .env.example .env   # then edit LUTE_DATA_DIR (and SPACY_MODELS if needed)
docker compose up --build
```
The compose file mounts `LUTE_DATA_DIR` as `/lute_data:ro`. Dockerfile runs `python -m spacy download de_core_news_sm` during build. To support more languages, add more `spacy download` lines to the Dockerfile and extend `SPACY_MODELS`.

### Env vars
- `LUTE_DB_PATH` (required) — absolute path to `lute.db`.
- `LUTE_URL` — where Lute is reachable for "Read in Lute" links. Default `http://localhost:5001`.
- `ANALYZER_PORT` — addon's own port. Default `5002`.
- `SPACY_MODELS` — JSON dict mapping `LgName` → spaCy model name. Example: `{"German": "de_core_news_sm", "English": "en_core_web_sm"}`.

The `pyproject.toml` uses Flit and declares the package via `[tool.flit.module] name = "analyzer"` (the project name has hyphens but the module doesn't).

---

## 8. Common edits / extension points

| You want to… | Edit this |
|---|---|
| Change difficulty per status | `difficulty.py::categorize_token` |
| Re-bucket how statuses appear in the donut | `BUCKET_KEYS` in `difficulty.py` + `BUCKET_LABELS`/`BUCKET_COLORS`/`BUCKET_ORDER` in `books.html` and `book_detail.html` |
| Change the recommendation formula | `recommendation.py::rank_books_by_recommendation` |
| Tune the in-zone tolerance | `TOLERANCE` at the top of `recommendation.py` |
| Change the bubble-chart bell width (color coding only) | `SWEET_WIDTH` at the top of `recommendation.py` |
| Override the stopword set | `difficulty.py::is_stopword` (currently uses spaCy's `is_stop`) |
| Add a new column to the ranking table | `RANKING_COLUMNS` array in `books.html` + `rankingRowHtml()` |
| Add a chart to the per-book page | `book_detail.html` (template) + `routes/book_detail.py::detail_data` (data) |
| Change the top-N lemmas returned | `routes/analysis.py` (`result.lemma_stats[:500]`) |
| Add a new language | install its spaCy model + add it to `SPACY_MODELS` env var with the matching `LgName` |

---

## 9. Notes & gotchas

- **Read-only SQLite** is enforced via `sqlite3.connect(f"file:{path}?mode=ro", uri=True)` in `db.py`. Even an accidental write attempt would raise.
- **Sentences fallback**: books that have never been opened in Lute have no rows in `sentences`. The tokenizer falls back to whitespace splitting `TxText`. Acceptable for space-delimited languages, less great for CJK.
- **Stopwords require spaCy**: if a language isn't configured in `SPACY_MODELS`, no stopwords are filtered and every token enters the score. This is fine for tiny corpora but skews the importance score for big ones.
- **Manual lemma associations beat spaCy**: if the user sets a parent in Lute, that takes precedence over spaCy's lemmatizer output. Encourage users to fix bad lemmatizations there.
- **Token cleanup**: tokens are lowercased by the time they reach scoring. Boundary punctuation is stripped (`hello!` → `hello`); internal apostrophes/hyphens are kept (`don't`, `well-known`).
- **Importance is corpus-dependent**: U-scores are computed across the *selected* books, so importance is relative to the analysis batch. Selecting different books gives different importance values.
- **Ranking is lexicographic, not a single scalar**: the recommender bins each book around the user's `target_difficulty` (with `TOLERANCE = 0.05`) and sorts by `(bin_priority, edge_distance, −imp_norm)`. The `final_score` field still appears in the JSON for compatibility but currently equals `imp_norm`; do not interpret it as the cross-bin order.
- **In-zone is hard-gated**: a high-importance book that's far above the target will still rank below an in-zone book. By design — frustration-zone reading harms learning more than under-challenge does. Move the slider to bring those books into the zone.

---

## 10. Reference: Manual page (`/manual`)

The user-facing explanation lives in `analyzer/templates/manual.html`. Keep it in sync when you change algorithms — the manual is meant to mirror the actual code, not aspirational behavior. Each section names the source file responsible.
