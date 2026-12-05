FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

# Optional dependencies, off by default:
#   docker build --build-arg INSTALL_REDIS=true .   # QUEUE_BACKEND=redis
#   docker build --build-arg INSTALL_OTEL=true .    # OTEL_ENABLED=true
# Enabling those features without the matching build arg fails explicitly
# at runtime; it never falls back silently.
ARG INSTALL_REDIS=false
ARG INSTALL_OTEL=false

COPY requirements.txt requirements-redis.txt requirements-otel.txt ./
# Production image excludes test-only tooling (pytest/pytest-asyncio are in
# requirements.txt for local/CI runs). tests/ is also kept out of the build
# context by .dockerignore; docs/ stays because the legal endpoints serve it.
RUN grep -Ev '^(pytest|pytest-asyncio)([<>=!~ ]|$)' requirements.txt > /tmp/requirements-prod.txt \
    && pip install --no-cache-dir -r /tmp/requirements-prod.txt \
    && if [ "$INSTALL_REDIS" = "true" ]; then pip install --no-cache-dir -r requirements-redis.txt; fi \
    && if [ "$INSTALL_OTEL" = "true" ]; then pip install --no-cache-dir -r requirements-otel.txt; fi

# Create unprivileged application user (least privilege principle)
RUN groupadd -g 10001 appgroup && \
    useradd -u 10001 -g appgroup -s /sbin/nologin -M appuser

COPY . .

RUN chown -R appuser:appgroup /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1

# Run Alembic migrations before serving so a fresh PostgreSQL volume works
# with no manual step (production schema is owned by migrations; the app
# only create_all()s for SQLite/development). For multi-replica deploys,
# run migrations once as a separate step and set RUN_MIGRATIONS=false.
CMD ["sh", "-c", "if [ \"$RUN_MIGRATIONS\" != \"false\" ]; then python -m alembic upgrade head; fi && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
