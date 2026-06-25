import { EVENT_TYPES, SIGNAL_STATES } from "../api/client";

export interface FilterState {
  state?: string;
  event_type?: string;
  instrument?: string;
}

const sel = "bg-slate-900 border border-slate-700 rounded px-2 py-1 text-sm text-slate-200";

export function Filters({
  value,
  onChange,
  instruments,
}: {
  value: FilterState;
  onChange: (f: FilterState) => void;
  instruments: string[];
}) {
  const active = value.state || value.event_type || value.instrument;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <select
        className={sel}
        value={value.state ?? ""}
        onChange={(e) => onChange({ ...value, state: e.target.value || undefined })}
      >
        <option value="">all states</option>
        {SIGNAL_STATES.map((s) => (
          <option key={s} value={s}>{s}</option>
        ))}
      </select>
      <select
        className={sel}
        value={value.event_type ?? ""}
        onChange={(e) => onChange({ ...value, event_type: e.target.value || undefined })}
      >
        <option value="">all events</option>
        {EVENT_TYPES.map((s) => (
          <option key={s} value={s}>{s}</option>
        ))}
      </select>
      <select
        className={sel}
        value={value.instrument ?? ""}
        onChange={(e) => onChange({ ...value, instrument: e.target.value || undefined })}
      >
        <option value="">all instruments</option>
        {instruments.map((s) => (
          <option key={s} value={s}>{s}</option>
        ))}
      </select>
      {active && (
        <button className="text-xs text-slate-400 hover:text-slate-200" onClick={() => onChange({})}>
          clear
        </button>
      )}
    </div>
  );
}
