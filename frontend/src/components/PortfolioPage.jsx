import React, { useEffect, useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api";

export default function PortfolioPage() {
  const [port, setPort] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.getPortfolio();
      setPort(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  if (loading) return <p aria-live="polite">Computing paper portfolio, backtest, and stress scenarios...</p>;
  if (error) return <div className="alert alert-err" role="alert">{error}</div>;
  if (!port) return null;

  const bt = port.backtest || {};
  const st = port.stress_tests || {};
  const rep = st.historical_replay || {};
  const ws = st.worst_sector || {};
  const curve = bt.equity_curve || [];
  const sectors = Object.entries(port.sector_allocation || {});
  const firstPt = curve[0];
  const lastPt = curve[curve.length - 1];
  const equityChartLabel =
    firstPt && lastPt
      ? `Backtest equity curve from ${firstPt.date} to ${lastPt.date}. Paper Portfolio NAV moved from ${firstPt.portfolio_nav} to ${lastPt.portfolio_nav}; Nifty 50 NAV moved from ${firstPt.nifty_nav} to ${lastPt.nifty_nav}.`
      : "Backtest equity curve chart.";
  const drawdownChartLabel =
    firstPt && lastPt
      ? `Portfolio drawdown chart from ${firstPt.date} to ${lastPt.date}. Drawdown started at ${(firstPt.drawdown * 100).toFixed(2)}% and ended at ${(lastPt.drawdown * 100).toFixed(2)}%, with maximum drawdown ${(bt.max_drawdown * 100).toFixed(2)}%.`
      : "Portfolio drawdown chart.";

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Paper Portfolio &amp; Risk Limits</h1>
          <p className="page-subtitle">
            Plain-Python sizing from probability edge and 20d volatility: max 20% per stock, max 40% per sector, &gt;=10% cash buffer, 12% drawdown control.
          </p>
        </div>
        <button type="button" className="btn btn-secondary" onClick={load}>
          Recompute Portfolio
        </button>
      </div>

      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Cash Buffer</div>
          <div className="kpi-value">{port.cash_pct?.toFixed(1)}%</div>
          <div className="kpi-note">Minimum required: 10.0%</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Backtest Sharpe</div>
          <div className="kpi-value">{bt.sharpe?.toFixed(3)}</div>
          <div className="kpi-note">Walk-forward real-price simulation</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Max Drawdown</div>
          <div className="kpi-value">{(bt.max_drawdown * 100).toFixed(2)}%</div>
          <div className="kpi-note">Exposure halves below -12% DD</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Total Return vs Nifty</div>
          <div className="kpi-value">
            {(bt.total_return * 100).toFixed(1)}% / {(bt.nifty_return * 100).toFixed(1)}%
          </div>
          <div className="kpi-note">Paper portfolio vs ^NSEI</div>
        </div>
      </div>

      <div className="two-col">
        <div className="panel">
          <div className="panel-header">
            <h2 className="panel-title">Target Stock Weights</h2>
          </div>
          <div className="table-wrap">
            <table aria-label="Target stock weights">
              <thead>
                <tr>
                  <th scope="col">Ticker</th>
                  <th scope="col">Sector</th>
                  <th scope="col" className="num">Prob (%)</th>
                  <th scope="col" className="num">Vol 20d</th>
                  <th scope="col" className="num">Weight (%)</th>
                </tr>
              </thead>
              <tbody>
                {(port.positions || []).map((p) => (
                  <tr key={p.ticker}>
                    <td className="mono" style={{ fontWeight: 600 }}>{p.ticker}</td>
                    <td>{p.sector}</td>
                    <td className="num">{(p.probability * 100).toFixed(1)}%</td>
                    <td className="num">{(p.vol_20d * 100).toFixed(1)}%</td>
                    <td className="num" style={{ fontWeight: 600 }}>{p.weight_pct.toFixed(2)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div>
          <div className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Sector Allocation (Cap 40%)</h2>
            </div>
            <div className="table-wrap">
              <table aria-label="Sector allocation">
                <thead>
                  <tr>
                    <th scope="col">Sector</th>
                    <th scope="col" className="num">Weight (%)</th>
                  </tr>
                </thead>
                <tbody>
                  {sectors.map(([sec, w]) => (
                    <tr key={sec}>
                      <td>{sec}</td>
                      <td className="num">{(w * 100).toFixed(2)}%</td>
                    </tr>
                  ))}
                  <tr>
                    <td style={{ fontWeight: 600 }}>Cash Buffer</td>
                    <td className="num" style={{ fontWeight: 600 }}>{port.cash_pct?.toFixed(2)}%</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <div className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Stress Tests</h2>
            </div>
            <div className="table-wrap">
              <table aria-label="Portfolio stress tests">
                <thead>
                  <tr>
                    <th scope="col">Scenario</th>
                    <th scope="col" className="num">Impact</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Market Down 10% (beta-adjusted)</td>
                    <td className="num">{(st.market_down_10 * 100).toFixed(2)}%</td>
                  </tr>
                  <tr>
                    <td>Worst Sector Down 15% ({ws.sector || "N/A"})</td>
                    <td className="num">{((ws.impact || 0) * 100).toFixed(2)}%</td>
                  </tr>
                  <tr>
                    <td>Historical Replay ({rep.start} to {rep.end})</td>
                    <td className="num">
                      {((rep.portfolio_return || 0) * 100).toFixed(2)}% (Nifty: {((rep.nifty_return || 0) * 100).toFixed(2)}%)
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>

      {curve.length > 0 && (
        <div className="two-col">
          <div className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Backtest Equity Curve (Growth of 1.0 INR)</h2>
            </div>
            <div role="img" aria-label={equityChartLabel} style={{ width: "100%", height: 270 }}>
              <ResponsiveContainer>
                <LineChart data={curve}>
                  <CartesianGrid stroke="#e6dfd7" strokeDasharray="3 3" />
                  <XAxis dataKey="date" tick={{ fontSize: 11 }} minTickGap={40} />
                  <YAxis tick={{ fontSize: 11 }} domain={["auto", "auto"]} />
                  <Tooltip />
                  <Line type="monotone" dataKey="portfolio_nav" name="Paper Portfolio" stroke="#6b4423" strokeWidth={2} dot={false} />
                  <Line type="monotone" dataKey="nifty_nav" name="Nifty 50" stroke="#141210" strokeWidth={1.5} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
            <p className="sr-only">{equityChartLabel}</p>
          </div>

          <div className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Portfolio Drawdown (%)</h2>
            </div>
            <div role="img" aria-label={drawdownChartLabel} style={{ width: "100%", height: 270 }}>
              <ResponsiveContainer>
                <LineChart data={curve.map((c) => ({ ...c, dd_pct: Number((c.drawdown * 100).toFixed(2)) }))}>
                  <CartesianGrid stroke="#e6dfd7" strokeDasharray="3 3" />
                  <XAxis dataKey="date" tick={{ fontSize: 11 }} minTickGap={40} />
                  <YAxis tick={{ fontSize: 11 }} unit="%" />
                  <Tooltip />
                  <Line type="monotone" dataKey="dd_pct" name="Drawdown (%)" stroke="#7f231c" strokeWidth={1.5} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            </div>
            <p className="sr-only">{drawdownChartLabel}</p>
          </div>
        </div>
      )}
    </div>
  );
}
