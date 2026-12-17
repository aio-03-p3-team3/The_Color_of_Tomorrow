#!/usr/bin/env bash
# Runs on the EC2 server. Starts the release in $RELEASE_DIR; if it does not come up healthy,
# brings the previous release back (automatic rollback) and exits non-zero.
set -euo pipefail

BASE_DIR="${BASE_DIR:-$HOME/color-of-tomorrow}"
RELEASE_DIR="$1"
PROJECT="${COMPOSE_PROJECT:-color-prod}"
ENV_FILE="$BASE_DIR/.env"
WAIT_SECONDS="${WAIT_SECONDS:-300}"

compose() {
  docker compose -p "$PROJECT" --env-file "$ENV_FILE" -f compose.yaml -f compose.prod.yaml "$@"
}

healthy() {
  for _ in $(seq 1 30); do
    if curl -fsS http://127.0.0.1/api/health >/dev/null; then return 0; fi
    sleep 3
  done
  return 1
}

previous="$(readlink -f "$BASE_DIR/current" 2>/dev/null || true)"

echo "==> Deploying $(basename "$RELEASE_DIR")"
cd "$RELEASE_DIR"
if compose up -d --build --remove-orphans --wait --wait-timeout "$WAIT_SECONDS" && healthy; then
  ln -sfn "$RELEASE_DIR" "$BASE_DIR/current"
  echo "==> Healthy. Release is live."
  compose ps
  # Keep the three newest releases, and drop dangling images.
  ls -1dt "$BASE_DIR"/releases/*/ | tail -n +4 | xargs -r rm -rf
  docker image prune -f >/dev/null
  exit 0
fi

echo "!!> New release failed its health check." >&2
compose ps >&2 || true
compose logs --tail 80 >&2 || true
if [ -n "$previous" ] && [ -d "$previous" ] && [ "$previous" != "$RELEASE_DIR" ]; then
  echo "==> Rolling back to $(basename "$previous")" >&2
  cd "$previous"
  compose up -d --build --remove-orphans --wait --wait-timeout "$WAIT_SECONDS" && healthy \
    && echo "==> Rollback healthy." >&2
fi
exit 1
