# Development

## Running locally

```bash
# backend
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q    # unit tests, plus an end-to-end test against the mock services (needs ffmpeg)
GROOVARR_CONFIG_DIR=/tmp/g/config GROOVARR_MUSIC_DIR=/tmp/g/music GROOVARR_DOWNLOADS_DIR=/tmp/g/dl \
GROOVARR_MOCK_SERVICES=true uvicorn app.main:app --port 8599 --reload

# frontend (proxies /api to :8599)
cd frontend && npm install && npm run dev
```

The API docs are at `/api/docs`. Database changes go through Alembic (`backend/app/db/migrations`), and migrations
run automatically on startup.

## Layout

```
backend/app/   api/ (REST + SSE)  core/ (config, security, logging, events, state machine)
               db/ (models, migrations)  services/ (slskd, spotify, navidrome, lrclib, lrcred, lyrics, scoring, matching,
               transcode, tagging, library, m3u8, health, rate limiting, mocks)
               workers/ (queue engine, processor, scans)  tasks/ (scheduler + task definitions)  utils/
backend/tests/ frontend/ Dockerfile docker-compose.yml .env.example setup.sh docker/entrypoint.sh
```
