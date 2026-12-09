import React, { useState } from "react";
import CompanyPage from "./components/CompanyPage";
import OverviewPage from "./components/OverviewPage";
import PortfolioPage from "./components/PortfolioPage";
import QuarantinePage from "./components/QuarantinePage";
import StatusPage from "./components/StatusPage";

const TABS = [
  { id: "overview", label: "Overview" },
  { id: "company", label: "Company Research" },
  { id: "portfolio", label: "Paper Portfolio" },
  { id: "quarantine", label: "Quarantine" },
  { id: "status", label: "Data Status" },
];

export default function App() {
  const [tab, setTab] = useState("overview");
  const [selectedTicker, setSelectedTicker] = useState("HDFCBANK.NS");

  const handleSelectTicker = (ticker) => {
    setSelectedTicker(ticker);
    setTab("company");
  };

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-title">Promptwaves Research Desk</span>
          <span className="brand-sub">NSE / NIFTY 50 TERMINAL</span>
        </div>
        <nav className="nav">
          {TABS.map((t) => (
            <button
              key={t.id}
              className={`nav-btn ${tab === t.id ? "active" : ""}`}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </nav>
      </header>

      <main className="main">
        {tab === "overview" && <OverviewPage onSelectTicker={handleSelectTicker} />}
        {tab === "company" && (
          <CompanyPage
            selectedTicker={selectedTicker}
            onChangeTicker={setSelectedTicker}
          />
        )}
        {tab === "portfolio" && <PortfolioPage />}
        {tab === "quarantine" && <QuarantinePage />}
        {tab === "status" && <StatusPage />}
      </main>

      <footer className="footer">
        Educational research only. Not investment advice. Paper trading only. No guaranteed or promised returns. Market data from free public sources may be delayed.
      </footer>
    </div>
  );
}
