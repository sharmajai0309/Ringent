#!/usr/bin/env bash
# Start the whole local Ringent stack. Safe to run again at any time.
#
#   ./start.sh            infra + migrations + backend + a fresh UI build served on port 3100
#   UI_PORT=3200 ./start.sh
#   ./start.sh --no-build  reuse the UI build that is already there (much lighter on memory)
#
# Whatever is already running is left alone (Docker, the database, Redis, MinIO, the
# backend). The UI is rebuilt on every run, so the old UI process is stopped and the new
# build takes over the port. Stop everything with ./stop.sh.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

UI_PORT="${UI_PORT:-3100}"
BUILD_UI=true
[[ "${1:-}" == "--no-build" ]] && BUILD_UI=false
BACKEND_PORT="${UVICORN_BASE_PORT:-8000}"
COMPOSE_FILE="docker-compose-local.yaml"
# The Docker project is named in docker-compose-local.yaml (name: ringent). Containers are
# ringent-*, data volumes ringent_*. (They used to be ringsaathi_*; those old volumes are
# kept untouched as a backup and can be removed once the new ones are confirmed.)
RUN_DIR="$ROOT/run"
LOG_DIR="$ROOT/logs"
DOCKER_APP="${DOCKER_APP:-/Users/jai/Desktop/Docker.app}"

say() { printf '\n==> %s\n' "$*"; }
ok() { curl -fsS -m 3 -o /dev/null "$1" 2>/dev/null; }

mkdir -p "$RUN_DIR" "$LOG_DIR"

# 1) Docker ------------------------------------------------------------------------------
say "Docker"
if ! docker info >/dev/null 2>&1; then
  echo "Docker is not running; starting it..."
  if [[ "$(uname)" == "Darwin" ]]; then
    if [[ -d "$DOCKER_APP" ]]; then open -g "$DOCKER_APP"; else open -g -a Docker; fi
  else
    sudo systemctl start docker
  fi
  for _ in $(seq 1 90); do docker info >/dev/null 2>&1 && break; sleep 2; done
  docker info >/dev/null 2>&1 || { echo "Docker did not come up in 3 minutes." >&2; exit 1; }
fi
echo "Docker is running."

# 2) Infrastructure: Postgres, Redis, MinIO ---------------------------------------------
say "Infrastructure (Postgres, Redis, MinIO)"
# Starts only what is down, leaves healthy containers alone, waits until all are healthy.
docker compose -f "$COMPOSE_FILE" up -d --wait

# 3) Python environment and migrations ----------------------------------------------------
say "Database migrations"
# shellcheck disable=SC1091
source "$ROOT/venv/bin/activate"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
"$ROOT/scripts/run_migrate.sh"

# 4) Backend ------------------------------------------------------------------------------
say "Backend (port $BACKEND_PORT)"
# Always restarted: only the API reloads itself on a code change. The ARQ worker, the
# campaign orchestrator and the ARI manager keep the code they started with, so leaving a
# running backend alone left background jobs on old code. start_services_dev.sh stops the
# old processes first.
if ok "http://127.0.0.1:$BACKEND_PORT/api/v1/health"; then
  echo "Backend is running; restarting it so every process has the current code."
fi
"$ROOT/scripts/start_services_dev.sh"

# 5) UI: build, then serve on $UI_PORT -------------------------------------------------------
say "UI build"
cd "$ROOT/ui"
if [[ ! -x node_modules/.bin/next ]]; then
  echo "node_modules is missing; installing from the lockfile..."
  npm ci --no-audit --no-fund
fi
if $BUILD_UI || [[ ! -f .next/BUILD_ID ]]; then
  # The repo's own Dockerfile uses this heap size; Node's default runs out on a laptop.
  NODE_OPTIONS="--max-old-space-size=${UI_BUILD_HEAP_MB:-4096}" npm run build
else
  echo "Skipping the build (--no-build): serving the existing one."
fi

say "UI (port $UI_PORT)"
UI_PID_FILE="$RUN_DIR/ui.pid"
if [[ -f "$UI_PID_FILE" ]] && kill -0 "$(cat "$UI_PID_FILE")" 2>/dev/null; then
  kill "$(cat "$UI_PID_FILE")" 2>/dev/null || true
fi
old="$(lsof -ti "tcp:$UI_PORT" -sTCP:LISTEN 2>/dev/null || true)"
if [[ -n "$old" ]]; then kill $old 2>/dev/null || true; fi
for _ in $(seq 1 15); do
  [[ -z "$(lsof -ti "tcp:$UI_PORT" -sTCP:LISTEN 2>/dev/null || true)" ]] && break
  sleep 1
done
nohup npx next start -p "$UI_PORT" >"$LOG_DIR/ui.log" 2>&1 &
echo $! >"$UI_PID_FILE"
for _ in $(seq 1 45); do ok "http://127.0.0.1:$UI_PORT" && break; sleep 2; done
ok "http://127.0.0.1:$UI_PORT" || { echo "UI did not answer on port $UI_PORT; see $LOG_DIR/ui.log" >&2; exit 1; }

say "Ready"
echo "  App:      http://localhost:$UI_PORT"
echo "  Backend:  http://localhost:$BACKEND_PORT"
echo "  Logs:     $LOG_DIR (UI: $LOG_DIR/ui.log)"
echo "  Stop:     ./stop.sh"
