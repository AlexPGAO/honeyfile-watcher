# honeyfile-monitor
#
# Build:  docker build -t honeyfile-monitor .
# Run:    docker run -d --name honeyfile \
#           -v $(pwd)/config.toml:/app/config.toml:ro \
#           -v $(pwd)/.env:/app/.env:ro \
#           -v honeyfile-data:/root/.honeyfile \
#           -v /path/to/watched/dir:/watched \
#           honeyfile-monitor
#
# Point honeyfile paths in config.toml at /watched/... — the container
# can only see directories you mount into it.

FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

# iproute2 provides `ss` for the active-connections count (optional)
RUN apt-get update && apt-get install -y --no-install-recommends iproute2 \
    && rm -rf /var/lib/apt/lists/*

CMD ["honeyfile", "-c", "/app/config.toml", "watch"]
