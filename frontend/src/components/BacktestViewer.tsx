import { useState } from "react";

import { useBacktestReport, useBacktestRuns } from "../hooks/useBacktest";
import { MetricsTable } from "./MetricsTable";
import { ReturnChart } from "./ReturnChart";

export function BacktestViewer() {
  const { runs, loading, error } = useBacktestRuns();
  const [selected, setSelected] = useState<string | null>(null);
  const { report, loading: reportLoading } = useBacktestReport(selected);

  if (loading) return <div className="text-sm text-slate-400">Loading runs…</div>;
  if (error) return <div className="text-sm text-bear">Failed to load runs: {error}</div>;
  if (runs.length === 0) return <BacktestEmpty />;

  return (
    <div className="flex gap-4">
      <aside className="flex w-56 shrink-0 flex-col gap-1">
        {runs.map((r) => (
          <button
            key={r.id}
            onClick={() => setSelected(r.id)}
            className={`rounded px-2 py-1 text-left ${
              selected === r.id ? "bg-slate-800 text-slate-100" : "text-slate-400 hover:bg-slate-800/50"
            }`}
          >
            <div className="font-mono text-xs">{r.id.slice(0, 8)}</div>
            <div className="text-xs text-slate-500">{new Date(r.created_at).toLocaleString()}</div>
          </button>
        ))}
      </aside>

      <section className="min-w-0 flex-1">
        {reportLoading && <div className="text-sm text-slate-400">Loading report…</div>}
        {report && (
          <div className="flex flex-col gap-5">
            <div>
              <h3 className="mb-2 text-sm text-slate-300">Overall mean return by horizon</h3>
              <div className="max-w-md">
                <ReturnChart metrics={report.overall} />
              </div>
            </div>
            <div className="overflow-x-auto">
              <MetricsTable byEventType={report.by_event_type ?? {}} overall={report.overall} />
            </div>
          </div>
        )}
        {!report && !reportLoading && <div className="text-sm text-slate-500">Select a run.</div>}
      </section>
    </div>
  );
}

function BacktestEmpty() {
  return (
    <div className="max-w-xl rounded-lg border border-slate-800 bg-slate-900/40 p-6 text-sm text-slate-400">
      <p className="mb-2 text-slate-300">No backtest runs stored yet.</p>
      <p>
        Backtests are produced offline by the <span className="text-slate-300">intelligence</span>{" "}
        harness and surfaced here once persisted:
      </p>
      <pre className="mt-2 overflow-x-auto rounded bg-slate-950 p-2 text-xs text-slate-300">
docker compose run --rm backend python -m intelligence.backtest --synthetic</pre>
    </div>
  );
}
