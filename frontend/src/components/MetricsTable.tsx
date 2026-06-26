import { RETURN_HORIZONS, type Metrics } from "../api/client";
import { num, pct } from "../lib/format";

export function MetricsTable({
  byEventType,
  overall,
}: {
  byEventType: Record<string, Metrics>;
  overall: Metrics;
}) {
  const rows: [string, Metrics][] = [...Object.entries(byEventType), ["overall", overall]];
  return (
    <table className="w-full border-collapse text-sm">
      <thead>
        <tr className="text-left text-slate-400">
          <th className="py-2 pr-4 font-normal">event_type</th>
          <th className="py-2 pr-4 font-normal">n</th>
          {RETURN_HORIZONS.map((h) => (
            <th key={`m-${h}`} className="py-2 pr-4 font-normal">mean {h}</th>
          ))}
          {RETURN_HORIZONS.map((h) => (
            <th key={`h-${h}`} className="py-2 pr-4 font-normal">hit {h}</th>
          ))}
          {RETURN_HORIZONS.map((h) => (
            <th key={`pf-${h}`} className="py-2 pr-4 font-normal">PF {h}</th>
          ))}
          {RETURN_HORIZONS.map((h) => (
            <th key={`dd-${h}`} className="py-2 pr-4 font-normal">maxDD {h}</th>
          ))}
          {RETURN_HORIZONS.map((h) => (
            <th key={`sh-${h}`} className="py-2 pr-4 font-normal">Sharpe {h}</th>
          ))}
          <th className="py-2 pr-4 font-normal">corr(conf,ret)</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([name, m]) => (
          <tr
            key={name}
            className={`border-t border-slate-800 ${
              name === "overall" ? "font-medium text-slate-100" : "text-slate-300"
            }`}
          >
            <td className="py-2 pr-4">{name}</td>
            <td className="py-2 pr-4">{m.sample_size}</td>
            {RETURN_HORIZONS.map((h) => {
              const v = m.mean_return?.[h] ?? 0;
              return (
                <td key={`m-${h}`} className={`py-2 pr-4 ${v >= 0 ? "text-bull" : "text-bear"}`}>
                  {pct(m.mean_return?.[h])}
                </td>
              );
            })}
            {RETURN_HORIZONS.map((h) => (
              <td key={`h-${h}`} className="py-2 pr-4 text-slate-300">
                {Math.round((m.hit_rate?.[h] ?? 0) * 100)}%
              </td>
            ))}
            {RETURN_HORIZONS.map((h) => {
              const pf = m.profit_factor?.[h] ?? 0;
              return (
                <td key={`pf-${h}`} className={`py-2 pr-4 ${pf >= 1 ? "text-bull" : "text-bear"}`}>
                  {pf ? pf.toFixed(2) : "—"}
                </td>
              );
            })}
            {RETURN_HORIZONS.map((h) => {
              const dd = m.max_drawdown?.[h];
              return (
                <td key={`dd-${h}`} className="py-2 pr-4 text-amber-300/90">
                  {dd == null ? "—" : `${(dd * 100).toFixed(1)}%`}
                </td>
              );
            })}
            {RETURN_HORIZONS.map((h) => {
              const sh = m.sharpe_ratio?.[h];
              return (
                <td key={`sh-${h}`} className={`py-2 pr-4 ${(sh ?? 0) >= 0 ? "text-bull" : "text-bear"}`}>
                  {sh == null ? "—" : sh.toFixed(2)}
                </td>
              );
            })}
            <td className="py-2 pr-4 text-slate-300">{num(m.confidence_return_corr)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
