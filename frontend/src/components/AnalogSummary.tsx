import type { AnalogStats } from "../api/client";
import { pct } from "../lib/format";

// "5 similar · 1h avg +0.3% · 4/5 up" — honest about a thin corpus.
export function AnalogSummary({ analog }: { analog: AnalogStats | null }) {
  if (!analog || analog.sample_size === 0) {
    return <span className="text-xs text-slate-500">no historical analogs yet</span>;
  }
  const mean1h = analog.mean_return?.["1h"];
  const hit1h = analog.hit_rate?.["1h"];
  const ups = hit1h === undefined ? null : Math.round(hit1h * analog.sample_size);
  return (
    <div className="text-xs text-slate-400">
      <span className="text-slate-300">{analog.sample_size}</span> similar · 1h avg{" "}
      <span className={(mean1h ?? 0) >= 0 ? "text-bull" : "text-bear"}>{pct(mean1h)}</span>
      {ups !== null && (
        <>
          {" "}
          · {ups}/{analog.sample_size} up
        </>
      )}
    </div>
  );
}
