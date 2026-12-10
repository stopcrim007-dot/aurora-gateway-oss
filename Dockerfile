# Parity artifact only — production runs natively via systemd, NOT in Docker.
# This image exists to keep dev and prod environments identical and for
# local integration testing.
FROM python:3.12-slim

WORKDIR /app

# System deps kept minimal; SQLite is in the stdlib.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY src/ ./src/
RUN pip install --no-cache-dir .

ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app/src

# Loopback-only by design; do not publish this port.
EXPOSE 8085

CMD ["python", "-m", "aurora_gateway.main"]