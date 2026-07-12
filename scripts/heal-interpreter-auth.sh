#!/bin/sh
# Heal a stale Claude Code credential mount in the backend container.
#
# Why this exists: docker-compose bind-mounts a single FILE
# (~/.claude/.credentials.json). A file bind-mount pins the host INODE. When the
# host rotates the token (claude /login, or the CLI's own refresh writes a new file
# via rename), the container keeps reading the OLD inode, `claude -p` starts
# returning 401, and every headline fails to interpret.
#
# `docker compose restart` does NOT fix this — it reuses the same mount. Only a
# `up -d --force-recreate` re-resolves the bind-mount to the host's current inode.
# The orchestrator's self-exit + `restart: unless-stopped` therefore loops forever;
# this watcher breaks that loop.
#
# Runs from cron. Cheap: the 401 probe is a single `claude -p` only when the inodes
# already differ, so a healthy system does one stat(1) and exits.
set -eu

COMPOSE_DIR="${MARKET_AI_DIR:-/home/kali/market-ai}"
HOST_CRED="${HOME:-/home/kali}/.claude/.credentials.json"
CONT_CRED="/root/.claude/.credentials.json"
DOCKER="${DOCKER_BIN:-/usr/bin/docker}"

log() { echo "$(date -u '+%Y-%m-%dT%H:%M:%SZ') heal-interpreter-auth: $*"; }

cd "$COMPOSE_DIR"

[ -f "$HOST_CRED" ] || { log "host credentials missing at $HOST_CRED; nothing to do"; exit 0; }

# Container not running at all? The restart policy owns that case; don't interfere.
"$DOCKER" compose ps --status running backend 2>/dev/null | grep -q backend || {
    log "backend not running; leaving it to the restart policy"
    exit 0
}

host_inode=$(stat -c '%i' "$HOST_CRED")
cont_inode=$("$DOCKER" compose exec -T backend stat -c '%i' "$CONT_CRED" 2>/dev/null || echo "")

[ -n "$cont_inode" ] || { log "could not stat container credentials; skipping"; exit 0; }
[ "$host_inode" = "$cont_inode" ] && exit 0   # healthy: same file, nothing to do

log "credential inode drift (host=$host_inode container=$cont_inode) — verifying auth"

# Confirm it's actually broken before recreating (the inode can differ harmlessly
# if the token was rotated to an identical-content file). Two known broken shapes:
#   - '"api_error_status":401'   (expired token rejected by the API)
#   - 'Not logged in'            (CLI refuses before even calling the API;
#                                 api_error_status stays null — this one blinded
#                                 the probe for 34h on 2026-07-10..12)
if "$DOCKER" compose exec -T backend sh -lc \
        'unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN; echo "" | claude -p ping --model haiku --output-format json 2>&1' \
        | grep -qE '"api_error_status":401|Not logged in'; then
    log "interpreter auth broken on the stale mount — force-recreating backend"
    "$DOCKER" compose up -d --force-recreate --no-deps backend
    log "backend recreated; mount now resolves to host inode $host_inode"
else
    log "auth still works despite inode drift; no action"
fi
