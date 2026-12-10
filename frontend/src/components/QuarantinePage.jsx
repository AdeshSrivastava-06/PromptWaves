import React, { useEffect, useState } from "react";
import { api } from "../api";

export default function QuarantinePage() {
  const [items, setItems] = useState([]);
  const [filterLayer, setFilterLayer] = useState("ALL");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = async () => {
    setLoading(true);
    setError("");
    try {
      const res = await api.getQuarantine();
      setItems(res.items || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const layers = ["ALL", ...Array.from(new Set(items.map((i) => i.layer).filter(Boolean)))];
  const visible = filterLayer === "ALL" ? items : items.filter((i) => i.layer === filterLayer);

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">Quarantine Log</h1>
          <p className="page-subtitle">
            Items blocked by prompt-injection, manipulation-rule, shock-corroboration, or LLM classifier layers. Excluded from retrieval and debate.
          </p>
        </div>
        <div className="page-header-actions" style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <select
            className="select"
            style={{ width: 200, maxWidth: "100%" }}
            aria-label="Filter quarantine log by detection layer"
            value={filterLayer}
            onChange={(e) => setFilterLayer(e.target.value)}
          >
            {layers.map((l) => (
              <option key={l} value={l}>
                Layer: {l}
              </option>
            ))}
          </select>
          <button type="button" className="btn btn-secondary" onClick={load}>
            Refresh
          </button>
        </div>
      </div>

      {error && <div className="alert alert-err" role="alert">{error}</div>}

      <div className="panel">
        <div className="panel-header">
          <h2 className="panel-title">Blocked Items ({visible.length})</h2>
        </div>
        {loading ? (
          <p aria-live="polite">Loading quarantine log...</p>
        ) : visible.length === 0 ? (
          <p>No quarantined items recorded.</p>
        ) : (
          <div className="table-wrap">
            <table aria-label="Quarantined items">
              <thead>
                <tr>
                  <th scope="col">Ticker</th>
                  <th scope="col">Source</th>
                  <th scope="col">Type</th>
                  <th scope="col">Title</th>
                  <th scope="col">Layer</th>
                  <th scope="col">Reason</th>
                  <th scope="col">Quarantined At</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((row) => (
                  <tr key={row.id}>
                    <td className="mono" style={{ fontWeight: 600 }}>{row.ticker}</td>
                    <td>{row.source}</td>
                    <td className="mono">{row.source_type}</td>
                    <td>{row.title || "--"}</td>
                    <td>
                      <span className="badge badge-neg">{row.layer}</span>
                    </td>
                    <td>{row.reason}</td>
                    <td className="mono">{(row.quarantined_at || "").slice(0, 19)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
