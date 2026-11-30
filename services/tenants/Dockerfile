FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY src/tenants src/tenants
COPY src/platform_http src/platform_http
COPY services/tenants services/tenants
ENV PYTHONPATH=/app/src PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1
USER 10001
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "tenants:create_app()"]
