#!/bin/sh
# Write runtime config consumed by index.html's <script src="/env.js">.
set -e
: "${API_BASE_URL:=http://127.0.0.1:8000}"
: "${WS_URL:=}"
cat > /usr/share/nginx/html/env.js <<EOF
window.__ENV__ = { API_BASE: "${API_BASE_URL}", WS_URL: "${WS_URL}" };
EOF
echo "[render-env] API_BASE=${API_BASE_URL} WS_URL=${WS_URL:-<derived from API_BASE>}"
