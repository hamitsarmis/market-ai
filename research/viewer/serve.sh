#!/usr/bin/env bash
# MSS Trade Viewer — localhost-only static server (research/ kökünden servis eder;
# viewer sayfası ../data/ altındaki trade + kline dosyalarını fetch eder).
# Kullanım: research/viewer/serve.sh [port]   (varsayılan 8123)
set -euo pipefail
PORT="${1:-8123}"
DIR="$(cd "$(dirname "$0")/.." && pwd)"
PIDFILE="/tmp/mss-viewer-$PORT.pid"
if [[ -f "$PIDFILE" ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    echo "zaten çalışıyor (pid $(cat "$PIDFILE")) → http://127.0.0.1:$PORT/viewer/"
    exit 0
fi
nohup python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$DIR" \
    >/tmp/mss-viewer-$PORT.log 2>&1 &
echo $! > "$PIDFILE"
echo "başladı (pid $!) → http://127.0.0.1:$PORT/viewer/"
