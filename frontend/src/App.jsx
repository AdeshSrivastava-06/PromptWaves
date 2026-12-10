import React, { useEffect, useRef, useState } from "react";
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
  const mainRef = useRef(null);
  const didMount = useRef(false);

  useEffect(() => {
    const active = TABS.find((t) => t.id === tab);
    document.title = active
      ? `${active.label} — Promptwaves NSE Research Desk`
      : "Promptwaves NSE Research Desk";

    if (!didMount.current) {
      didMount.current = true;
      return;
    }

    const timer = window.setTimeout(() => {
      const h1 = mainRef.current?.querySelector("h1");
      if (h1) {
        if (!h1.hasAttribute("tabindex")) {
          h1.setAttribute("tabindex", "-1");
        }
        h1.focus({ preventScroll: true });
      }
    }, 50);
    return () => window.clearTimeout(timer);
  }, [tab]);

  const handleSelectTicker = (ticker) => {
    setSelectedTicker(ticker);
    setTab("company");
  };

  return (
    <div className="shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <header className="topbar">
        <div className="brand">
          <span className="brand-title">Promptwaves Research Desk</span>
          <span className="brand-sub">NSE / NIFTY 50 TERMINAL</span>
        </div>
        <nav className="nav" aria-label="Primary">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              className={`nav-btn ${tab === t.id ? "active" : ""}`}
              aria-current={tab === t.id ? "page" : undefined}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </nav>
      </header>

      <main id="main-content" ref={mainRef} className="main" tabIndex={-1}>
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
