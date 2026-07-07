import type { Signal } from "../api/client";
import { useSignals } from "../hooks/useSignals";
import { pct } from "../lib/format";
import { DirectionBadge, EventTypeBadge } from "./Badges";

// A dry-run "trade" is a signal the FSM confirmed (state TRADE_SIGNAL): price
// confirmation fired, so the policy says enter. Nothing is actually executed.
// Entry price + time come from the confirmation; the realized return (once the
// 4h horizon settles) is the outcome — direction-adjusted into a P&L.

function entryPrice(s: Signal): number | null {
  const p = s.confirmation?.price_at_confirm;
  return typeof p === "number" ? p : null;
}

function tradeTime(s: Signal): string {
  return s.confirmation?.confirmed_at ?? s.created_at;
}

function outcomeAt(s: Signal, h: string): number | null {
  const o = s.outcome as Record<string, number> | null | undefined;
  const v = o?.[h];
  return typeof v === "number" ? v : null;
}

// Direction-adjusted realized return: a bearish position profits when price falls.
function pnl(s: Signal, h: string): number | null {
  const r = outcomeAt(s, h);
  if (r == null) return null;
  return s.direction === "bearish" ? -r : r;
}

// Open (still running) until the 4h horizon has settled into an outcome.
function isOpen(s: Signal): boolean {
  return pnl(s, "4h") == null;
}

export function LiveTrading() {
  // Trades are rare vs the full feed, so seed specifically from state=TRADE_SIGNAL.
  const { signals, status, error } = useSignals({ state: "TRADE_SIGNAL", limit: 500 });
  const trades = [...signals]
    .filter((s) => s.state === "TRADE_SIGNAL")
    .sort((a, b) => (tradeTime(a) < tradeTime(b) ? 1 : -1));

  const open = trades.filter(isOpen);
  const results = trades
    .map((t) => pnl(t, "4h"))
    .filter((x): x is number => x != null);
  const wins = results.filter((r) => r > 0).length;
  const winRate = results.length ? Math.round((wins / results.length) * 100) : null;
  const avg = results.length ? results.reduce((a, b) => a + b, 0) / results.length : null;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <span className="rounded bg-amber-500/15 px-2 py-0.5 text-xs font-medium text-amber-300">
          DRY RUN
        </span>
        <span className="text-slate-400">
          {trades.length} <span className="text-slate-600">trades</span>
        </span>
        <span className="text-slate-400">
          {open.length} <span className="text-slate-600">open</span>
        </span>
        {winRate != null && (
          <span className="text-slate-400">
            win rate <span className="text-slate-200">{winRate}%</span>{" "}
            <span className="text-slate-600">· 4h · n={results.length}</span>
          </span>
        )}
        {avg != null && (
          <span className="text-slate-400">
            avg <span className={avg >= 0 ? "text-bull" : "text-bear"}>{pct(avg)}</span>
          </span>
        )}
        <span className="ml-auto text-xs text-slate-500">ws {status}</span>
      </div>

      {error && <div className="text-sm text-bear">Failed to load trades: {error}</div>}

      {open.length > 0 && (
        <div>
          <h3 className="mb-2 text-sm text-slate-300">Open positions ({open.length})</h3>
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
            No trades yet. A dry-run trade appears here when a signal reaches
            <span className="text-slate-300"> TRADE_SIGNAL</span> (passes price confirmation).
            Nothing is actually executed — entries are paper only.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="text-left text-slate-400">
                  {["time", "pair", "direction", "entry", "conf", "event", "1h", "4h", "status", "id"].map(
                    (h) => (
                      <th key={h} className="py-2 pr-4 font-normal">
                        {h}
                      </th>
                    ),
                  )}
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

function OpenCard({ t }: { t: Signal }) {
  const entry = entryPrice(t);
  return (
    <div className="flex flex-col gap-1 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3">
      <div className="flex items-center justify-between">
        <span className="font-mono text-sm text-slate-100">{t.instrument}</span>
        <DirectionBadge direction={t.direction} />
      </div>
      <div className="text-xs text-slate-400">
        entry <span className="font-mono text-slate-200">{entry ?? "—"}</span>
        <span className="text-slate-600"> · conf {Math.round(t.confidence * 100)}%</span>
      </div>
      <div className="text-xs text-slate-500">
        {new Date(tradeTime(t)).toLocaleString()} · running
      </div>
      {t.title && (
        <div className="truncate text-xs text-slate-500" title={t.title}>
          {t.title}
        </div>
      )}
    </div>
  );
}

function TradeRow({ t }: { t: Signal }) {
  const entry = entryPrice(t);
  const open = isOpen(t);
  return (
    <tr className="border-t border-slate-800 text-slate-300">
      <td className="whitespace-nowrap py-2 pr-4" title={t.title || undefined}>
        {new Date(tradeTime(t)).toLocaleString()}
      </td>
      <td className="py-2 pr-4 font-mono text-slate-200">{t.instrument}</td>
      <td className="py-2 pr-4">
        <DirectionBadge direction={t.direction} />
      </td>
      <td className="py-2 pr-4 font-mono">{entry ?? "—"}</td>
      <td className="py-2 pr-4">{Math.round(t.confidence * 100)}%</td>
      <td className="py-2 pr-4">
        <EventTypeBadge eventType={t.event_type} />
      </td>
      <PnlCell v={pnl(t, "1h")} />
      <PnlCell v={pnl(t, "4h")} />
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

function PnlCell({ v }: { v: number | null }) {
  if (v == null) return <td className="py-2 pr-4 text-slate-600">—</td>;
  return <td className={`py-2 pr-4 ${v >= 0 ? "text-bull" : "text-bear"}`}>{pct(v)}</td>;
}
