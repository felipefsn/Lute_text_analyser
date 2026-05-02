# Lute Text Analyzer

A standalone addon for [Lute v3](https://github.com/luteorg/lute-v3) that ranks your books by how well they fit your current vocabulary — helping you pick the most useful reading material at any point in your language learning journey.

It reads your Lute SQLite database in **read-only** mode and never touches your Lute data.

---

## What it does

Select one or more books from your Lute library and click **Analyze Selected**. The analyzer:

1. Reads every token from those books via Lute's `sentences` table.
2. Resolves each token's lemma — using your manual Lute word-parent links first, then a spaCy model as fallback.
3. Scores each token's difficulty using your real Lute statuses (status 1–5, well-known 99, unseen 0).
4. Ranks books by a combination of **vocabulary importance** (how useful the unknown words are across your library) and **learning zone fit** (how close the book's difficulty is to your current level).

The UI has two main views:

- **Books tab** — filterable list of your Lute books with checkboxes. Adjust the *learning preference* slider (challenge vs. comfort) before analyzing.
- **Analysis tab** — overall knowledge-mix doughnut, a bubble chart of all selected books (X = difficulty, Y = importance, color = in/out of your learning zone), a ranked table, and expandable per-book breakdowns.

There is also a **per-book full dashboard** (`/book/<id>`) with difficulty progression across pages, vocabulary coverage curve, top unknown lemmas, and more.

---

## Requirements

- [Docker](https://docs.docker.com/get-docker/) and Docker Compose
- A running [Lute v3](https://github.com/luteorg/lute-v3) instance (Lute itself does not need to be running for the analyzer to work — only the `lute.db` file needs to be accessible)

---

## Quick start

```bash
git clone https://github.com/your-username/lute-text-analyzer.git
cd lute-text-analyzer
```

Open `docker-compose.yml` and edit the two lines marked with comments:
- Set the volume path to the folder on your machine that contains `lute.db`
- Set `LUTE_URL` to where your Lute instance is reachable (default `http://localhost:5001` is usually correct)

Then build and start:

```bash
docker compose up --build
```

Open **http://localhost:5002** in your browser.

---

## Configuration

All settings are in `docker-compose.yml` under `environment:` and `volumes:`.

| Setting | Where | Description |
|---|---|---|
| Volume path | `volumes:` line | Folder on your machine that contains `lute.db` |
| `LUTE_URL` | `environment:` | URL of your Lute instance, used for "Open in Lute" links |
| `SPACY_MODELS` | `environment:` | JSON mapping of Lute language name → spaCy model (see below) |

### Adding language support

spaCy is used for stopword filtering and lemmatization fallback. Without it the analyzer still works, but every word (including articles, prepositions, etc.) counts toward the vocabulary scores.

To enable spaCy for a language:

1. Add a `RUN python -m spacy download <model>` line to the `Dockerfile`.
2. Update `SPACY_MODELS` in `docker-compose.yml` to map your Lute language name to that model.

Example for German + English:
```yaml
- 'SPACY_MODELS={"German": "de_core_news_sm", "English": "en_core_web_sm"}'
```

The language name must match exactly what you named it inside Lute. Available spaCy models: https://spacy.io/models

---

## How the scoring works

### Difficulty

Each token gets a difficulty score based on your Lute status for it (or its lemma):

| Lute status | Difficulty | Meaning |
|---|---|---|
| 99 — well-known | 0.00 | Fully easy |
| 5 | 0.05 | Almost known |
| 4 | 0.20 | |
| 3 | 0.40 | |
| 2 | 0.60 | |
| 1 | 0.80 | Just started |
| 0 + lemma well-known | 0.15 | Unseen form, known root |
| 0 + lemma being learned | up to 0.90 | Unseen form, partially known root |
| 0 — unseen | 1.00 | Fully unknown |
| 98 — ignored | excluded | Not counted |

Book-level difficulty combines the mean token difficulty (60%) and the fraction of fully-unknown tokens (40%).

### Importance

A lemma's importance measures how useful it would be to learn — based on how frequently it appears across your *selected* books and how evenly it's distributed (a word that appears in many books is more important than one that only appears once in a single book). This is computed via a U-score: `frequency_rank_percentile × normalized_dispersion`.

### Ranking

Books are ranked using a **learning zone** approach. You set a target difficulty with the slider. Books within ±0.05 of the target are **in zone** and always rank above out-of-zone books. Within a zone, books are sorted by how close they are to the target, then by importance as a tiebreaker.

For full algorithm details see [`DOCUMENTATION.md`](DOCUMENTATION.md) or the in-app manual at `/manual`.

---

## Running without Docker (development)

```bash
pip install -e .
LUTE_DB_PATH=/path/to/lute/data/lute.db \
LUTE_URL=http://localhost:5001 \
SPACY_MODELS='{"German": "de_core_news_sm"}' \
python -m analyzer
```

Requires Python 3.10+ and the spaCy models you want to use already installed.
