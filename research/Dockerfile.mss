# Shadow paper-trader for Session Sweep & MSS on US100/US500 (Yahoo NQ=F / ES=F).
# Stateless-by-recompute: safe to kill/restart at any moment; the JSONL on the
# mounted volume is the only state.
FROM python:3.12-slim
RUN pip install --no-cache-dir httpx && apt-get update -qq && \
    apt-get install -y -qq tzdata >/dev/null && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY session_sweep_mss.py mss_paper_bot.py ./
# the bot writes to /app/data (mount it)
CMD ["python", "mss_paper_bot.py"]
