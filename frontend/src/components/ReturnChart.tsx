import { RETURN_HORIZONS, type Metrics } from "../api/client";
import { pct } from "../lib/format";

// Diverging bar per horizon: positive right of center (green), negative left (red).
export function ReturnChart({ metrics }: { metrics: Metrics }) {
  const values = RETURN_HORIZONS.map((h) => metrics.mean_return?.[h] ?? 0);
  const max = Math.max(0.0001, ...values.map((v) => Math.abs(v)));

  return (
    <div className="flex flex-col gap-2">
      {RETURN_HORIZONS.map((h, i) => {
        const v = values[i];
        const width = (Math.abs(v) / max) * 50;
        return (
          <div key={h} className="flex items-center gap-2 text-xs">
            <span className="w-8 text-slate-400">{h}</span>
            <div className="relative h-4 flex-1 rounded bg-slate-800/50">
              <div className="absolute bottom-0 left-1/2 top-0 w-px bg-slate-600" />
              <div
                className={`absolute bottom-0 top-0 ${
                  v >= 0 ? "left-1/2 bg-bull/70" : "right-1/2 bg-bear/70"
                }`}
                style={{ width: `${width}%` }}
              />
            </div>
            <span className={`w-16 text-right ${v >= 0 ? "text-bull" : "text-bear"}`}>{pct(v)}</span>
          </div>
        );
      })}
    </div>
  );
}
