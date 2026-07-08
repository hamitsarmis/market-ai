import { useMemo, useState } from "react";

import type { Signal } from "../api/client";
import { useSignals } from "../hooks/useSignals";
import { pct } from "../lib/format";
import { DirectionBadge } from "./Badges";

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
};

function outcomeReturn(o: Signal["outcome"], horizon: string): number | null {
  if (!o || typeof o !== "object") return null;
  const v = (o as Record<string, unknown>)[horizon];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function entryPrice(s: Signal): number | null {
  const p = s.confirmation?.price_at_confirm;
  return typeof p === "number" ? p : null;
}

function sigTime(s: Signal): string {
  return s.confirmation?.confirmed_at ?? s.created_at;
}

function toTrade(s: Signal): Trade {
  return {
    id: s.id,
    instrument: s.instrument,
    eventType: s.event_type,
    direction: s.direction,
    confidence: s.confidence,
    entryPrice: entryPrice(s),
    entryTime: sigTime(s),
    title: s.title || undefined,
    outcome: s.outcome,
  };
}

// Direction-adjusted realized P&L at EXIT_HORIZON. null while the trade is still
// "open" — the horizon hasn't elapsed / backfill hasn't written the checkpoint yet.
function realizedPnl(t: Trade): number | null {
  const raw = outcomeReturn(t.outcome, EXIT_HORIZON);
  if (raw == null) return null;
  return t.direction === "bearish" ? -raw : raw;
}

function isOpen(t: Trade): boolean {
  return realizedPnl(t) == null;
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

function heldLabel(t: Trade): string {
  if (!isOpen(t)) return EXIT_HORIZON; // closed trades held exactly the horizon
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
  const { signals, status, error } = useSignals({ state: "TRADE_SIGNAL", limit: 500 });
  const [filter, setFilter] = useState<string>("all");

  const allTrades = useMemo(
    () =>
      signals
        .filter((s) => s.state === "TRADE_SIGNAL")
        .map(toTrade)
        .sort((a, b) => (a.entryTime < b.entryTime ? 1 : -1)),
    [signals],
  );

  const eventTypes = useMemo(
    () => Array.from(new Set(allTrades.map((t) => t.eventType))).sort(),
    [allTrades],
  );

  const trades = filter === "all" ? allTrades : allTrades.filter((t) => t.eventType === filter);
  const open = trades.filter(isOpen);
  const closed = trades.filter((t) => !isOpen(t));
  const stats = computeStats(closed.map(realizedPnl).filter((x): x is number => x != null));

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <span className="rounded bg-amber-500/15 px-2 py-0.5 text-xs font-medium text-amber-300">
          DRY RUN
        </span>
        <span className="text-slate-400">
          {trades.length}{" "}
          <span className="text-slate-600">
            trades · {EXIT_HORIZON} hold{filter !== "all" ? ` · ${filter}` : ""}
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
            total P&amp;L{" "}
            <span className={stats.total >= 0 ? "text-bull" : "text-bear"}>{pct(stats.total)}</span>
          </span>
        )}
        <span className="ml-auto text-xs text-slate-500">ws {status}</span>
      </div>

      {/* event_type focus filter — display only; the policy still trades everything */}
      <div className="flex flex-wrap items-center gap-1.5">
        <FilterChip label="all" active={filter === "all"} onClick={() => setFilter("all")} />
        {eventTypes.map((et) => (
          <FilterChip key={et} label={et} active={filter === et} onClick={() => setFilter(et)} />
        ))}
      </div>

      {error && <div className="text-sm text-bear">Failed to load trades: {error}</div>}

      {open.length > 0 && (
        <div>
          <h3 className="mb-2 text-sm text-slate-300">
            Open ({open.length}) · &lt;{EXIT_HORIZON} since entry
          </h3>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {open.map((t) => (
              <OpenCard key={t.id} t={t} />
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
                    "exit",
                    "held",
                    "P&L",
                    "MFE",
                    "MAE",
                    "status",
                    "id",
                  ].map((h) => (
                    <th
                      key={h}
                      className="py-2 pr-4 font-normal"
                      title={
                        h === "MFE"
                          ? "Max favorable excursion — best the trade ran in its favor (approx: 5m/15m/1h/4h checkpoints)"
                          : h === "MAE"
                            ? "Max adverse excursion — worst the trade ran against it (approx: 5m/15m/1h/4h checkpoints)"
                            : h === "P&L"
                              ? `Direction-adjusted return at the ${EXIT_HORIZON} exit (exact at the checkpoint)`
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
                  <TradeRow key={t.id} t={t} />
                ))}
              </tbody>
            </table>
          </div>
        )}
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

function OpenCard({ t }: { t: Trade }) {
  const { mfe, mae } = excursions(t);
  return (
    <div className="flex flex-col gap-1 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3">
      <div className="flex items-center justify-between">
        <span className="font-mono text-sm text-slate-100">{t.instrument}</span>
        <DirectionBadge direction={t.direction} />
      </div>
      <div className="text-xs text-slate-400">
        entry <span className="font-mono text-slate-200">{t.entryPrice ?? "—"}</span>
        <span className="text-slate-600"> · {t.eventType} · conf {Math.round(t.confidence * 100)}%</span>
      </div>
      <div className="text-xs text-slate-500">
        {new Date(t.entryTime).toLocaleString()} · held {heldLabel(t)}
      </div>
      {(mfe != null || mae != null) && (
        <div
          className="text-xs"
          title="Max favorable / adverse excursion (approx: 5m/15m/1h/4h checkpoints)"
        >
          <span className="text-slate-600">MFE </span>
          <span className="font-mono text-bull">{mfe == null ? "—" : pct(mfe)}</span>
          <span className="text-slate-600"> · MAE </span>
          <span className="font-mono text-bear">{mae == null ? "—" : pct(mae)}</span>
        </div>
      )}
      {t.title && (
        <div className="truncate text-xs text-slate-500" title={t.title}>
          {t.title}
        </div>
      )}
    </div>
  );
}

function TradeRow({ t }: { t: Trade }) {
  const pl = realizedPnl(t);
  const { mfe, mae } = excursions(t);
  const ex = exitPrice(t);
  const open = isOpen(t);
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
      <td className="py-2 pr-4 font-mono">{ex == null ? "—" : ex.toFixed(2)}</td>
      <td className="py-2 pr-4 text-slate-400">{heldLabel(t)}</td>
      {pl == null ? (
        <td className="py-2 pr-4 text-slate-600">—</td>
      ) : (
        <td className={`py-2 pr-4 ${pl >= 0 ? "text-bull" : "text-bear"}`}>{pct(pl)}</td>
      )}
      <td className="py-2 pr-4 font-mono text-bull">{mfe == null ? "—" : pct(mfe)}</td>
      <td className="py-2 pr-4 font-mono text-bear">{mae == null ? "—" : pct(mae)}</td>
      <td className="py-2 pr-4">
        {open ? (
          <span className="text-amber-300">open</span>
        ) : (
          <span className="text-slate-500">closed</span>
        )}
      </td>
      <td className="py-2 pr-4 font-mono text-[10px] text-slate-500">{t.id.slice(0, 8)}</td>
    </tr>
  );
}
