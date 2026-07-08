import { useEffect, useState } from "react";

// Live last-trade prices for the given instruments, straight from Binance's public
// combined websocket stream (browser → Binance, no backend proxy). Re-subscribes
// when the instrument set changes and reconnects with backoff on drop. Empty input
// opens no socket. Anonymous & free; only runs while the tab is open.
export function useBinancePrices(instruments: string[]): Map<string, number> {
  // Stable key so the effect only re-subscribes when the SET actually changes.
  const key = Array.from(new Set(instruments)).sort().join(",");
  const [prices, setPrices] = useState<Map<string, number>>(new Map());

  useEffect(() => {
    if (!key) {
      setPrices(new Map());
      return;
    }
    const streams = key
      .split(",")
      .map((s) => `${s.toLowerCase()}@miniTicker`)
      .join("/");
    const url = `wss://stream.binance.com:9443/stream?streams=${streams}`;
    let ws: WebSocket | null = null;
    let closed = false;
    let timer: number | undefined;
    let backoff = 1000;

    const connect = () => {
      ws = new WebSocket(url);
      ws.onopen = () => {
        backoff = 1000;
      };
      ws.onmessage = (ev) => {
        try {
          // combined-stream frame: { stream, data: { s: "BTCUSDT", c: "last price", ... } }
          const msg = JSON.parse(ev.data) as { data?: { s?: string; c?: string } };
          const d = msg.data;
          if (d?.s && d.c) {
            const price = parseFloat(d.c);
            if (Number.isFinite(price)) {
              setPrices((prev) => {
                const next = new Map(prev);
                next.set(d.s as string, price);
                return next;
              });
            }
          }
        } catch {
          /* ignore non-JSON frames */
        }
      };
      ws.onclose = () => {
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
  }, [key]);

  return prices;
}
