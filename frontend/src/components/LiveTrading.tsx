import type { Signal } from "../api/client";
import { useSignals } from "../hooks/useSignals";
import { pct } from "../lib/format";
import { DirectionBadge } from "./Badges";

// Dry-run position netting. TRADE_SIGNAL signals are replayed in time order, one
// position per instrument:
//   - no open position        -> open one
//   - same-direction signal    -> ignore (don't stack / re-enter)
//   - opposite-direction signal-> close the open position, open the opposite one
// A closed position's P&L is the direction-adjusted return from its entry price
// to the reversing signal's price (the real held-period return). Nothing is
// executed — this is paper only.

type Position = {
  instrument: string;
  direction: Signal["direction"];
  confidence: number;
  entryPrice: number | null;
  entryTime: string;
  entryId: string;
  title?: string;
  exitPrice: number | null;
  exitTime: string | null;
  open: boolean;
};

function entryPrice(s: Signal): number | null {
  const p = s.confirmation?.price_at_confirm;
  return typeof p === "number" ? p : null;
}

function sigTime(s: Signal): string {
  return s.confirmation?.confirmed_at ?? s.created_at;
}

function openPosition(s: Signal): Position {
  return {
    instrument: s.instrument,
    direction: s.direction,
    confidence: s.confidence,
    entryPrice: entryPrice(s),
    entryTime: sigTime(s),
    entryId: s.id,
    title: s.title || undefined,
    exitPrice: null,
    exitTime: null,
    open: true,
  };
}

function buildPositions(trades: Signal[]): Position[] {
  const byInstrument = new Map<string, Signal[]>();
  for (const t of trades) {
    const arr = byInstrument.get(t.instrument) ?? [];
    arr.push(t);
    byInstrument.set(t.instrument, arr);
  }
  const positions: Position[] = [];
  for (const list of byInstrument.values()) {
    const ascending = [...list].sort((a, b) => (sigTime(a) < sigTime(b) ? -1 : 1));
    let current: Position | null = null;
    for (const s of ascending) {
      if (!current) {
        current = openPosition(s);
      } else if (current.direction === s.direction) {
        continue; // same direction -> do nothing
      } else {
        current.exitPrice = entryPrice(s); // reverse: close then re-open opposite
        current.exitTime = sigTime(s);
        current.open = false;
        positions.push(current);
        current = openPosition(s);
      }
    }
    if (current) positions.push(current);
  }
  return positions.sort((a, b) => (a.entryTime < b.entryTime ? 1 : -1));
}

function realizedPnl(p: Position): number | null {
  if (p.open || p.entryPrice == null || p.exitPrice == null || p.entryPrice === 0) return null;
  const raw = (p.exitPrice - p.entryPrice) / p.entryPrice;
  return p.direction === "bearish" ? -raw : raw;
}

function heldFor(p: Position): string {
  const start = new Date(p.entryTime).getTime();
  const end = p.exitTime ? new Date(p.exitTime).getTime() : Date.now();
  const mins = Math.max(0, Math.round((end - start) / 60000));
  if (mins < 60) return `${mins}m`;
  const h = Math.floor(mins / 60);
  if (h < 24) return `${h}h ${mins % 60}m`;
  return `${Math.floor(h / 24)}d ${h % 24}h`;
}

export function LiveTrading() {
  const { signals, status, error } = useSignals({ state: "TRADE_SIGNAL", limit: 500 });
  const trades = signals.filter((s) => s.state === "TRADE_SIGNAL");
  const positions = buildPositions(trades);

  const open = positions.filter((p) => p.open);
  const closed = positions.filter((p) => !p.open);
  const pnls = closed.map(realizedPnl).filter((x): x is number => x != null);
  const wins = pnls.filter((r) => r > 0).length;
  const winRate = pnls.length ? Math.round((wins / pnls.length) * 100) : null;
  const total = pnls.length ? pnls.reduce((a, b) => a + b, 0) : null;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
        <span className="rounded bg-amber-500/15 px-2 py-0.5 text-xs font-medium text-amber-300">
          DRY RUN
        </span>
        <span className="text-slate-400">
          {positions.length} <span className="text-slate-600">positions · netted from {trades.length} signals</span>
        </span>
        <span className="text-slate-400">
          {open.length} <span className="text-slate-600">open</span>
        </span>
        {winRate != null && (
          <span className="text-slate-400">
            win rate <span className="text-slate-200">{winRate}%</span>{" "}
            <span className="text-slate-600">· n={pnls.length}</span>
          </span>
        )}
        {total != null && (
          <span className="text-slate-400">
            total P&amp;L <span className={total >= 0 ? "text-bull" : "text-bear"}>{pct(total)}</span>
          </span>
        )}
        <span className="ml-auto text-xs text-slate-500">ws {status}</span>
      </div>

      {error && <div className="text-sm text-bear">Failed to load trades: {error}</div>}

      {open.length > 0 && (
        <div>
          <h3 className="mb-2 text-sm text-slate-300">Open positions ({open.length}) · one per pair</h3>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {open.map((p) => (
              <OpenCard key={p.entryId} p={p} />
            ))}
          </div>
        </div>
      )}

      <div>
        <h3 className="mb-2 text-sm text-slate-300">Position history</h3>
        {positions.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-slate-900/40 p-6 text-sm text-slate-400">
            No positions yet. One opens when a signal reaches
            <span className="text-slate-300"> TRADE_SIGNAL</span>; an opposite-direction signal
            reverses it, a same-direction one is ignored. Paper only — nothing is executed.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="text-left text-slate-400">
                  {["entry time", "pair", "direction", "entry", "exit", "held", "P&L", "status", "id"].map(
                    (h) => (
                      <th key={h} className="py-2 pr-4 font-normal">
                        {h}
                      </th>
                    ),
                  )}
                </tr>
              </thead>
              <tbody>
                {positions.map((p) => (
                  <PositionRow key={p.entryId} p={p} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

function OpenCard({ p }: { p: Position }) {
  return (
    <div className="flex flex-col gap-1 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3">
      <div className="flex items-center justify-between">
        <span className="font-mono text-sm text-slate-100">{p.instrument}</span>
        <DirectionBadge direction={p.direction} />
      </div>
      <div className="text-xs text-slate-400">
        entry <span className="font-mono text-slate-200">{p.entryPrice ?? "—"}</span>
        <span className="text-slate-600"> · conf {Math.round(p.confidence * 100)}%</span>
      </div>
      <div className="text-xs text-slate-500">
        {new Date(p.entryTime).toLocaleString()} · held {heldFor(p)}
      </div>
      {p.title && (
        <div className="truncate text-xs text-slate-500" title={p.title}>
          {p.title}
        </div>
      )}
    </div>
  );
}

function PositionRow({ p }: { p: Position }) {
  const pl = realizedPnl(p);
  return (
    <tr className="border-t border-slate-800 text-slate-300">
      <td className="whitespace-nowrap py-2 pr-4" title={p.title || undefined}>
        {new Date(p.entryTime).toLocaleString()}
      </td>
      <td className="py-2 pr-4 font-mono text-slate-200">{p.instrument}</td>
      <td className="py-2 pr-4">
        <DirectionBadge direction={p.direction} />
      </td>
      <td className="py-2 pr-4 font-mono">{p.entryPrice ?? "—"}</td>
      <td className="py-2 pr-4 font-mono">{p.exitPrice ?? "—"}</td>
      <td className="py-2 pr-4 text-slate-400">{heldFor(p)}</td>
      {pl == null ? (
        <td className="py-2 pr-4 text-slate-600">—</td>
      ) : (
        <td className={`py-2 pr-4 ${pl >= 0 ? "text-bull" : "text-bear"}`}>{pct(pl)}</td>
      )}
      <td className="py-2 pr-4">
        {p.open ? (
          <span className="text-amber-300">open</span>
        ) : (
          <span className="text-slate-500">closed</span>
        )}
      </td>
      <td className="py-2 pr-4 font-mono text-[10px] text-slate-500">{p.entryId.slice(0, 8)}</td>
    </tr>
  );
}
