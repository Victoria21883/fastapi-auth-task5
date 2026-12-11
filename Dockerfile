FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    UV_NO_CACHE=1 UV_COMPILE_BYTECODE=1 PATH="/app/.venv/bin:$PATH"
WORKDIR /app
# Pin the build tool; application dependencies are locked by uv.lock.
RUN pip install --no-cache-dir uv==0.13.4
COPY pyproject.toml uv.lock requirements-postgres.txt ./
RUN uv sync --locked --no-dev --no-install-project \
    && uv pip install --python /app/.venv/bin/python -r requirements-postgres.txt \
    && groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --no-create-home app \
    && mkdir /data && chown app:app /data
COPY --chown=app:app app ./app
COPY --chown=app:app docker/start.sh ./docker/start.sh
USER app
EXPOSE 8000
CMD ["sh", "/app/docker/start.sh"]

FROM base AS test
USER root
RUN uv sync --locked --no-install-project --inexact
COPY --chown=app:app tests ./tests
COPY --chown=app:app scripts ./scripts
COPY --chown=app:app .env.example ./.env.example
USER app
CMD ["pytest", "-q", "-p", "no:cacheprovider"]

FROM base AS production
