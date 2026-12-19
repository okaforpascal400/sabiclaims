# The backend on Cloud Run: the server dependency group, backend/, data/ and
# context/, which seeding an empty database reads, served by uvicorn on $PORT.
FROM ghcr.io/astral-sh/uv:0.9.21-python3.12-bookworm-slim

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --only-group server --no-install-project
COPY backend backend
COPY data data
COPY context context

RUN useradd --uid 1000 --no-create-home app
USER app
ENV PATH="/app/.venv/bin:$PATH"
CMD ["sh", "-c", "exec uvicorn backend.main:app --host 0.0.0.0 --port ${PORT}"]
