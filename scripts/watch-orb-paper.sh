#!/usr/bin/env bash
# Watchdog for the ORB/gap paper bot. The bot died silently once (a botched restart,
# discovered a day later); this makes that class of failure self-healing.
# Verifies via /proc cmdline — NOT pgrep -f, which matches its own wrapper (bitten 4x).
PIDFILE=/home/kali/market-ai/research/data/orb_paper_bot.pid
LOG=/home/kali/market-ai-orb-watch.log
PID=$(cat "$PIDFILE" 2>/dev/null)
if [ -n "$PID" ] && grep -q "orb_paper_bot.py" /proc/$PID/cmdline 2>/dev/null; then
  exit 0
fi
echo "$(date -u +%FT%TZ) bot down (pid=${PID:-none}); restarting" >> "$LOG"
cd /home/kali/market-ai
source backend-core/.venv/bin/activate
nohup python3 research/orb_paper_bot.py >> research/data/orb_paper_console.log 2>&1 &
echo $! > "$PIDFILE"
echo "$(date -u +%FT%TZ) restarted pid $!" >> "$LOG"
