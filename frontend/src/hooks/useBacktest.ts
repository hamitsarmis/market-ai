import { useEffect, useState } from "react";

import { api, type BacktestReport, type BacktestRun } from "../api/client";

export function useBacktestRuns() {
  const [runs, setRuns] = useState<BacktestRun[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const ctrl = new AbortController();
    api
      .listBacktestRuns(ctrl.signal)
      .then(setRuns)
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(String(e));
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  }, []);

  return { runs, error, loading };
}

export function useBacktestReport(id: string | null) {
  const [report, setReport] = useState<BacktestReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!id) {
      setReport(null);
      return;
    }
    const ctrl = new AbortController();
    setLoading(true);
    setError(null);
    api
      .getBacktestReport(id, ctrl.signal)
      .then(setReport)
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(String(e));
      })
      .finally(() => setLoading(false));
    return () => ctrl.abort();
  }, [id]);

  return { report, error, loading };
}
