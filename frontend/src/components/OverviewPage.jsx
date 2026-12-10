import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function OverviewPage({ onSelectTicker }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [batchProgress, setBatchProgress] = useState(null);

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.overview();
      setData(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const runAllAgents = async () => {
    if (!data?.companies?.length) return;
    const tickers = data.companies.map((c) => c.ticker);
    for (let i = 0; i < tickers.length; i += 1) {
      const t = tickers[i];
      setBatchProgress({ current: i + 1, total: tickers.length, ticker: t });
      try {
        await api.analyzeTicker(t);
      } catch (err) {
        setError(`Agent run failed on ${t}: ${err.message}`);
        break;
      }
    }
    setBatchProgress(null);
    await load();
  };

  const companies = data?.companies || [];
  const bt = data?.backtest || {};
  const analyzedCount = companies.filter((c) => c.probability !== null).length;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">NSE Nifty 50 Research Desk</h1>
          <p className="page-subtitle">
            4-week outperformance probabilities vs Nifty 50 (^NSEI), backed by verified sources and bounded Judge adjustments.
          </p>
        </div>
        <div className="page-header-actions" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="button" className="btn btn-secondary" onClick={load} disabled={loading || !!batchProgress}>
            Reload Table
          </button>
          <button type="button" className="btn btn-brown" onClick={runAllAgents} disabled={loading || !!batchProgress}>
            {batchProgress
              ? `Running Agents (${batchProgress.current}/${batchProgress.total}: ${batchProgress.ticker})`
              : "Run AI Agents & Judge on All 12 Stocks"}
          </button>
        </div>
      </div>

      {error && <div className="alert alert-err" role="alert">{error}</div>}

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Universe Coverage</div>
          <div className="kpi-value">{companies.length} Stocks</div>
          <div className="kpi-note">{analyzedCount} with saved forecasts</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Walk-Forward Brier</div>
          <div className="kpi-value">{bt.brier_calibrated != null ? bt.brier_calibrated.toFixed(4) : "N/A"}</div>
          <div className="kpi-note">
            Baseline 0.50: {bt.baseline_brier != null ? bt.baseline_brier.toFixed(4) : "0.2500"} (n={bt.n_samples || 0})
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Shrinkage Alpha</div>
          <div className="kpi-value">{bt.alpha != null ? bt.alpha.toFixed(2) : "N/A"}</div>
          <div className="kpi-note">Out-of-sample calibration factor</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Market Data Feed</div>
          <div className="kpi-value" style={{ fontSize: 15 }}>Yahoo Finance</div>
          <div className="kpi-note">Free exchange data; may be delayed</div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-header">
          <h2 className="panel-title">Universe Forecasts</h2>
          <span className="mono" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
            Click any ticker to inspect debate, citations, and live feed re-run
          </span>
        </div>
        {loading ? (
          <p aria-live="polite">Loading universe data...</p>
        ) : (
          <div className="table-wrap">
            <table aria-label="Nifty 50 universe forecasts">
              <thead>
                <tr>
                  <th scope="col">Ticker</th>
                  <th scope="col">Company</th>
                  <th scope="col">Sector</th>
                  <th scope="col" className="num">Close (INR)</th>
                  <th scope="col">Price Date</th>
                  <th scope="col">Direction (4W)</th>
                  <th scope="col" className="num">Prob (%)</th>
                  <th scope="col" className="num">Base / Adj</th>
                  <th scope="col" className="num">Cit. Pass</th>
                  <th scope="col" className="num">Docs</th>
                  <th scope="col">Action</th>
                </tr>
              </thead>
              <tbody>
                {companies.map((c) => {
                  const isOut = c.direction === "Outperform Nifty 50";
                  return (
                    <tr key={c.ticker}>
                      <td className="mono" style={{ fontWeight: 600 }}>{c.ticker}</td>
                      <td>{c.name}</td>
                      <td>{c.sector}</td>
                      <td className="num">{c.close != null ? c.close.toFixed(2) : "No data"}</td>
                      <td className="mono">{c.price_date || "N/A"}</td>
                      <td>
                        {c.direction ? (
                          <span className={`badge ${isOut ? "badge-pos" : "badge-neg"}`}>
                            {c.direction}
                          </span>
                        ) : (
                          <span className="badge">Not analyzed</span>
                        )}
                      </td>
                      <td className="num" style={{ fontWeight: 600 }}>
                        {c.probability != null ? `${(c.probability * 100).toFixed(1)}%` : "--"}
                      </td>
                      <td className="num">
                        {c.base_probability != null
                          ? `${(c.base_probability * 100).toFixed(1)}% / ${c.adjustment >= 0 ? "+" : ""}${(c.adjustment * 100).toFixed(1)}pp`
                          : "--"}
                      </td>
                      <td className="num">
                        {c.citation_pass_rate != null ? `${(c.citation_pass_rate * 100).toFixed(0)}%` : "--"}
                      </td>
                      <td className="num">{c.verified_docs}</td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          style={{ padding: "4px 10px", fontSize: 12 }}
                          onClick={() => onSelectTicker(c.ticker)}
                        >
                          Research
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
