FROM python:3.12-slim

# Runtime tools used by run_command/run_python/git on either host OS.
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && git config --system --add safe.directory /workspace \
    && pip install --no-cache-dir pytest

ENV PYTHONDONTWRITEBYTECODE=1 HOME=/workspace
WORKDIR /workspace
