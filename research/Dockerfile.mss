# Shadow paper-traders for Session Sweep & MSS. One image, two bots:
#   default CMD               -> mss_paper_bot.py    (US100/US500, Yahoo NQ=F / ES=F)
#   python metals_flip_bot.py -> flip-close 15m XAU/XAG/XPT (Binance perps)
# Stateless-by-recompute: safe to kill/restart at any moment; the JSONL on the
# mounted volume is the only state.
FROM python:3.12-slim
RUN pip install --no-cache-dir httpx && apt-get update -qq && \
    apt-get install -y -qq tzdata >/dev/null && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY session_sweep_mss.py mss_paper_bot.py \
     mss_full_backtest.py mss_flip_exit.py metals_flip_bot.py ./
# the bots write to /app/data (mount it)
CMD ["python", "mss_paper_bot.py"]
