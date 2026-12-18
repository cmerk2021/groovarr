# syntax=docker/dockerfile:1.7
# ---------------------------------------------------------------------------
# Groovarr: multi-stage, multi-arch (linux/amd64, linux/arm64)
# ---------------------------------------------------------------------------

ARG PYTHON_VERSION=3.12
ARG DEBIAN_RELEASE=bookworm

# 1) Frontend build -----------------------------------------------------------
FROM --platform=$BUILDPLATFORM node:22-bookworm-slim AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# 2) rsgain build (no arm64 binaries upstream, so build from source) ----------
FROM python:${PYTHON_VERSION}-slim-${DEBIAN_RELEASE} AS rsgain
ARG RSGAIN_VERSION=3.6
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential cmake pkg-config git ca-certificates \
        libebur128-dev libtag1-dev libavformat-dev libavcodec-dev libswresample-dev libavutil-dev \
        libfmt-dev libinih-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
RUN (git clone --depth 1 --branch "v${RSGAIN_VERSION}" https://github.com/complexlogic/rsgain.git /src/rsgain \
        || git clone --depth 1 https://github.com/complexlogic/rsgain.git /src/rsgain) \
    && cmake -S /src/rsgain -B /src/build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr/local \
    && cmake --build /src/build -j"$(nproc)" \
    && cmake --install /src/build \
    && strip /usr/local/bin/rsgain

# 3) Python dependencies ------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim-${DEBIAN_RELEASE} AS pydeps
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
COPY backend/requirements.txt /tmp/requirements.txt
RUN python -m venv /opt/venv && /opt/venv/bin/pip install -r /tmp/requirements.txt

# 4) Runtime ------------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim-${DEBIAN_RELEASE}
LABEL org.opencontainers.image.title="Groovarr" \
      org.opencontainers.image.version="2.0.0" \
      org.opencontainers.image.description="Soulseek (slskd) to Navidrome music acquisition and library manager" \
      org.opencontainers.image.licenses="MIT"

RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg gosu tzdata ca-certificates \
        libebur128-1 libtag1v5 libfmt9 libinih1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=rsgain /usr/local/bin/rsgain /usr/local/bin/rsgain
COPY --from=pydeps /opt/venv /opt/venv
RUN rsgain --version >/dev/null && ffmpeg -version >/dev/null && ffprobe -version >/dev/null

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    GROOVARR_STATIC_DIR=/app/static \
    GROOVARR_CONFIG_DIR=/config \
    GROOVARR_MUSIC_DIR=/music \
    GROOVARR_DOWNLOADS_DIR=/downloads \
    GROOVARR_ORIGINALS_DIR=/music-originals \
    PUID=1000 PGID=1000 UMASK=002 TZ=UTC

WORKDIR /app
COPY backend/app /app/app
COPY backend/alembic.ini /app/alembic.ini
COPY --from=frontend /src/dist /app/static
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod 0755 /entrypoint.sh && mkdir -p /config /music /downloads

EXPOSE 8484
VOLUME ["/config"]
HEALTHCHECK --interval=30s --timeout=10s --start-period=90s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8484/api/health', timeout=8).status == 200 else 1)"

ENTRYPOINT ["/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8484", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-access-log"]
