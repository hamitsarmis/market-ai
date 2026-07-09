import { useEffect, useMemo, useRef, useState } from "react";

import type { Signal, StrategyConfig } from "../api/client";
import { useBinancePrices } from "../hooks/useBinancePrices";
import { useSignals } from "../hooks/useSignals";
import { useStrategy } from "../hooks/useStrategy";
import { pct } from "../lib/format";
import { DirectionBadge } from "./Badges";

// TP/SL target PRICES for a trade the strategy covers (its event_type + confidence).
// Direction-adjusted: long → TP above / SL below entry; short → mirrored. null when
// the strategy doesn't apply to this trade.
function tpslLevels(t: Trade, s: StrategyConfig | null): { tp: number; sl: number } | null {
  if (!s || t.eventType !== s.event_type || t.entryPrice == null || t.confidence < s.min_confidence) {
    return null;
  }
  const long = t.direction === "bullish";
  return {
    tp: t.entryPrice * (1 + (long ? s.take_profit : -s.take_profit)),
    sl: t.entryPrice * (1 - (long ? s.stop_loss : -s.stop_loss)),
  };
}

// Live view of an open trade, from the Binance price stream (tab-session only).
type Live = { price: number | null; pnl: number | null; mfe: number | null; mae: number | null };
const NO_LIVE: Live = { price: null, pnl: null, mfe: null, mae: null };

function dirAdjust(direction: Signal["direction"], raw: number): number {
  return direction === "bearish" ? -raw : raw;
}

// Dry-run trading, fixed-horizon model. Each TRADE_SIGNAL is an INDEPENDENT paper
// trade: enter at the confirmation price, exit a fixed EXIT_HORIZON later. P&L is
// the direction-adjusted realized return at that horizon (from the backfilled
// `outcome`), which is EXACT at the checkpoint — not the netting/reversal model we
// had before (that left positions open indefinitely). Nothing is executed.
//
// Focus tool: filter by event_type to see how one category (e.g. exploit) performs
// on its own. The policy still trades every category, so evidence keeps accruing
// across all of them; the filter is display-only.

const EXIT_HORIZON = "5m"; // checkpoint we exit at; `outcome[EXIT_HORIZON]` is the P&L
const HORIZONS = ["5m", "15m", "1h", "4h"] as const;

type Trade = {
  id: string;
  instrument: string;
  eventType: string;
  direction: Signal["direction"];
  confidence: number;
  entryPrice: number | null;
  entryTime: string;
  title?: string;
  outcome: Signal["outcome"];
  exit: StrategyExit | null;   // strategy mode: the realized TP/SL exit
  lag: number | null;          // confirmed mode: direction-adjusted entry slippage
};

function outcomeReturn(o: Signal["outcome"], horizon: string): number | null {
  if (!o || typeof o !== "object") return null;
  const v = (o as Record<string, unknown>)[horizon];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

// The realized strategy exit, written by the backend's StrategyExitFiller: entry at the
// first post-news bar, exit on TP / SL / max-hold, walked over the real 1m price path,
// net of fees. This is a P&L that was actually attainable — unlike outcome[5m], which is
// anchored at the news instant.
type StrategyExit = { ret: number; net: number; reason: string; entry: number };

function strategyExit(o: Signal["outcome"]): StrategyExit | null {
  if (!o || typeof o !== "object") return null;
  const r = (o as Record<string, unknown>)["strategy"];
  if (!r || typeof r !== "object") return null;
  const rec = r as Record<string, unknown>;
  if (typeof rec.net !== "number" || typeof rec.ret !== "number") return null;
  return {
    ret: rec.ret,
    net: rec.net,
    reason: String(rec.reason ?? "?"),
    entry: typeof rec.entry === "number" ? rec.entry : 0,
  };
}

type Anchor = "news" | "confirmation";

function confirmPrice(s: Signal): number | null {
  const p = s.confirmation?.price_at_confirm;
  return typeof p === "number" ? p : null;
}

function signalPrice(s: Signal): number | null {
  // news-anchored entry: the price at the news moment (t0), set by the confirmation sim
  const p = s.confirmation?.price_at_signal;
  return typeof p === "number" ? p : null;
}

// news anchor: enter at the news instant (price_at_signal @ created_at) — matches how
// the strategy + outcome[] are measured. confirmation anchor: enter at the breakout
// price (price_at_confirm @ confirmed_at) — the old confirmed-trade view.
function toTrade(s: Signal, anchor: Anchor): Trade {
  const news = anchor === "news";
  return {
    id: s.id,
    instrument: s.instrument,
    eventType: s.event_type,
    direction: s.direction,
    confidence: s.confidence,
    entryPrice: news ? signalPrice(s) : confirmPrice(s),
    entryTime: news ? s.created_at : (s.confirmation?.confirmed_at ?? s.created_at),
    title: s.title || undefined,
    outcome: s.outcome,
    exit: strategyExit(s.outcome),
    lag: entryLag(s),
  };
}

// How much of the move had ALREADY happened by the time the FSM confirmed and entered.
// outcome[] is anchored at the news; the confirmed path enters at price_at_confirm, so
// this slice of the "profit" was never capturable. Direction-adjusted.
function entryLag(s: Signal): number | null {
  const sig = signalPrice(s);
  const conf = confirmPrice(s);
  if (sig == null || conf == null || sig <= 0) return null;
  const raw = (conf - sig) / sig;
  return s.direction === "bearish" ? -raw : raw;
}

// The HONEST, attainable P&L for a trade, per mode. Both are net of fees.
//
// strategy mode  -> the recorded TP/SL exit (backend walked the real 1m path). Exact.
// confirmed mode -> outcome[5m] is anchored at the NEWS, but the FSM entered at the
//   confirmation price, so the entry lag was never capturable: subtract it, then
//   subtract the round-trip fee. Approximate (assumes the 5m exit price is unchanged),
//   but far closer to reality than the raw news-anchored number, which flattered the
//   confirmed path by ~+12.9% across 73 trades.
function realizedPnl(t: Trade, s: StrategyConfig | null, strategyView: boolean): number | null {
  if (strategyView) return t.exit ? t.exit.net : null;
  const raw = outcomeReturn(t.outcome, EXIT_HORIZON);
  if (raw == null) return null;
  const gross = t.direction === "bearish" ? -raw : raw;
  const fee = s?.fee_roundtrip ?? 0;
  return gross - (t.lag ?? 0) - fee;
}

// Gross, news-anchored — what the dashboard used to display as "P&L".
function newsAnchoredPnl(t: Trade): number | null {
  const raw = outcomeReturn(t.outcome, EXIT_HORIZON);
  if (raw == null) return null;
  return t.direction === "bearish" ? -raw : raw;
}

function isOpen(t: Trade, strategyView: boolean): boolean {
  return strategyView ? t.exit == null : newsAnchoredPnl(t) == null;
}

// Exit price implied by the raw return at EXIT_HORIZON (for display only).
function exitPrice(t: Trade): number | null {
  const raw = outcomeReturn(t.outcome, EXIT_HORIZON);
  if (raw == null || t.entryPrice == null) return null;
  return t.entryPrice * (1 + raw);
}

// Maximum Favorable / Adverse Excursion across the checkpoints, sign-adjusted for
// direction (favorable ≥0, adverse ≤0). APPROXIMATE: only 4 checkpoints, not the
// full price path, so treat as a lower bound on the true excursion.
function excursions(t: Trade): { mfe: number | null; mae: number | null } {
  const sign = t.direction === "bearish" ? -1 : 1;
  const adj: number[] = [];
  for (const h of HORIZONS) {
    const v = outcomeReturn(t.outcome, h);
    if (v != null) adj.push(v * sign);
  }
  if (adj.length === 0) return { mfe: null, mae: null };
  return { mfe: Math.max(0, ...adj), mae: Math.min(0, ...adj) };
}

function heldLabel(t: Trade, strategyView = false): string {
  if (!isOpen(t, strategyView)) return strategyView ? "≤hold" : EXIT_HORIZON;
  const mins = Math.max(0, Math.round((Date.now() - new Date(t.entryTime).getTime()) / 60000));
  if (mins < 60) return `${mins}m`;
  const h = Math.floor(mins / 60);
  if (h < 24) return `${h}h ${mins % 60}m`;
  return `${Math.floor(h / 24)}d ${h % 24}h`;
}

type Stats = { n: number; winRate: number | null; total: number | null; pf: number | null };

function computeStats(closedPnls: number[]): Stats {
  if (closedPnls.length === 0) return { n: 0, winRate: null, total: null, pf: null };
  const wins = closedPnls.filter((r) => r > 0).length;
  const gp = closedPnls.filter((r) => r > 0).reduce((a, b) => a + b, 0);
  const gl = -closedPnls.filter((r) => r < 0).reduce((a, b) => a + b, 0);
  return {
    n: closedPnls.length,
    winRate: Math.round((wins / closedPnls.length) * 100),
    total: closedPnls.reduce((a, b) => a + b, 0),
    pf: gl > 0 ? gp / gl : null, // null = no losers (undefined PF)
  };
}

export function LiveTrading() {
  const strategy = useStrategy();
  const [mode, setMode] = useState<"strategy" | "confirmed">("strategy");
  const [filter, setFilter] = useState<string>("all");

  // Strategy view: news-anchored universe (event_type + confidence, any state — the
  // strategy skips confirmation). Confirmed view: the old TRADE_SIGNAL set.
  const strategyView = mode === "strategy" && strategy != null;
  const { signals, status, error } = useSignals(
    strategyView
      ? { event_type: strategy!.event_type, limit: 1000 }
      : { state: "TRADE_SIGNAL", limit: 500 },
  );

  const allTrades = useMemo(() => {
    if (strategyView && strategy) {
      const min = strategy.min_confidence;
      return signals
        .filter(
          (s) =>
            s.event_type === strategy.event_type &&
            s.confidence >= min &&
            s.direction !== "neutral",
        )
        .map((s) => toTrade(s, "news"))
        .filter((t) => t.entryPrice != null) // need the news-anchored entry price
        .sort((a, b) => (a.entryTime < b.entryTime ? 1 : -1));
    }
    return signals
      .filter((s) => s.state === "TRADE_SIGNAL")
      .map((s) => toTrade(s, "confirmation"))
      .sort((a, b) => (a.entryTime < b.entryTime ? 1 : -1));
  }, [signals, strategyView, strategy]);

  const eventTypes = useMemo(
    () => Array.from(new Set(allTrades.map((t) => t.eventType))).sort(),
    [allTrades],
  );

  // In strategy view every trade is the one event_type — no per-category filter.
  const trades = strategyView || filter === "all" ? allTrades : allTrades.filter((t) => t.eventType === filter);
  const open = trades.filter((t) => isOpen(t, strategyView));
  const closed = trades.filter((t) => !isOpen(t, strategyView));
  const stats = computeStats(
    closed.map((t) => realizedPnl(t, strategy, strategyView)).filter((x): x is number => x != null),
  );

  // Live prices for the open (<5m) trades — direct Binance stream, tab-session only.
  const livePrices = useBinancePrices(open.map((t) => t.instrument));
  // Running (tick-level) MFE/MAE per open trade, seen since this tab opened. More
  // granular than the checkpoint version but not persistent; on close we hand off
  // to the checkpoint-based excursions() from `outcome`.
  const runningRef = useRef<Map<string, { mfe: number; mae: number }>>(new Map());
  useEffect(() => {
    const openIds = new Set(open.map((t) => t.id));
    for (const id of Array.from(runningRef.current.keys())) {
      if (!openIds.has(id)) runningRef.current.delete(id); // prune closed trades
    }
    for (const t of open) {
      const lp = livePrices.get(t.instrument);
      if (lp == null || t.entryPrice == null || t.entryPrice === 0) continue;
      const exc = dirAdjust(t.direction, (lp - t.entryPrice) / t.entryPrice);
      const cur = runningRef.current.get(t.id) ?? { mfe: 0, mae: 0 };
      runningRef.current.set(t.id, { mfe: Math.max(cur.mfe, exc), mae: Math.min(cur.mae, exc) });
    }
  }, [livePrices, open]);

  const liveOf = (t: Trade): Live => {
    const price = livePrices.get(t.instrument) ?? null;
    if (price == null || t.entryPrice == null || t.entryPrice === 0) return NO_LIVE;
    const pnl = dirAdjust(t.direction, (price - t.entryPrice) / t.entryPrice);
    const run = runningRef.current.get(t.id);
    return { price, pnl, mfe: run?.mfe ?? Math.max(0, pnl), mae: run?.mae ?? Math.min(0, pnl) };
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <span className="rounded bg-amber-500/15 px-2 py-0.5 text-xs font-medium text-amber-300">
          DRY RUN
        </span>
        <div className="flex overflow-hidden rounded border border-slate-700 text-xs">
          <button
            onClick={() => setMode("strategy")}
            disabled={strategy == null}
            className={`px-2 py-0.5 ${mode === "strategy" ? "bg-slate-700 text-slate-100" : "text-slate-400 hover:text-slate-200"} disabled:opacity-40`}
          >
            Strategy
          </button>
          <button
            onClick={() => setMode("confirmed")}
            className={`px-2 py-0.5 ${mode === "confirmed" ? "bg-slate-700 text-slate-100" : "text-slate-400 hover:text-slate-200"}`}
          >
            All confirmed
          </button>
        </div>
        <span className="text-slate-400">
          {trades.length}{" "}
          <span className="text-slate-600">
            {strategyView
              ? `${strategy?.event_type} · conf≥${strategy?.min_confidence} · news-anchored`
              : `confirmed · ${EXIT_HORIZON} hold${filter !== "all" ? ` · ${filter}` : ""}`}
          </span>
        </span>
        <span className="text-slate-400">
          {open.length} <span className="text-slate-600">open</span>
        </span>
        {stats.winRate != null && (
          <span className="text-slate-400">
            win rate <span className="text-slate-200">{stats.winRate}%</span>{" "}
            <span className="text-slate-600">· n={stats.n}</span>
          </span>
        )}
        {stats.pf != null && (
          <span className="text-slate-400">
            PF <span className={stats.pf >= 1 ? "text-bull" : "text-bear"}>{stats.pf.toFixed(2)}</span>
          </span>
        )}
        {stats.total != null && (
          <span className="text-slate-400">
            net P&amp;L{" "}
            <span className={stats.total >= 0 ? "text-bull" : "text-bear"}>{pct(stats.total)}</span>
          </span>
        )}
        <span className="ml-auto text-xs text-slate-500">ws {status}</span>
      </div>

      {strategy && <StrategyPanel s={strategy} onFocus={() => setMode("strategy")} />}

      <div className="text-xs text-slate-500">
        {strategyView ? (
          <>
            P&amp;L = the recorded TP/SL exit walked over the real 1m price path, entered at
            the first bar after the news, net of {pct(strategy?.fee_roundtrip ?? 0)} fees. This is
            attainable.
          </>
        ) : (
          <>
            P&amp;L = 5m return <span className="text-slate-400">minus the entry lag</span> (the FSM
            enters at the confirmation price, ~30–150s after the news — that part of the move was
            never capturable) <span className="text-slate-400">minus fees</span>. The gross
            news-anchored number is shown separately and is NOT attainable.
          </>
        )}
      </div>

      {/* event_type filter — only in the confirmed view (strategy view is one type) */}
      {!strategyView && (
        <div className="flex flex-wrap items-center gap-1.5">
          <FilterChip label="all" active={filter === "all"} onClick={() => setFilter("all")} />
          {eventTypes.map((et) => (
            <FilterChip key={et} label={et} active={filter === et} onClick={() => setFilter(et)} />
          ))}
        </div>
      )}

      {error && <div className="text-sm text-bear">Failed to load trades: {error}</div>}

      {open.length > 0 && (
        <div>
          <h3 className="mb-2 text-sm text-slate-300">
            Open ({open.length}) · &lt;{EXIT_HORIZON} since entry
          </h3>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {open.map((t) => (
              <OpenCard key={t.id} t={t} live={liveOf(t)} />
            ))}
          </div>
        </div>
      )}

      <div>
        <h3 className="mb-2 text-sm text-slate-300">Trade history</h3>
        {trades.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-slate-900/40 p-6 text-sm text-slate-400">
            No trades yet{filter !== "all" ? ` for ${filter}` : ""}. Each signal that reaches
            <span className="text-slate-300"> TRADE_SIGNAL</span> becomes one paper trade: enter at
            the confirmation price, exit {EXIT_HORIZON} later. Paper only — nothing is executed.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="text-left text-slate-400">
                  {[
                    "entry time",
                    "pair",
                    "event",
                    "direction",
                    "entry",
                    "TP/SL",
                    "exit",
                    "held",
                    "P&L",
                    ...(strategyView ? [] : ["gross(news)"]),
                    "MFE",
                    "MAE",
                    "status",
                    "id",
                  ].map((h) => (
                    <th
                      key={h}
                      className="py-2 pr-4 font-normal"
                      title={
                        h === "gross(news)"
                          ? "The old, news-anchored number: what you'd have made entering the instant the news printed. Not attainable — the FSM waits for confirmation."
                          : h === "P&L"
                            ? strategyView
                              ? "Realized TP/SL exit over the real 1m path, net of fees."
                              : "5m return minus entry lag minus fees — what the confirmed path could actually have kept."
                            : h === "MFE"
                          ? "Max favorable excursion — best the trade ran in its favor (approx: 5m/15m/1h/4h checkpoints)"
                          : h === "MAE"
                            ? "Max adverse excursion — worst the trade ran against it (approx: 5m/15m/1h/4h checkpoints)"
                            : undefined
                      }
                    >
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {trades.map((t) => (
                  <TradeRow
                    key={t.id}
                    t={t}
                    live={isOpen(t, strategyView) ? liveOf(t) : NO_LIVE}
                    strategy={strategy}
                    strategyView={strategyView}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

function StrategyPanel({ s, onFocus }: { s: StrategyConfig; onFocus: () => void }) {
  return (
    <div className="rounded-lg border border-emerald-500/25 bg-emerald-500/5 p-3 text-sm">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="font-medium text-slate-100">Strategy · {s.name}</span>
        <button onClick={onFocus} className="text-slate-400 underline-offset-2 hover:underline">
          {s.event_type}
        </button>
        <span className="text-slate-500">conf≥{s.min_confidence}</span>
        <span className="text-slate-500">entry={s.entry}</span>
        <span className="font-mono text-bull">TP {pct(s.take_profit)}</span>
        <span className="font-mono text-bear">SL {pct(-s.stop_loss)}</span>
        <span className="text-slate-400">max-hold {s.max_hold_min}m</span>
        <span className="text-slate-500">fee {pct(s.fee_roundtrip)} RT</span>
      </div>
      <div className="mt-1 text-xs text-slate-500">
        validated {s.backtest_date}: net{" "}
        <span className={s.backtest_net >= 0 ? "text-bull" : "text-bear"}>{pct(s.backtest_net)}</span>{" "}
        over n={s.backtest_n} — small unique sample; TP/SL targets shown per {s.event_type} trade
        below.
      </div>
      <div className="mt-1 text-xs text-amber-300/80">
        Not the live path. The bot still trades macro_regime/exploit/depeg/regulation, waits for
        price confirmation, and applies no TP/SL. This is analysis only — no orders.
      </div>
    </div>
  );
}

function FilterChip({
  label,
  active,
  onClick,
}: {
  label: string;
  active: boolean;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className={`rounded px-2 py-0.5 text-xs ${
        active
          ? "bg-slate-700 text-slate-100"
          : "bg-slate-800/50 text-slate-400 hover:text-slate-200"
      }`}
    >
      {label}
    </button>
  );
}

function OpenCard({ t, live }: { t: Trade; live: Live }) {
  return (
    <div className="flex flex-col gap-1 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3">
      <div className="flex items-center justify-between">
        <span className="font-mono text-sm text-slate-100">{t.instrument}</span>
        <DirectionBadge direction={t.direction} />
      </div>
      <div className="text-xs text-slate-400">
        entry <span className="font-mono text-slate-200">{t.entryPrice ?? "—"}</span>
        {live.price != null && (
          <>
            {" · now "}
            <span className="font-mono text-slate-200">{live.price.toFixed(2)}</span>
          </>
        )}
        <span className="text-slate-600"> · {t.eventType}</span>
      </div>
      <div className="flex items-center gap-2 text-xs">
        <span className="text-slate-600">P&amp;L</span>
        {live.pnl == null ? (
          <span className="text-slate-500">
            — <span className="text-[10px]">connecting…</span>
          </span>
        ) : (
          <span className={`font-mono ${live.pnl >= 0 ? "text-bull" : "text-bear"}`}>
            {pct(live.pnl)}
          </span>
        )}
        <span className="inline-flex items-center gap-1 text-[10px] text-emerald-400">
          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" /> live
        </span>
      </div>
      {(live.mfe != null || live.mae != null) && (
        <div className="text-xs" title="Live max favorable / adverse excursion (tick-level, this tab session)">
          <span className="text-slate-600">MFE </span>
          <span className="font-mono text-bull">{live.mfe == null ? "—" : pct(live.mfe)}</span>
          <span className="text-slate-600"> · MAE </span>
          <span className="font-mono text-bear">{live.mae == null ? "—" : pct(live.mae)}</span>
        </div>
      )}
      <div className="text-xs text-slate-500">
        {new Date(t.entryTime).toLocaleString()} · held {heldLabel(t)}
      </div>
      {t.title && (
        <div className="truncate text-xs text-slate-500" title={t.title}>
          {t.title}
        </div>
      )}
    </div>
  );
}

function TradeRow({ t, live, strategy, strategyView }: {
  t: Trade; live: Live; strategy: StrategyConfig | null; strategyView: boolean;
}) {
  const open = isOpen(t, strategyView);
  // Open rows show live (unrealized) values; closed rows show the attainable realized P&L.
  const pl = open ? live.pnl : realizedPnl(t, strategy, strategyView);
  const { mfe, mae } = open ? live : excursions(t);
  const ex = open ? live.price : exitPrice(t); // open: current price; closed: 5m exit
  const lv = tpslLevels(t, strategy);
  const gross = newsAnchoredPnl(t);
  return (
    <tr className="border-t border-slate-800 text-slate-300">
      <td className="whitespace-nowrap py-2 pr-4" title={t.title || undefined}>
        {new Date(t.entryTime).toLocaleString()}
      </td>
      <td className="py-2 pr-4 font-mono text-slate-200">{t.instrument}</td>
      <td className="py-2 pr-4 text-slate-400">{t.eventType}</td>
      <td className="py-2 pr-4">
        <DirectionBadge direction={t.direction} />
      </td>
      <td className="py-2 pr-4 font-mono">{t.entryPrice ?? "—"}</td>
      <td className="whitespace-nowrap py-2 pr-4 font-mono text-[11px]">
        {lv ? (
          <span title={`TP ${strategy?.take_profit != null ? pct(strategy.take_profit) : ""} / SL ${strategy?.stop_loss != null ? pct(-strategy.stop_loss) : ""}`}>
            <span className="text-bull">{lv.tp.toFixed(2)}</span>
            <span className="text-slate-600"> / </span>
            <span className="text-bear">{lv.sl.toFixed(2)}</span>
          </span>
        ) : (
          <span className="text-slate-600">—</span>
        )}
      </td>
      <td className="py-2 pr-4 font-mono">{ex == null ? "—" : ex.toFixed(2)}</td>
      <td className="py-2 pr-4 text-slate-400">
        {open ? heldLabel(t, strategyView) : (t.exit?.reason ?? heldLabel(t, strategyView))}
      </td>
      {pl == null ? (
        <td className="py-2 pr-4 text-slate-600">—</td>
      ) : (
        <td className={`py-2 pr-4 ${pl >= 0 ? "text-bull" : "text-bear"}`}>{pct(pl)}</td>
      )}
      {!strategyView && (
        <td className="py-2 pr-4 font-mono text-[11px] text-slate-600" title="news-anchored, not attainable">
          {gross == null ? "—" : pct(gross)}
        </td>
      )}
      <td className="py-2 pr-4 font-mono text-bull">{mfe == null ? "—" : pct(mfe)}</td>
      <td className="py-2 pr-4 font-mono text-bear">{mae == null ? "—" : pct(mae)}</td>
      <td className="py-2 pr-4">
        {open ? (
          <span className="inline-flex items-center gap-1 text-amber-300">
            open
            {live.price != null && (
              <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" title="live price" />
            )}
          </span>
        ) : (
          <span className="text-slate-500">closed</span>
        )}
      </td>
      <td className="py-2 pr-4 font-mono text-[10px] text-slate-500">{t.id.slice(0, 8)}</td>
    </tr>
  );
}
