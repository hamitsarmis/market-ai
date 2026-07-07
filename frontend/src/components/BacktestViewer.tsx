import { useEffect, useState } from "react";

import type { BacktestRun } from "../api/client";
import { useBacktestReport, useBacktestRuns } from "../hooks/useBacktest";
import { MetricsTable } from "./MetricsTable";
import { ReturnChart } from "./ReturnChart";

type Counts = {
  events?: number;
  triggered?: number;
  confirmed?: number;
  skipped_no_price?: number;
};

function runCounts(run: BacktestRun | undefined): Counts | undefined {
  const params = run?.params as Record<string, unknown> | null | undefined;
  return (params?.["counts"] as Counts | undefined) ?? undefined;
}

function runDateRange(run: BacktestRun | undefined): string | null {
  const params = run?.params as Record<string, unknown> | null | undefined;
  const start = params?.["dataset_start"] as string | undefined;
  const end = params?.["dataset_end"] as string | undefined;
  if (!start || !end) return null;
  const fmt = (s: string) => new Date(s).toLocaleString();
  return `${fmt(start)} → ${fmt(end)}`;
}

export function BacktestViewer() {
  const { runs, loading, error } = useBacktestRuns();
  const [selected, setSelected] = useState<string | null>(null);
  const { report, loading: reportLoading } = useBacktestReport(selected);

  // Default to the most recent run so the report shows immediately.
  useEffect(() => {
    if (selected === null && runs.length > 0) setSelected(runs[0].id);
  }, [runs, selected]);

  const selectedRun = runs.find((r) => r.id === selected);
  const counts = runCounts(selectedRun);
  const dateRange = runDateRange(selectedRun);

  if (loading) return <div className="text-sm text-slate-400">Loading runs…</div>;
  if (error) return <div className="text-sm text-bear">Failed to load runs: {error}</div>;
  if (runs.length === 0) return <BacktestEmpty />;

  return (
    <div className="flex gap-4">
      <aside className="flex w-64 shrink-0 flex-col gap-1">
        {runs.map((r) => (
          <button
            key={r.id}
            onClick={() => setSelected(r.id)}
            className={`rounded px-2 py-1.5 text-left ${
              selected === r.id ? "bg-slate-800 text-slate-100" : "text-slate-400 hover:bg-slate-800/50"
            }`}
          >
            <div className="truncate text-xs text-slate-200">{r.dataset_ref}</div>
            <div className="font-mono text-[10px] text-slate-500">
              {r.id.slice(0, 8)} · {new Date(r.created_at).toLocaleString()}
            </div>
          </button>
        ))}
      </aside>

      <section className="min-w-0 flex-1">
        {reportLoading && <div className="text-sm text-slate-400">Loading report…</div>}
        {report && (
          <div className="flex flex-col gap-5">
            <div>
              <div className="text-sm text-slate-300">{selectedRun?.dataset_ref}</div>
              {dateRange && (
                <div className="text-xs text-slate-400">
                  <span className="text-slate-500">dataset:</span> {dateRange}
                </div>
              )}
              {counts && (
                <div className="text-xs text-slate-500">
                  {counts.events ?? "—"} events · {counts.triggered ?? "—"} triggered ·{" "}
                  {counts.confirmed ?? "—"} confirmed
                  {counts.skipped_no_price ? ` · ${counts.skipped_no_price} skipped` : ""}
                </div>
              )}
            </div>
            <div>
              <h3 className="mb-2 text-sm text-slate-300">Overall mean return by horizon (raw bias)</h3>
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
      <p>Run one (it persists to the DB and shows up here):</p>
      <pre className="mt-2 overflow-x-auto rounded bg-slate-950 p-2 text-xs text-slate-300">
docker compose run --rm backend python -m backend.backtest --synthetic</pre>
    </div>
  );
}
