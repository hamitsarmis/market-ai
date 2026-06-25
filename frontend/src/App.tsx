import { useState, type ReactNode } from "react";

import { BacktestViewer } from "./components/BacktestViewer";
import { SignalFeed } from "./components/SignalFeed";

type Tab = "live" | "backtest";

export default function App() {
  const [tab, setTab] = useState<Tab>("live");
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-10 border-b border-slate-800 bg-[#0b0f17]/90 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center gap-6 px-4 py-3">
          <div className="flex items-baseline gap-2">
            <span className="font-semibold text-slate-100">Market AI</span>
            <span className="text-xs text-slate-500">news-driven signals</span>
          </div>
          <nav className="flex gap-1">
            <TabButton active={tab === "live"} onClick={() => setTab("live")}>
              Live feed
            </TabButton>
            <TabButton active={tab === "backtest"} onClick={() => setTab("backtest")}>
              Backtest
            </TabButton>
          </nav>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-4">
        {tab === "live" ? <SignalFeed /> : <BacktestViewer />}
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
