# The agent's AgentCore app on Cloud Run: the runtime dependency group and agent/,
# served by uvicorn on $PORT. The context layer runs beside it as a sidecar.
FROM ghcr.io/astral-sh/uv:0.9.21-python3.12-bookworm-slim

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --only-group runtime --no-install-project
COPY agent agent

RUN useradd --uid 1000 --no-create-home app
USER app
ENV PATH="/app/.venv/bin:$PATH"
CMD ["sh", "-c", "exec uvicorn agent.entrypoint:app --host 0.0.0.0 --port ${PORT}"]
