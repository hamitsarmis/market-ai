import { useEffect, useState } from "react";
import { mmss, secondsUntil } from "../lib/format";

// Live countdown to confirm_deadline for PENDING_CONFIRMATION signals.
export function Countdown({ deadline }: { deadline: string }) {
  const [secs, setSecs] = useState(() => secondsUntil(deadline) ?? 0);

  useEffect(() => {
    setSecs(secondsUntil(deadline) ?? 0);
    const t = setInterval(() => setSecs(secondsUntil(deadline) ?? 0), 1000);
    return () => clearInterval(t);
  }, [deadline]);

  const done = secs <= 0;
  return (
    <span className={`font-mono text-xs ${done ? "text-slate-500" : "text-amber-300"}`}>
      {done ? "expiring…" : `⏳ ${mmss(secs)}`}
    </span>
  );
}
