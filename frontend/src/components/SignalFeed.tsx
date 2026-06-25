import { useMemo, useState } from "react";

import { useSignals, type WsStatus } from "../hooks/useSignals";
import { Filters, type FilterState } from "./Filters";
import { SignalCard } from "./SignalCard";

export function SignalFeed() {
  const { signals, status, error } = useSignals();
  const [filters, setFilters] = useState<FilterState>({});

  const instruments = useMemo(
    () => [...new Set(signals.map((s) => s.instrument))].sort(),
    [signals],
  );
  const filtered = useMemo(
    () =>
      signals.filter(
        (s) =>
          (!filters.state || s.state === filters.state) &&
          (!filters.event_type || s.event_type === filters.event_type) &&
          (!filters.instrument || s.instrument === filters.instrument),
      ),
    [signals, filters],
  );

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Filters value={filters} onChange={setFilters} instruments={instruments} />
        <div className="flex items-center gap-3 text-xs text-slate-500">
          <span>{filtered.length} signals</span>
          <WsDot status={status} />
        </div>
      </div>

      {error && <div className="text-sm text-bear">Failed to load signals: {error}</div>}

      {filtered.length === 0 ? (
        <div className="rounded-lg border border-slate-800 bg-slate-900/40 p-6 text-sm text-slate-400">
          No signals yet. They appear here live as news is interpreted (enable ingestion on the
          backend), or seed some via the API.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
          {filtered.map((s) => (
            <SignalCard key={s.id} signal={s} />
          ))}
        </div>
      )}
    </div>
  );
}

function WsDot({ status }: { status: WsStatus }) {
  const color =
    status === "open" ? "bg-emerald-500" : status === "connecting" ? "bg-amber-500" : "bg-slate-500";
  return (
    <span className="flex items-center gap-1.5">
      <span className={`h-2 w-2 rounded-full ${color}`} />
      ws {status}
    </span>
  );
}
