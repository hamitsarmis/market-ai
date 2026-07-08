import { useCallback, useEffect, useState } from "react";

import { api, type Signal, type SignalSocketMessage } from "../api/client";
import { WS_SIGNALS_URL } from "../config";

export type WsStatus = "connecting" | "open" | "closed";

// Seeds from GET /signals, then keeps a live map current from /ws/signals.
export function useSignals(opts?: { state?: string; event_type?: string; limit?: number }) {
  const stateFilter = opts?.state;
  const eventTypeFilter = opts?.event_type;
  const limit = opts?.limit ?? 200;
  const [byId, setById] = useState<Map<string, Signal>>(new Map());
  const [status, setStatus] = useState<WsStatus>("connecting");
  const [error, setError] = useState<string | null>(null);

  const upsert = useCallback((sig: Signal) => {
    setById((prev) => {
      const next = new Map(prev);
      next.set(sig.id, sig);
      return next;
    });
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    api
      .listSignals(
        {
          limit,
          ...(stateFilter ? { state: stateFilter } : {}),
          ...(eventTypeFilter ? { event_type: eventTypeFilter } : {}),
        },
        ctrl.signal,
      )
      .then((sigs) => setById(new Map(sigs.map((s) => [s.id, s]))))
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(String(e));
      });
    return () => ctrl.abort();
  }, [stateFilter, eventTypeFilter, limit]);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let closed = false;
    let backoff = 1000;
    let timer: number | undefined;

    const connect = () => {
      setStatus("connecting");
      ws = new WebSocket(WS_SIGNALS_URL);
      ws.onopen = () => {
        setStatus("open");
        backoff = 1000;
      };
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data) as SignalSocketMessage;
          if (msg.type === "signal.created" || msg.type === "signal.updated") {
            const stateOk = !stateFilter || msg.signal.state === stateFilter;
            const eventOk = !eventTypeFilter || msg.signal.event_type === eventTypeFilter;
            if (stateOk && eventOk) upsert(msg.signal);
          }
        } catch {
          /* ignore non-JSON frames */
        }
      };
      ws.onclose = () => {
        setStatus("closed");
        if (!closed) {
          timer = window.setTimeout(connect, backoff);
          backoff = Math.min(backoff * 2, 15000);
        }
      };
      ws.onerror = () => ws?.close();
    };

    connect();
    return () => {
      closed = true;
      if (timer) clearTimeout(timer);
      ws?.close();
    };
  }, [upsert, stateFilter, eventTypeFilter]);

  const signals = [...byId.values()].sort((a, b) => (a.created_at < b.created_at ? 1 : -1));
  return { signals, status, error };
}
