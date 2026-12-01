# KASH - AI project planner (Streamlit app + ingest API) in one image.
#   docker compose up --build        -> app on http://localhost:8501, API on http(s)://localhost:3000
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first (cached layer)
COPY requirements.txt .
RUN pip install -r requirements.txt

# Application code (secrets, database and personal files are excluded by .dockerignore)
COPY . .

# Run as a normal user, not root; writable folders for the database, archive and dropped files
RUN useradd --create-home --uid 1000 kash \
    && mkdir -p /app/storage /app/data/archive /app/inbox_drop \
    && touch /app/.env \
    && chown -R kash:kash /app/storage /app/data/archive /app/inbox_drop /app/.env
USER kash

ENV DATABASE_URL=sqlite:////app/storage/kash.db \
    API_HOST=0.0.0.0 \
    API_PORT=3000

EXPOSE 8501 3000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health', timeout=4)" || exit 1

# Default: the web app. docker-compose starts the API from the same image with "python run_api.py".
CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501", "--server.headless=true", \
     "--browser.gatherUsageStats=false"]
