import { useEffect, useState } from "react";

import { api, type StrategyConfig } from "../api/client";

// Fetches the active strategy definition once (GET /strategy). Single source: the
// same YAML the backtest reads, so the dashboard shows exactly the measured params.
export function useStrategy(): StrategyConfig | null {
  const [strategy, setStrategy] = useState<StrategyConfig | null>(null);
  useEffect(() => {
    const ctrl = new AbortController();
    api
      .getStrategy(ctrl.signal)
      .then(setStrategy)
      .catch(() => {
        /* strategy panel is best-effort; ignore */
      });
    return () => ctrl.abort();
  }, []);
  return strategy;
}
