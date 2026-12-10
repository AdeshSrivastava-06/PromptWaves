import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function StatusPage() {
  const [status, setStatus] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.status();
      setStatus(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleRefreshAll = async () => {
    setRefreshing(true);
    setError("");
    setMsg("");
    try {
      const res = await api.refreshAll();
      setMsg(
        `Refreshed live sources. Safety processed: ${res.safety?.processed || 0}, indexed chunks: ${res.indexed_chunks || 0}.`
      );
      await load();
    } catch (err) {
      setError(err.message);
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Data Status &amp; Source Health</h1>
          <p className="page-subtitle">
            Live ingestion status, document counts, and fallback snapshot metadata.
          </p>
        </div>
        <button type="button" className="btn btn-brown" onClick={handleRefreshAll} disabled={refreshing}>
          {refreshing ? "Refreshing Live Sources..." : "Refresh All Live Sources"}
        </button>
      </div>

      {error && <div className="alert alert-err" role="alert">{error}</div>}
      {msg && <div className="alert" aria-live="polite">{msg}</div>}

      {loading ? (
        <p aria-live="polite">Loading source health...</p>
      ) : status ? (
        <>
          <div className="kpi-grid">
            <div className="kpi-card">
              <div className="kpi-label">Price Rows</div>
              <div className="kpi-value">{status.price_rows}</div>
              <div className="kpi-note">Yahoo Finance daily OHLCV</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Saved Forecasts</div>
              <div className="kpi-value">{status.forecast_count}</div>
              <div className="kpi-note">Timestamped &amp; input-hashed</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Quarantined Items</div>
              <div className="kpi-value">{status.quarantine_count}</div>
              <div className="kpi-note">Excluded from agent context</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Snapshot Timestamp</div>
              <div className="kpi-value" style={{ fontSize: 14 }}>
                {(status.snapshot?.snapshot_at || "None").slice(0, 19)}
              </div>
              <div className="kpi-note">Fallback only if live source fails</div>
            </div>
          </div>

          <div className="panel" style={{ marginBottom: 18 }}>
            <div className="panel-header">
              <h2 className="panel-title">LLM Provider Health</h2>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Provider</th>
                    <th>Models in Use</th>
                    <th>Last Success</th>
                    <th>Last Error</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(status.llm || {}).map(([provider, info]) => (
                    <tr key={provider}>
                      <td className="mono">{provider}{info.configured ? "" : " (not configured)"}</td>
                      <td className="mono" style={{ fontSize: 12 }}>
                        Small: {info.models?.small || "—"}<br />Large: {info.models?.large || "—"}
                      </td>
                      <td className="mono">{(info.last_success || "Never").slice(0, 19)}</td>
                      <td style={{ fontSize: 12, color: "var(--ink-muted)" }}>{info.last_error || "none"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="two-col">
            <div className="panel">
              <div className="panel-header">
                <h2 className="panel-title">Source Health</h2>
              </div>
              <div className="table-wrap">
                <table aria-label="Data source health">
                  <thead>
                    <tr>
                      <th scope="col">Source</th>
                      <th scope="col">Status</th>
                      <th scope="col" className="num">Docs</th>
                      <th scope="col">Last Success</th>
                      <th scope="col">Error</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(status.sources || []).map((s) => (
                      <tr key={s.source_name}>
                        <td className="mono">{s.source_name}</td>
                        <td>
                          <span className={`badge ${s.status === "ok" ? "badge-pos" : "badge-brown"}`}>
                            {s.status}
                          </span>
                        </td>
                        <td className="num">{s.doc_count}</td>
                        <td className="mono">{(s.last_success_at || "Never").slice(0, 19)}</td>
                        <td style={{ fontSize: 12, color: "var(--ink-muted)" }}>
                          {s.error_message || "none"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="panel">
              <div className="panel-header">
                <h2 className="panel-title">Documents by Type &amp; Safety Status</h2>
              </div>
              <div className="table-wrap">
                <table aria-label="Documents by type and safety status">
                  <thead>
                    <tr>
                      <th scope="col">Source Type</th>
                      <th scope="col">Safety Status</th>
                      <th scope="col" className="num">Count</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(status.document_counts || []).map((d, idx) => (
                      <tr key={`${d.source_type}-${d.safety_status}-${idx}`}>
                        <td className="mono">{d.source_type}</td>
                        <td>
                          <span
                            className={`badge ${
                              d.safety_status === "trusted"
                                ? "badge-pos"
                                : d.safety_status === "quarantined"
                                ? "badge-neg"
                                : "badge-brown"
                            }`}
                          >
                            {d.safety_status}
                          </span>
                        </td>
                        <td className="num">{d.count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </>
      ) : null}
    </div>
  );
}
