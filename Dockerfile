FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev
RUN useradd --create-home app && mkdir /data && chown app /data
USER app
ENV DATABASE_URL=sqlite:////data/saferun.db
EXPOSE 8000
CMD ["sh", "-c", "/app/.venv/bin/uvicorn saferun.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
