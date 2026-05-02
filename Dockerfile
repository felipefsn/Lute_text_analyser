FROM python:3.11-slim

WORKDIR /app

COPY pyproject.toml .
COPY analyzer/ analyzer/

RUN pip install --no-cache-dir . && \
    python -m spacy download de_core_news_sm

EXPOSE 5002

CMD ["python", "-m", "analyzer.app"]
