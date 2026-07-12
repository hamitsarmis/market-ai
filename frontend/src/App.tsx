import { useEffect, useState, type ReactNode } from "react";

import { BacktestViewer } from "./components/BacktestViewer";
import { LiveTrading } from "./components/LiveTrading";
import { SignalFeed } from "./components/SignalFeed";

type Tab = "live" | "trading" | "backtest";

function tabFromHash(): Tab {
  const h = typeof window !== "undefined" ? window.location.hash : "";
  if (h === "#backtest") return "backtest";
  if (h === "#trading") return "trading";
  return "live";
}

export default function App() {
  const [tab, setTab] = useState<Tab>(tabFromHash);

  useEffect(() => {
    const onHash = () => setTab(tabFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const select = (t: Tab) => {
    window.location.hash = t === "live" ? "" : `#${t}`;
    setTab(t);
  };

  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-10 border-b border-slate-800 bg-[#0b0f17]/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center gap-6 px-4 py-3">
          <div className="flex items-baseline gap-2">
            <span className="font-semibold text-slate-100">Market AI</span>
            <span className="text-xs text-slate-500">news-driven signals</span>
            <span
              className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] uppercase tracking-wide text-slate-400"
              title="Bütün zaman damgaları UTC gösterilir — tarayıcının saat dilimi kullanılmaz"
            >
              all times UTC
            </span>
          </div>
          <nav className="flex gap-1">
            <TabButton active={tab === "live"} onClick={() => select("live")}>
              Live feed
            </TabButton>
            <TabButton active={tab === "trading"} onClick={() => select("trading")}>
              Live trading
            </TabButton>
            <TabButton active={tab === "backtest"} onClick={() => select("backtest")}>
              Backtest
            </TabButton>
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-4">
        {tab === "live" ? <SignalFeed /> : tab === "trading" ? <LiveTrading /> : <BacktestViewer />}
      </main>
    </div>
  );
}

function TabButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      className={`rounded px-3 py-1.5 text-sm ${
        active ? "bg-slate-800 text-slate-100" : "text-slate-400 hover:text-slate-200"
      }`}
    >
      {children}
    </button>
  );
}
