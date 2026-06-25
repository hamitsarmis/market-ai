import type { Direction, EventType, SignalState } from "../api/client";

const pill = "inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium border";

const directionStyle: Record<Direction, string> = {
  bullish: "text-bull border-bull/40 bg-bull/10",
  bearish: "text-bear border-bear/40 bg-bear/10",
  neutral: "text-slate-400 border-slate-600 bg-slate-700/30",
};

export function DirectionBadge({ direction }: { direction: Direction }) {
  const arrow = direction === "bullish" ? "▲" : direction === "bearish" ? "▼" : "■";
  return <span className={`${pill} ${directionStyle[direction]}`}>{arrow} {direction}</span>;
}

const stateStyle: Record<SignalState, string> = {
  NEW: "text-slate-300 border-slate-600 bg-slate-700/40",
  ANALYZED: "text-sky-300 border-sky-700 bg-sky-900/30",
  PENDING_CONFIRMATION: "text-amber-300 border-amber-700 bg-amber-900/30",
  TRADE_SIGNAL: "text-emerald-300 border-emerald-600 bg-emerald-900/30",
  EXPIRED: "text-slate-500 border-slate-700 bg-slate-800/40",
};

export function StateBadge({ state }: { state: SignalState }) {
  return <span className={`${pill} ${stateStyle[state]}`}>{state.replace(/_/g, " ")}</span>;
}

export function EventTypeBadge({ eventType }: { eventType: EventType }) {
  return (
    <span className={`${pill} text-violet-300 border-violet-800 bg-violet-900/30`}>{eventType}</span>
  );
}
