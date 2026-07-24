#!/bin/sh
# Drain signals stranded in NEW by an interpreter-auth outage.
#
# Why this exists: an interpreter outage (stale credential mount — see
# heal-interpreter-auth.sh) leaves every headline that arrived during the window
# stuck in NEW. heal-interpreter-auth.sh restores AUTH but does not settle the
# backlog; the live loop never revisits old signals. This drains that backlog
# on a schedule so nobody has to reprocess by hand.
#
# Safe to run every N minutes:
#   - does nothing unless NEW exceeds a threshold (normal operation keeps NEW ~0,
#     so any real backlog means an outage happened)
#   - never double-runs: skips if a reprocess is already in flight in the container
#   - never hammers a dead interpreter: one 401/Not-logged-in probe up front, and
#     the python script itself bails after 3 consecutive interpret failures
#   - bounded per run (REPROCESS_LIMIT); the remainder drains on the next tick,
#     and a mid-run backend recreate (by the heal cron) loses no progress because
#     each signal is committed the moment it is settled
set -eu

COMPOSE_DIR="${MARKET_AI_DIR:-/home/kali/market-ai}"
DOCKER="${DOCKER_BIN:-/usr/bin/docker}"
SCRIPT="$COMPOSE_DIR/scripts/reprocess-stranded.py"
THRESHOLD="${REPROCESS_THRESHOLD:-20}"      # only act on a real backlog
export REPROCESS_LIMIT="${REPROCESS_LIMIT:-120}"   # per-run cap (passed into the container)

log() { echo "$(date -u '+%Y-%m-%dT%H:%M:%SZ') reprocess-stranded: $*"; }

cd "$COMPOSE_DIR"

# Backend must be up. If it is not, the restart policy owns that; do nothing.
"$DOCKER" compose ps --status running backend 2>/dev/null | grep -q backend || {
    log "backend not running; nothing to do"
    exit 0
}

# postgres must be up to even count the backlog.
PGU=$("$DOCKER" compose exec -T postgres printenv POSTGRES_USER 2>/dev/null || echo "")
PGD=$("$DOCKER" compose exec -T postgres printenv POSTGRES_DB 2>/dev/null || echo "")
[ -n "$PGU" ] && [ -n "$PGD" ] || { log "postgres not reachable; skipping"; exit 0; }

new_count=$("$DOCKER" compose exec -T postgres \
    psql -U "$PGU" -d "$PGD" -tAc "SELECT count(*) FROM signals WHERE state='NEW';" \
    2>/dev/null | tr -d '[:space:]')
case "$new_count" in
    ''|*[!0-9]*) log "could not read NEW count ('$new_count'); skipping"; exit 0 ;;
esac
[ "$new_count" -lt "$THRESHOLD" ] && exit 0   # no meaningful backlog

# Already running? (a manual run, or a previous tick still going). Match any
# python process whose cmdline mentions reprocess — covers this script and any
# ad-hoc /tmp/reprocess.py.
if "$DOCKER" compose exec -T backend sh -lc \
        'for p in /proc/[0-9]*/cmdline; do tr "\0" " " < "$p" 2>/dev/null; echo; done' \
        2>/dev/null | grep -q "reprocess"; then
    log "a reprocess is already running; skipping this tick (NEW=$new_count)"
    exit 0
fi

# Interpreter alive? One cheap probe (same shapes heal-interpreter-auth.sh checks).
# If it is broken, the heal cron will recreate the backend within its 10-min cycle;
# reprocessing now would just burn ~90s timeouts per item against a dead endpoint.
if "$DOCKER" compose exec -T backend sh -lc \
        'unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN; echo "" | claude -p ping --model haiku --output-format json 2>&1' \
        | grep -qE '"api_error_status":401|Not logged in'; then
    log "interpreter auth broken; deferring to the heal cron (NEW=$new_count)"
    exit 0
fi

log "backlog NEW=$new_count >= $THRESHOLD — reprocessing up to $REPROCESS_LIMIT"
"$DOCKER" compose cp "$SCRIPT" backend:/tmp/reprocess-stranded.py
"$DOCKER" compose exec -T -e REPROCESS_LIMIT="$REPROCESS_LIMIT" backend \
    python /tmp/reprocess-stranded.py
log "run complete (started at NEW=$new_count)"
