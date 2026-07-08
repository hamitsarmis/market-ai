// Typed client. Domain shapes come from the generated OpenAPI schema (run
// `npm run gen:types`), so we never hand-copy the contract.
import type { components } from "./schema";
import { API_BASE } from "../config";

export type Signal = components["schemas"]["Signal"];
export type AnalogStats = components["schemas"]["AnalogStats"];
export type ConfirmationResult = components["schemas"]["ConfirmationResult"];
export type BacktestRun = components["schemas"]["BacktestRun"];
export type BacktestReport = components["schemas"]["BacktestReport"];
export type Metrics = components["schemas"]["Metrics"];
export type StrategyConfig = components["schemas"]["StrategyConfig"];

export type Direction = Signal["direction"];
export type SignalState = Signal["state"];
export type EventType = Signal["event_type"];

export const SIGNAL_STATES: SignalState[] = [
  "NEW",
  "ANALYZED",
  "PENDING_CONFIRMATION",
  "TRADE_SIGNAL",
  "EXPIRED",
];
export const EVENT_TYPES: EventType[] = [
  "macro_regime",
  "exploit",
  "depeg",
  "regulation",
  "listing",
  "other",
];
export const RETURN_HORIZONS = ["5m", "15m", "1h", "4h"] as const;

export interface SignalFilters {
  state?: string;
  event_type?: string;
  instrument?: string;
  limit?: number;
}

function qs(params: Record<string, string | number | undefined>): string {
  const entries = Object.entries(params).filter(([, v]) => v !== undefined && v !== "");
  return entries.length
    ? "?" + entries.map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&")
    : "";
}

async function getJSON<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { signal });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return (await res.json()) as T;
}

export const api = {
  listSignals: (f: SignalFilters = {}, signal?: AbortSignal) =>
    getJSON<Signal[]>(`/signals${qs({ ...f })}`, signal),
  listBacktestRuns: (signal?: AbortSignal) => getJSON<BacktestRun[]>("/backtest/runs", signal),
  getBacktestReport: (id: string, signal?: AbortSignal) =>
    getJSON<BacktestReport>(`/backtest/runs/${encodeURIComponent(id)}`, signal),
  getStrategy: (signal?: AbortSignal) => getJSON<StrategyConfig>("/strategy", signal),
};

// WebSocket envelope (server -> client only, CONTRACT §8; not part of OpenAPI).
export type SignalSocketMessage =
  | { type: "signal.created"; signal: Signal }
  | { type: "signal.updated"; signal: Signal };
