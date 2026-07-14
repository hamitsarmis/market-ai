"""Shadow paper-trader: idiosyncratic gap-up fade on Binance tokenized S&P 100 perps.

WHY THIS ONE. Every strategy this project has measured died on the same arithmetic:
the edge was smaller than the fee. This is the first where the arithmetic runs the
other way, and every number below was measured, not assumed:

  edge   +79.5bps/trade gross on the S&P 100, 2024-07 → 2026-07, 162 trades,
         44/64 symbols positive, DAY-CLUSTERED t = +2.69 (the pooled t=+2.84 is
         inflated by same-day positions; the clustered one is the honest number).
         This reproduces the original claim (+73.9bps, t=+2.47) — the port is sound.
  cost   10bps taker RT + slippage measured by WALKING the live book with a $5,000
         order: 0.6bps (NVDA) to 6.4bps (AMD) on the eleven liquid names, median
         15.5bps across all 26 — and that snapshot was taken at 04:15 ET with the
         US market CLOSED, i.e. the worst case.
  so     cost is ~18% of the edge. In the ORB it was ~500%, which is why the ORB is
         dead and this is not.

WHY BINANCE. The perps track: a perp's gap matches the real stock's gap to a median
0.14pp (37/37 events within 1pp) and the identical rule on the real stock returns
-265.8bps where the perp returns -262.0bps on the same events. Free, real-time,
un-delayed data — the exact thing Alpaca's free tier could not give the ORB bot.

THE POPULATION IS THE STRATEGY. On Binance's NATIVE roster (COIN, CRCL, HOOD, MSTR,
NBIS, ARM...) this same rule loses -262bps/trade: those gaps CONTINUE. The edge lives
in the S&P 100, which is where it was measured. So the universe here is exactly
S&P100 ∩ Binance — 26 names — and nothing else is traded, ever.

THE RULE — orb_paper_bot.py, unchanged, nothing tuned:
    a name opens >= +5% above its prior session close, and at most 3 S&P 100 names
    gap that day -> SHORT at the 09:30 ET open, cover at 15:55 ET. No stop, no target.

THE ONE HONEST COMPROMISE. The rule counts gappers across the whole S&P 100, but only
26 of those names are on Binance and the other 74 are invisible in real time (Alpaca's
free SIP is 15 minutes late — the very limitation that killed the ORB bot). So:
  - the bot decides at 09:30 on a PROXY count over the 26 listed names. Measured
    against the true rule on 85 historical event-days, the proxy agrees 81/85 (95%);
    all four misses are the same way — it calls a market-wide day idiosyncratic.
  - at 09:50 ET, when the SIP embargo lifts, it recomputes the TRUE S&P 100 count and
    closes early if the day was actually crowded. The rule would never have opened
    that trade; eating 20 minutes of noise on ~5% of trades is the price of honesty.
  - both P&Ls are logged (ret_proxy = pure-proxy bot, ret_verified = with the abort),
    so the forward sample can be judged under either convention later.

Stateless-by-recompute, like every other bot here: each poll replays the sessions from
klines and appends only events the log has not seen (key = "SYM:date"). Entry and exit
are bar prices, so a restart — or a week offline — just backfills. Slippage is probed
live from the order book at decision time when the bot happens to be up, and logged as
null when it was not; nothing is ever assumed in its place.

NO ORDERS EXIST ANYWHERE. This writes JSONL.

    docker build -f research/Dockerfile.gapfade -t gapfade-shadow research/
    docker run -d --name gapfade-shadow --restart unless-stopped \
        --env-file /home/kali/market-ai/.env \
        -v /home/kali/market-ai/research/data:/app/data gapfade-shadow
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, time as dtime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, os.path.dirname(__file__))
from sp100 import SP100  # noqa: E402  (the roster's single source; downgrade_walkforward
#                          re-exports the same list, so there is no second copy)

ET = ZoneInfo("America/New_York")
FAPI = "https://fapi.binance.com"
ALPACA = "https://data.alpaca.markets"
DATA = os.path.join(os.path.dirname(__file__), "data")
LOG = os.path.join(DATA, "gapfade_log.jsonl")
CACHE = os.path.join(DATA, "gapfade_bot_5m")

GAP_MIN = 0.05                 # orb_paper_bot.GAP_MIN
GAP_IDIO_MAX = 3               # orb_paper_bot.GAP_IDIO_MAX
OPEN_T, VERIFY_T, CLOSE_T, SESS_END = dtime(9, 30), dtime(9, 50), dtime(15, 55), dtime(16, 0)
NOTIONAL = 5_000.0
FEE_BPS = 10.0                 # 5bps taker per side
POLL_SECS = 60
ANCHOR = "2026-07-14"          # forward watch starts today; earlier days are backtest

US_HOLIDAYS = {"2026-09-07", "2026-11-26", "2026-12-25", "2027-01-01"}
US_HALF_DAYS = {"2026-11-27", "2026-12-24"}


def log(event: str, **kw) -> None:
    rec = {"t": datetime.now(timezone.utc).isoformat(), "event": event, **kw}
    os.makedirs(DATA, exist_ok=True)
    with open(LOG, "a") as f:
        f.write(json.dumps(rec) + "\n")
    print(rec, flush=True)


def seen_keys() -> set:
    out = set()
    try:
        with open(LOG) as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue            # a torn tail must not wedge every future cycle
                if "key" in r:
                    out.add((r["event"], r["key"]))
    except FileNotFoundError:
        pass
    return out


def get(c: httpx.Client, path: str, **params):
    for a in range(5):
        try:
            r = c.get(FAPI + path, params=params, timeout=30)
            if r.status_code == 200:
                return r.json(), time.time() * 1000
            time.sleep(20 if r.status_code in (418, 429) else 2 * (a + 1))
        except Exception as exc:
            log("fetch_error", path=path, err=str(exc)[:100])
            time.sleep(2 * (a + 1))
    return None, 0.0


def universe(c: httpx.Client) -> list[str]:
    info, _ = get(c, "/fapi/v1/exchangeInfo")
    if not info:
        return []
    return sorted(s["symbol"] for s in info["symbols"]
                  if s.get("underlyingType") == "EQUITY" and s["status"] == "TRADING"
                  and s["symbol"].replace("USDT", "") in set(SP100))


def fetch_5m(c: httpx.Client, sym: str, days: int = 30) -> list[list]:
    """Rolling 5m window, incremental cache, forming bar dropped."""
    os.makedirs(CACHE, exist_ok=True)
    p = os.path.join(CACHE, f"{sym}.json")
    out = []
    if os.path.exists(p):
        try:
            out = json.load(open(p))
        except ValueError:
            log("cache_corrupt", sym=sym)
    start = int((time.time() - days * 86400) * 1000)
    s = out.pop()[0] if out else start
    while s < time.time() * 1000:
        k, t_req = get(c, "/fapi/v1/klines", symbol=sym, interval="5m",
                       startTime=s, limit=1500)
        if not isinstance(k, list) or not k:
            break
        for b in k:
            if b[0] + 300_000 > t_req:            # not provably closed
                continue
            if not out or b[0] > out[-1][0]:
                out.append([b[0], float(b[1]), float(b[2]), float(b[3]), float(b[4])])
        s = k[-1][0] + 300_000
        time.sleep(0.15)
    out = [b for b in out if b[0] >= start]
    tmp = p + ".tmp"
    with open(tmp, "w") as f:                     # atomic: a kill mid-dump must not
        json.dump(out, f)                         # leave truncated JSON behind
    os.replace(tmp, p)
    return out


def marks(bars: list[list]) -> dict:
    """{date: {open, prev_close, p0950, exit, t_in, t_out, path}} in ET.

    `path` carries every in-session bar's (high, low) so MFE/MAE can be computed at
    log time. The first version logged neither the excursions nor the timestamps, and
    both had to be reconstructed from klines afterwards — a shadow log that cannot
    answer "how far did it go against us" is only doing half its job."""
    day: dict = defaultdict(lambda: {"open": None, "p0950": None, "exit": None,
                                     "last": None, "t_in": None, "t_out": None,
                                     "path": []})
    for b in bars:
        dt = datetime.fromtimestamp(b[0] / 1000, timezone.utc).astimezone(ET)
        if dt.weekday() >= 5:
            continue
        d, t = str(dt.date()), dt.time()
        if d in US_HOLIDAYS or d in US_HALF_DAYS:
            continue
        e = day[d]
        if t == OPEN_T:
            e["open"] = b[1]                      # the 09:30 bar's OPEN
            e["t_in"] = b[0]
        if t == VERIFY_T:
            e["p0950"] = b[1]
        if t == CLOSE_T:
            e["exit"] = b[1]                      # flatten fills at its open
            e["t_out"] = b[0]
        if OPEN_T <= t < SESS_END:
            e["last"] = b[4]
        if OPEN_T <= t < CLOSE_T:                 # the exit bar is EXCLUDED: the
            e["path"].append((b[2], b[3]))        # position is flat from its open
    out, days = {}, sorted(day)
    for i, d in enumerate(days):
        if i == 0:
            continue
        pc = day[days[i - 1]]["last"]
        cur = day[d]
        if pc and cur["open"]:
            out[d] = {**cur, "prev_close": pc, "gap": cur["open"] / pc - 1}
    return out


def slippage_bps(c: httpx.Client, sym: str) -> float | None:
    """Round-trip cost of a $NOTIONAL market order, by walking the live book.
    Probed at decision time; logged as null if the bot was not up. Never assumed."""
    d, _ = get(c, "/fapi/v1/depth", symbol=sym, limit=50)
    if not d or not d.get("bids") or not d.get("asks"):
        return None
    bids = [(float(p), float(q)) for p, q in d["bids"]]
    asks = [(float(p), float(q)) for p, q in d["asks"]]
    mid = (bids[0][0] + asks[0][0]) / 2

    def side(levels, sign):
        got = notion = qty = 0.0
        for px, q in levels:
            take = min(px * q, NOTIONAL - got)
            if take <= 0:
                break
            qty += take / px
            notion += take
            got += take
            if got >= NOTIONAL - 1e-9:
                break
        if got < NOTIONAL * 0.99 or qty <= 0:
            return None
        return 1e4 * sign * (notion / qty - mid) / mid

    s, b = side(bids, -1), side(asks, +1)         # short into bids, cover from asks
    return None if s is None or b is None else round(s + b, 1)


def _paged(ac: httpx.Client, params: dict) -> dict:
    out: dict = defaultdict(list)
    page = None
    while True:
        p = dict(params)
        if page:
            p["page_token"] = page
        r = ac.get(f"{ALPACA}/v2/stocks/bars", timeout=90, params=p)
        if r.status_code != 200:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text[:120]}")
        j = r.json()
        for sym, bars in (j.get("bars") or {}).items():
            out[sym] += bars
        page = j.get("next_page_token")
        if not page:
            return out


def true_count(ac: httpx.Client, day: str) -> int | None:
    """The rule's own gapper count: how many of the FULL S&P 100 gapped >= +5% today.

    The first version asked for DAILY bars including today and got a 403 —
    "subscription does not permit querying recent SIP data". Today's daily bar is
    still forming, so on the free plan it is embargoed outright and the whole
    verification layer silently returned None. (It fail-opened, so the one trade it
    missed was logged unverified rather than wrongly aborted; it happened to be
    valid — but a verification that never runs is not a verification.)

    The fix is to never ask for a bar that is still forming:
      prev close -> DAILY bars ending YESTERDAY (finished; not "recent")
      today open -> the 09:30 ET ONE-MINUTE bar, which closed at 09:31 and is
                    therefore outside the 15-minute embargo from 09:46 onward.
    """
    try:
        d = datetime.fromisoformat(day).date()
        d0 = (d - timedelta(days=8)).isoformat()
        prev = {}
        for sym, bars in _paged(ac, {
                "symbols": ",".join(SP100), "timeframe": "1Day", "feed": "sip",
                "limit": 10_000, "start": f"{d0}T00:00:00Z",
                "end": f"{day}T00:00:00Z", "adjustment": "all"}).items():
            rows = sorted((b["t"][:10], b["c"]) for b in bars)
            if rows:
                prev[sym] = rows[-1][1]

        t0 = datetime.combine(d, OPEN_T, tzinfo=ET).astimezone(timezone.utc)
        t1 = t0 + timedelta(minutes=2)
        opens = {}
        for sym, bars in _paged(ac, {
                "symbols": ",".join(SP100), "timeframe": "1Min", "feed": "sip",
                "limit": 10_000,
                "start": t0.isoformat().replace("+00:00", "Z"),
                "end": t1.isoformat().replace("+00:00", "Z")}).items():
            for b in bars:
                t = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(ET)
                if t.time() == OPEN_T:
                    opens[sym] = b["o"]

        if len(prev) < 80 or len(opens) < 80:      # a partial roster is not a count
            log("true_count_thin", day=day, prev=len(prev), opens=len(opens))
            return None
        return sum(1 for s in set(prev) & set(opens)
                   if prev[s] and opens[s] / prev[s] - 1 >= GAP_MIN)
    except Exception as exc:
        log("true_count_error", day=day, err=str(exc)[:140])
        return None


def cycle(c: httpx.Client, ac: httpx.Client, syms: list[str]) -> None:
    seen = seen_keys()
    M = {s: marks(fetch_5m(c, s)) for s in syms}

    # proxy gapper count, per day, over the listed S&P100 names — what the bot can
    # actually see at 09:30
    proxy: dict = defaultdict(list)
    for s, m in M.items():
        for d, v in m.items():
            if v["gap"] >= GAP_MIN:
                proxy[d].append(s)

    now = datetime.now(timezone.utc).astimezone(ET)
    for d in sorted(proxy):
        if d < ANCHOR:
            continue                              # pre-anchor days belong to the backtest
        n_proxy = len(proxy[d])
        if n_proxy > GAP_IDIO_MAX:
            for s in proxy[d]:
                key = f"{s}:{d}"
                if ("skip", key) not in seen:
                    log("skip", key=key, sym=s, date=d, reason="kalabalik gun (vekil)",
                        n_proxy=n_proxy, gap=round(100 * M[s][d]["gap"], 2))
            continue

        for s in proxy[d]:
            key = f"{s}:{d}"
            v = M[s][d]
            if ("signal", key) not in seen:
                sl = slippage_bps(c, s) if str(now.date()) == d else None
                log("signal", key=key, sym=s, date=d, dir=-1,
                    gap=round(100 * v["gap"], 2), n_proxy=n_proxy,
                    entry=v["open"], prev_close=v["prev_close"],
                    slippage_bps=sl,
                    note="09:30 ET short (fade); 15:55 ET kapat; 09:50'de gercek sayim dogrulanacak")

            if ("trade", key) not in seen and v["exit"]:
                tc = true_count(ac, d)
                if tc is None and (datetime.now(timezone.utc).astimezone(ET).date()
                                   - datetime.fromisoformat(d).date()).days < 2:
                    # verification not in yet — do NOT freeze an unverified trade into
                    # the log (the key would be deduped forever). Retry next cycle; if
                    # it is still failing two days on, log it flagged rather than lose it.
                    if ("verify_pending", key) not in seen:
                        log("verify_pending", key=key, sym=s, date=d)
                        seen.add(("verify_pending", key))   # once, not every 60s
                    continue
                aborted = tc is not None and tc > GAP_IDIO_MAX
                e = v["open"]
                ret_proxy = -(v["exit"] - e) / e
                px_ab = v["p0950"] or v["exit"]
                ret_ver = -(px_ab - e) / e if aborted else ret_proxy
                # MFE/MAE of the SHORT over the bars actually held (exit bar excluded:
                # the flatten fills at its open). Capped at nothing here — this exit is
                # time-based, not a level, so no post-fill excursion can leak in.
                mfe = mae = 0.0
                for hi, lo in v["path"]:
                    mfe = max(mfe, -(lo - e))     # a fall is favourable to a short
                    mae = min(mae, -(hi - e))
                log("trade", key=key, sym=s, date=d, dir=-1,
                    gap=round(100 * v["gap"], 2),
                    n_proxy=n_proxy, n_true=tc, aborted=aborted,
                    entry=e, exit=v["exit"], exit_0950=v["p0950"],
                    t_in=v["t_in"], t_out=v["t_out"],
                    hold_min=(int((v["t_out"] - v["t_in"]) / 60000)
                              if v["t_in"] and v["t_out"] else None),
                    ret_proxy_bps=round(1e4 * ret_proxy, 1),
                    ret_verified_bps=round(1e4 * ret_ver, 1),
                    net_proxy_bps=round(1e4 * ret_proxy - FEE_BPS, 1),
                    net_verified_bps=round(1e4 * ret_ver - FEE_BPS, 1),
                    mfe_bps=round(1e4 * mfe / e, 1), mae_bps=round(1e4 * mae / e, 1),
                    note="net = brut - 10bps fee; slipaj sinyal kaydinda ayri")


def main() -> int:
    c = httpx.Client()
    kid = os.environ.get("ALPACA_API_KEY_ID", "")
    ksec = os.environ.get("ALPACA_API_SECRET_KEY", "")
    ac = httpx.Client(headers={"APCA-API-KEY-ID": kid, "APCA-API-SECRET-KEY": ksec})
    syms = universe(c)
    log("boot", universe=syms, n=len(syms), anchor=ANCHOR, gap_min=GAP_MIN,
        idio_max=GAP_IDIO_MAX, notional=NOTIONAL, fee_bps=FEE_BPS, poll=POLL_SECS,
        alpaca_keys=bool(kid and ksec),
        note="S&P100 ∩ Binance; 09:30 ET short gap>=5%, <=3 gapper (vekil); "
             "09:50 gercek sayim dogrulama; 15:55 flat; SHADOW — hicbir emir yok")
    if not syms:
        log("fatal", err="evren bos")
        return 1
    once = os.environ.get("GAPFADE_ONCE") == "1"
    while True:
        try:
            cycle(c, ac, syms)
        except Exception as exc:
            log("cycle_error", err=str(exc)[:200])
        if once:
            return 0
        time.sleep(POLL_SECS)


if __name__ == "__main__":
    sys.exit(main())
