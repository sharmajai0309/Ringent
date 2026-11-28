#!/usr/bin/env bash
# Stop the local Ringent stack started by ./start.sh.
#
#   ./stop.sh               UI, backend and the Docker infrastructure (data is kept)
#   ./stop.sh --keep-infra  leave Postgres, Redis and MinIO running
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

UI_PORT="${UI_PORT:-3100}"
COMPOSE_FILE="docker-compose-local.yaml"
# The Docker project is named in docker-compose-local.yaml (name: ringent). Containers are
# ringent-*, data volumes ringent_*. (They used to be ringsaathi_*; those old volumes are
# kept untouched as a backup and can be removed once the new ones are confirmed.)
KEEP_INFRA=false
[[ "${1:-}" == "--keep-infra" ]] && KEEP_INFRA=true

say() { printf '\n==> %s\n' "$*"; }

say "UI"
if [[ -f run/ui.pid ]]; then
  pid="$(cat run/ui.pid)"
  if kill -0 "$pid" 2>/dev/null; then kill "$pid" 2>/dev/null && echo "Stopped UI (pid $pid)."; fi
  rm -f run/ui.pid
fi
leftover="$(lsof -ti "tcp:$UI_PORT" -sTCP:LISTEN 2>/dev/null || true)"
if [[ -n "$leftover" ]]; then kill $leftover 2>/dev/null && echo "Stopped what was listening on port $UI_PORT."; fi

say "Backend"
"$ROOT/scripts/stop_services.sh" || true

if $KEEP_INFRA; then
  say "Infrastructure left running (--keep-infra)"
else
  say "Infrastructure"
  if docker info >/dev/null 2>&1; then
    # stop, not down: containers and volumes (the data) stay.
    docker compose -f "$COMPOSE_FILE" stop
  else
    echo "Docker is not running; nothing to stop."
  fi
fi
echo; echo "Stopped."
