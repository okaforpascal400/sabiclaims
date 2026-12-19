# The context layer, the agent's sidecar on Cloud Run: the context dependency group
# and context/, served as on the laptop at http://127.0.0.1:8006/mcp, which only
# the agent's container beside it can reach.
FROM ghcr.io/astral-sh/uv:0.9.21-python3.12-bookworm-slim

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --only-group context --no-install-project
COPY context context

RUN useradd --uid 1000 --no-create-home app
USER app
ENV PATH="/app/.venv/bin:$PATH"
CMD ["python", "-m", "context"]
