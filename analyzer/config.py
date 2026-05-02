"""Configuration from environment variables."""

from __future__ import annotations

import json
import os


class Config:
    """Addon configuration read from environment variables."""

    def __init__(self):
        self.db_path: str = os.environ.get("LUTE_DB_PATH", "")
        self.lute_url: str = os.environ.get("LUTE_URL", "http://localhost:5001")
        self.port: int = int(os.environ.get("ANALYZER_PORT", "5002"))

        # JSON mapping: {"German": "de_core_news_sm", "English": "en_core_web_sm"}
        raw = os.environ.get("SPACY_MODELS", "{}")
        self.spacy_models: dict[str, str] = json.loads(raw)

    def validate(self) -> list[str]:
        """Return a list of validation errors (empty if config is valid)."""
        errors = []
        if not self.db_path:
            errors.append("LUTE_DB_PATH environment variable is required")
        elif not os.path.isfile(self.db_path):
            errors.append(f"Database file not found: {self.db_path}")
        return errors
