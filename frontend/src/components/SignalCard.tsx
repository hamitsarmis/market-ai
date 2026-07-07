import type { Signal } from "../api/client";
import { pct, shortTime } from "../lib/format";
import { AnalogSummary } from "./AnalogSummary";
import { DirectionBadge, EventTypeBadge, StateBadge } from "./Badges";
import { Countdown } from "./Countdown";

export function SignalCard({ signal }: { signal: Signal }) {
  const conf = Math.round(signal.confidence * 100);
  const outcome = signal.outcome as unknown as Record<string, number> | null;
  const outcome1h = outcome?.["1h"];

  return (
    <div className="flex flex-col gap-2 rounded-lg border border-slate-800 bg-slate-900/60 p-3">
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-sm text-slate-200">{signal.instrument}</span>
        <StateBadge state={signal.state} />
      </div>

      {signal.title &&
        (signal.url ? (
          <a
            href={signal.url}
            target="_blank"
            rel="noopener noreferrer"
            title={signal.title}
            className="block truncate text-sm text-sky-300 hover:text-sky-200 hover:underline"
          >
            {signal.title}
          </a>
        ) : (
          <span title={signal.title} className="block truncate text-sm text-slate-300">
            {signal.title}
          </span>
        ))}

      <div className="flex flex-wrap items-center gap-2">
        <DirectionBadge direction={signal.direction} />
        <EventTypeBadge eventType={signal.event_type} />
        <span className="text-xs text-slate-400">
          conf <span className="text-slate-200">{conf}%</span>
        </span>
      </div>

      <div className="h-1 w-full overflow-hidden rounded bg-slate-800">
        <div className="h-full bg-sky-500/70" style={{ width: `${conf}%` }} />
      </div>

      <AnalogSummary analog={signal.analog ?? null} />

      <div className="flex items-center justify-between gap-2 text-xs text-slate-500">
        <span>{shortTime(signal.created_at)}</span>
        <div className="flex items-center gap-3">
          {signal.state === "PENDING_CONFIRMATION" && signal.confirm_deadline && (
            <Countdown deadline={signal.confirm_deadline} />
          )}
          {signal.state === "TRADE_SIGNAL" && signal.confirmation?.price_at_confirm != null && (
            <span className="text-emerald-400">@ {signal.confirmation.price_at_confirm}</span>
          )}
          {outcome1h != null && (
            <span className={outcome1h >= 0 ? "text-bull" : "text-bear"}>1h {pct(outcome1h)}</span>
          )}
        </div>
      </div>
    </div>
  );
}
