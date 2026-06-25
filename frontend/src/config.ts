// API + WebSocket URLs. Resolution order: runtime env.js (prod container) ->
// Vite build-time env -> localhost default. Never hardcoded in components.

type RuntimeEnv = { API_BASE?: string; WS_URL?: string };

const runtime: RuntimeEnv =
  (typeof window !== "undefined" && (window as unknown as { __ENV__?: RuntimeEnv }).__ENV__) || {};

const stripTrailingSlash = (u: string): string => u.replace(/\/+$/, "");

function deriveWsOrigin(apiBase: string): string {
  try {
    const url = new URL(apiBase);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    return stripTrailingSlash(url.origin);
  } catch {
    return "ws://127.0.0.1:8000";
  }
}

export const API_BASE = stripTrailingSlash(
  runtime.API_BASE || (import.meta.env.VITE_API_BASE_URL as string) || "http://127.0.0.1:8000",
);

const wsOrigin =
  runtime.WS_URL || (import.meta.env.VITE_WS_URL as string) || deriveWsOrigin(API_BASE);

export const WS_SIGNALS_URL = `${stripTrailingSlash(wsOrigin)}/ws/signals`;
