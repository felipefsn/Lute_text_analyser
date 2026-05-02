"""Flask application factory and entry point."""

from __future__ import annotations

import sys

from flask import Flask

from analyzer.config import Config
from analyzer.db import init_app as init_db
from analyzer.routes import books, analysis, book_detail, manual


def create_app(config: Config | None = None) -> Flask:
    """Create and configure the Flask application."""
    if config is None:
        config = Config()

    errors = config.validate()
    if errors:
        for err in errors:
            print(f"ERROR: {err}", file=sys.stderr)
        sys.exit(1)

    app = Flask(__name__)
    app.config["DB_PATH"] = config.db_path
    app.config["LUTE_URL"] = config.lute_url
    app.config["SPACY_MODELS"] = config.spacy_models

    init_db(app)

    app.register_blueprint(books.bp)
    app.register_blueprint(analysis.bp)
    app.register_blueprint(book_detail.bp)
    app.register_blueprint(manual.bp)

    return app


def main():
    """Run the development server."""
    config = Config()
    app = create_app(config)

    print(f"Lute Text Analyzer running on http://localhost:{config.port}")
    print(f"Database: {config.db_path}")
    print(f"Lute URL: {config.lute_url}")

    app.run(host="0.0.0.0", port=config.port, debug=True)


if __name__ == "__main__":
    main()
