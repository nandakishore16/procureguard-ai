FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install runtime deps first for layer caching
COPY pyproject.toml README.md ./
COPY src ./src
COPY datasets ./datasets

RUN pip install --upgrade pip && pip install .

# The reviewer reads the recorded regression metrics from this report.
COPY docs/evaluation-report.json ./docs/evaluation-report.json

# Non-root runtime user
RUN useradd -m -u 10001 appuser && mkdir -p /app/data /app/artifacts && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000 7860

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).read()" || exit 1

CMD ["python", "-m", "procureguard"]
