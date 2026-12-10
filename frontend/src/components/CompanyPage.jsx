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

const TICKERS = [
  { ticker: "HDFCBANK.NS", name: "HDFC Bank", sector: "Financial Services" },
  { ticker: "ICICIBANK.NS", name: "ICICI Bank", sector: "Financial Services" },
  { ticker: "SBIN.NS", name: "State Bank of India", sector: "Financial Services" },
  { ticker: "TCS.NS", name: "Tata Consultancy Services", sector: "Information Technology" },
  { ticker: "INFY.NS", name: "Infosys", sector: "Information Technology" },
  { ticker: "RELIANCE.NS", name: "Reliance Industries", sector: "Energy" },
  { ticker: "ONGC.NS", name: "Oil and Natural Gas Corporation", sector: "Energy" },
  { ticker: "HINDUNILVR.NS", name: "Hindustan Unilever", sector: "Consumer Staples" },
  { ticker: "ITC.NS", name: "ITC Limited", sector: "Consumer Staples" },
  { ticker: "MARUTI.NS", name: "Maruti Suzuki India", sector: "Automobiles" },
  { ticker: "M&M.NS", name: "Mahindra & Mahindra", sector: "Automobiles" },
  { ticker: "SUNPHARMA.NS", name: "Sun Pharmaceutical Industries", sector: "Healthcare" },
];

export default function CompanyPage({ selectedTicker, onChangeTicker }) {
  const [forecast, setForecast] = useState(null);
  const [prices, setPrices] = useState([]);
  const [lang, setLang] = useState("en");
  const [loading, setLoading] = useState(true);
  const [runningAgents, setRunningAgents] = useState(false);
  const [error, setError] = useState("");

  // Live feed form
  const [feedTitle, setFeedTitle] = useState("");
  const [feedSource, setFeedSource] = useState("Live Feed Input");
  const [feedText, setFeedText] = useState("");
  const [feedTicker, setFeedTicker] = useState("AUTO");
  const [submittingFeed, setSubmittingFeed] = useState(false);
  const [rerunTrace, setRerunTrace] = useState(null);
  const [feedPromptTicker, setFeedPromptTicker] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);

  const stopSpeech = () => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    setIsSpeaking(false);
  };

  useEffect(() => {
    return () => stopSpeech();
  }, [selectedTicker]);

  const loadCompany = async (ticker) => {
    setLoading(true);
    setError("");
    setRerunTrace(null);
    try {
      const [fcRes, prRes] = await Promise.all([
        api.getForecast(ticker),
        api.getPrices(ticker),
      ]);
      setForecast(fcRes.found ? fcRes.forecast : null);
      setPrices(prRes.series || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadCompany(selectedTicker);
  }, [selectedTicker]);

  const handleRunAgents = async () => {
    setRunningAgents(true);
    setError("");
    try {
      const res = await api.analyzeTicker(selectedTicker);
      setForecast(res);
      const prRes = await api.getPrices(selectedTicker);
      setPrices(prRes.series || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setRunningAgents(false);
    }
  };

  const handleFeedSubmit = async (e) => {
    e.preventDefault();
    if (!feedText.trim()) {
      setError("Please enter headline or document text to inject.");
      return;
    }
    setSubmittingFeed(true);
    setError("");
    setFeedPromptTicker(false);
    try {
      const addRes = await api.addFeedItem({
        ticker: feedTicker === "AUTO" ? "" : feedTicker,
        title: feedTitle || "Live Feed Item",
        source: feedSource || "Live Feed Input",
        text: feedText,
      });

      if (addRes.needs_ticker_selection) {
        setFeedPromptTicker(true);
        setSubmittingFeed(false);
        return;
      }

      const targetTicker = addRes.ticker || selectedTicker;
      if (targetTicker !== selectedTicker && TICKERS.some((t) => t.ticker === targetTicker)) {
        onChangeTicker(targetTicker);
      }

      const rerunRes = await api.rerunTicker(targetTicker, addRes.doc_id);
      setRerunTrace({ add: addRes, rerun: rerunRes });
      if (rerunRes.forecast) {
        setForecast(rerunRes.forecast);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmittingFeed(false);
    }
  };

  const handleToggleVoice = () => {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      setError("Voice readout is not supported in this browser.");
      return;
    }
    if (isSpeaking) {
      stopSpeech();
      return;
    }
    if (!forecast) return;

    window.speechSynthesis.cancel();
    const probPct = (forecast.probability * 100).toFixed(1);
    const script =
      lang === "hi"
        ? `${meta.name}. अगले 4 हफ्तों का अनुमान: ${probPct} प्रतिशत संभावना। ${
            forecast.plain_hindi_summary || ""
          } यह केवल शैक्षिक शोध है, निवेश सलाह नहीं।`
        : [
            `${meta.name}. 4-week outlook: ${forecast.direction}, with ${probPct} percent probability.`,
            `Plain language summary: ${forecast.plain_english_summary || ""}`,
            `Judge thesis: ${forecast.thesis || ""}`,
            forecast.risks?.length ? `Key risks: ${forecast.risks.join(". ")}.` : "",
            forecast.what_would_change_view?.length
              ? `What would change this view: ${forecast.what_would_change_view.join(". ")}.`
              : "",
            "Educational research only, not investment advice.",
          ]
            .filter(Boolean)
            .join(" ");

    const utter = new SpeechSynthesisUtterance(script);
    utter.lang = lang === "hi" ? "hi-IN" : "en-IN";
    utter.rate = 0.96;
    utter.pitch = 1.0;

    const voices = window.speechSynthesis.getVoices();
    const preferred =
      voices.find((v) => v.lang.toLowerCase() === utter.lang.toLowerCase()) ||
      voices.find((v) => v.lang.toLowerCase().startsWith(lang === "hi" ? "hi" : "en"));
    if (preferred) utter.voice = preferred;

    utter.onend = () => setIsSpeaking(false);
    utter.onerror = () => setIsSpeaking(false);
    setIsSpeaking(true);
    window.speechSynthesis.speak(utter);
  };

  const meta = TICKERS.find((t) => t.ticker === selectedTicker) || TICKERS[0];
  const isOut = forecast?.direction === "Outperform Nifty 50";
  const debate = forecast?.debate || {};
  const stances = debate.stances || {};
  const citStats = debate.citation_stats || {};
  const claims = forecast?.cited_claims || [];
  const statValues = Object.values(citStats);
  const totalProposed = statValues.length > 0
    ? statValues.reduce((acc, s) => acc + (s?.total || 0), 0)
    : claims.length;
  const totalPassed = statValues.length > 0
    ? statValues.reduce((acc, s) => acc + (s?.passed || 0), 0)
    : claims.length;
  const totalDropped = statValues.length > 0
    ? statValues.reduce((acc, s) => acc + (s?.dropped || 0), 0)
    : Math.max(0, totalProposed - totalPassed);
  const firstPrice = prices[0];
  const lastPrice = prices[prices.length - 1];
  const priceChartLabel =
    firstPrice && lastPrice
      ? `${selectedTicker} versus Nifty 50 rebased price chart from ${firstPrice.date} to ${lastPrice.date}. ${selectedTicker} moved from ${firstPrice.stock_rebased} to ${lastPrice.stock_rebased}; Nifty 50 moved from ${firstPrice.nifty_rebased} to ${lastPrice.nifty_rebased}.`
      : `${selectedTicker} versus Nifty 50 rebased price chart.`;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">
            {meta.ticker} — {meta.name}
          </h1>
          <p className="page-subtitle">
            Sector: {meta.sector} | Multi-agent Bull, Bear, Risk debate and bounded Judge synthesis.
          </p>
        </div>
        <div className="page-header-actions" style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <select
            id="company-selector"
            aria-label="Select company"
            className="select"
            style={{ width: 250, maxWidth: "100%" }}
            value={selectedTicker}
            onChange={(e) => onChangeTicker(e.target.value)}
          >
            {TICKERS.map((t) => (
              <option key={t.ticker} value={t.ticker}>
                {t.ticker} — {t.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn btn-brown"
            onClick={handleRunAgents}
            disabled={runningAgents || loading}
          >
            {runningAgents ? "Running Debate & Judge AI..." : "Run Bull / Bear / Risk & Judge AI"}
          </button>
        </div>
      </div>

      {error && <div id="company-error" className="alert alert-err" role="alert">{error}</div>}

      {loading ? (
        <p aria-live="polite">Loading company research...</p>
      ) : !forecast ? (
        <div className="panel">
          <p>
            No saved forecast for <strong>{selectedTicker}</strong> yet. Click{" "}
            <strong>Run Bull / Bear / Risk &amp; Judge AI</strong> above to generate a live sourced forecast.
          </p>
        </div>
      ) : (
        <>
          <div className="kpi-grid">
            <div className="kpi-card">
              <div className="kpi-label">4-Week Direction</div>
              <div className="kpi-value" style={{ fontSize: 16 }}>
                <span className={`badge ${isOut ? "badge-pos" : "badge-neg"}`}>
                  {forecast.direction}
                </span>
              </div>
              <div className="kpi-note">Horizon: {forecast.horizon}</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Final Probability</div>
              <div className="kpi-value">{(forecast.probability * 100).toFixed(1)}%</div>
              <div className="kpi-note">Clipped to [5%, 95%]</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Quant Base / Judge Adj</div>
              <div className="kpi-value">
                {(forecast.base_probability * 100).toFixed(1)}% /{" "}
                {forecast.adjustment >= 0 ? "+" : ""}
                {(forecast.adjustment * 100).toFixed(1)}pp
              </div>
              <div className="kpi-note">Bounded +/- 10.0pp</div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Citation Pass Rate</div>
              <div className="kpi-value">
                {totalProposed > 0
                  ? `${((debate.overall_citation_pass_rate ?? (totalPassed / totalProposed)) * 100).toFixed(0)}%`
                  : "--"}
              </div>
              <div className="kpi-note">
                {totalProposed > 0
                  ? `Verified claims: ${totalPassed} of ${totalProposed} proposed (${totalDropped} dropped)`
                  : "No verifiable claims (no usable evidence)"}
              </div>
            </div>
          </div>

          <div className="alert" style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
            <span>
              Price as of <strong className="mono">{forecast.data_timestamp || "N/A"}</strong>, source: Yahoo Finance, may be delayed.
              {forecast.latest_close != null && (
                <> Last close: <strong className="mono">{forecast.latest_close} INR</strong>.</>
              )}
            </span>
            <span className="mono" style={{ fontSize: 12, color: "var(--ink-muted)" }}>
              As of {(forecast.as_of || "").slice(0, 19)} UTC
              {forecast.freshness?.used_fallback ? " (SNAPSHOT FALLBACK)" : ""}
            </span>
          </div>

          <div className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Plain-Language Summary (First-Time Investor)</h2>
              <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                <button
                  type="button"
                  className={`btn ${isSpeaking ? "btn-brown" : "btn-secondary"}`}
                  style={{ padding: "4px 10px", fontSize: 12 }}
                  aria-pressed={isSpeaking}
                  onClick={handleToggleVoice}
                  title="Listen to Judge summary and thesis"
                >
                  <svg
                    width="13"
                    height="13"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    aria-hidden="true"
                  >
                    <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
                    {isSpeaking ? (
                      <line x1="23" y1="9" x2="17" y2="15" />
                    ) : (
                      <>
                        <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
                        <path d="M19.07 4.93a10 10 0 0 1 0 14.14" />
                      </>
                    )}
                  </svg>
                  {isSpeaking ? "Stop Voice" : "Listen to Judge Brief"}
                </button>
                <button
                  type="button"
                  className={`btn ${lang === "en" ? "btn-brown" : "btn-secondary"}`}
                  style={{ padding: "4px 10px", fontSize: 12 }}
                  aria-pressed={lang === "en"}
                  onClick={() => {
                    stopSpeech();
                    setLang("en");
                  }}
                >
                  English
                </button>
                <button
                  type="button"
                  className={`btn ${lang === "hi" ? "btn-brown" : "btn-secondary"}`}
                  style={{ padding: "4px 10px", fontSize: 12 }}
                  aria-pressed={lang === "hi"}
                  onClick={() => {
                    stopSpeech();
                    setLang("hi");
                  }}
                >
                  Hindi
                </button>
              </div>
            </div>
            <p lang={lang === "hi" ? "hi" : "en"} style={{ margin: 0, fontSize: 14.5 }}>
              {lang === "hi"
                ? forecast.plain_hindi_summary || "Hindi summary unavailable."
                : forecast.plain_english_summary || "Summary unavailable."}
            </p>
          </div>

          <div className="two-col">
            <div className="panel">
              <div className="panel-header">
                <h2 className="panel-title">Judge Thesis &amp; Invalidation</h2>
              </div>
              <p style={{ marginTop: 0 }}>{forecast.thesis}</p>
              <div className="two-col" style={{ gap: 12 }}>
                <div>
                  <h3 className="kpi-label" style={{ margin: 0 }}>Key Risks</h3>
                  <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                    {(forecast.risks || []).map((r, i) => (
                      <li key={i}>{r}</li>
                    ))}
                  </ul>
                </div>
                <div>
                  <h3 className="kpi-label" style={{ margin: 0 }}>What Would Change View</h3>
                  <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                    {(forecast.what_would_change_view || []).map((w, i) => (
                      <li key={i}>{w}</li>
                    ))}
                  </ul>
                </div>
              </div>
            </div>

            <div className="panel">
              <div className="panel-header">
                <h2 className="panel-title">{selectedTicker} vs Nifty 50 (Rebased = 100)</h2>
              </div>
              {prices.length > 0 ? (
                <>
                  <div role="img" aria-label={priceChartLabel} style={{ width: "100%", height: 250 }}>
                    <ResponsiveContainer>
                      <LineChart data={prices}>
                        <CartesianGrid stroke="#e6dfd7" strokeDasharray="3 3" />
                        <XAxis dataKey="date" tick={{ fontSize: 11 }} minTickGap={45} />
                        <YAxis tick={{ fontSize: 11 }} domain={["auto", "auto"]} />
                        <Tooltip />
                        <Line type="monotone" dataKey="stock_rebased" name={selectedTicker} stroke="#6b4423" strokeWidth={2} dot={false} />
                        <Line type="monotone" dataKey="nifty_rebased" name="Nifty 50" stroke="#141210" strokeWidth={1.5} dot={false} />
                      </LineChart>
                    </ResponsiveContainer>
                  </div>
                  <p className="sr-only">{priceChartLabel}</p>
                </>
              ) : (
                <p>No price data from sources.</p>
              )}
            </div>
          </div>

          <div className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Agent Debate Stances (Bull / Bear / Risk)</h2>
            </div>
            <div className="three-col">
              {["Bull", "Bear", "Risk"].map((role) => {
                const st = citStats[role] || {};
                return (
                  <div
                    key={role}
                    style={{
                      border: "1px solid var(--border)",
                      padding: 12,
                      background: "var(--bg)",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                      <strong>{role} Analyst</strong>
                      <span className="mono" style={{ fontSize: 11, color: "var(--ink-muted)" }}>
                        Pass: {st.passed || 0} / Drop: {st.dropped || 0}
                      </span>
                    </div>
                    <p style={{ margin: 0, fontSize: 13 }}>{stances[role] || "No stance recorded."}</p>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Verified Cited Evidence ({claims.length})</h2>
            </div>
            {claims.length === 0 ? (
              <p>No verified cited claims from sources (quant baseline only or API keys not yet used).</p>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                {claims.map((cl, idx) => (
                  <div key={`${cl.doc_id}-${idx}`} style={{ borderBottom: "1px solid var(--border)", paddingBottom: 10 }}>
                    <div style={{ fontWeight: 600 }}>{cl.claim}</div>
                    <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 2 }}>
                      Source:{" "}
                      {cl.url ? (
                        <a href={cl.url} target="_blank" rel="noreferrer">
                          {cl.source || "Document"}
                        </a>
                      ) : (
                        cl.source || "Document"
                      )}{" "}
                      | <span className="mono">doc_id={cl.doc_id}</span> | published{" "}
                      <span className="mono">{(cl.published_at || "N/A").slice(0, 10)}</span>
                    </div>
                    <div className="quote-box">"{cl.quote}"</div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}

      <div className="panel">
        <div className="panel-header">
          <h2 className="panel-title">Add Item to Live Feed &amp; Re-run</h2>
          <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>
            Runs prompt-injection scan, manipulation rules, shock corroboration, and company re-analysis
          </span>
        </div>
        <form onSubmit={handleFeedSubmit}>
          <div className="three-col">
            <div className="field">
              <label htmlFor="feed-title">Headline / Title</label>
              <input
                id="feed-title"
                className="input"
                value={feedTitle}
                onChange={(e) => setFeedTitle(e.target.value)}
                placeholder="e.g. Q3 margin update or unverified rumour"
              />
            </div>
            <div className="field">
              <label htmlFor="feed-source">Source Name</label>
              <input
                id="feed-source"
                className="input"
                value={feedSource}
                onChange={(e) => setFeedSource(e.target.value)}
                placeholder="Judge Live Input"
              />
            </div>
            <div className="field">
              <label htmlFor="feed-ticker">Affected Company</label>
              <select
                id="feed-ticker"
                className="select"
                aria-describedby={feedPromptTicker ? "feed-ticker-error" : undefined}
                value={feedTicker}
                onChange={(e) => setFeedTicker(e.target.value)}
              >
                <option value="AUTO">Auto-detect from text</option>
                {TICKERS.map((t) => (
                  <option key={t.ticker} value={t.ticker}>
                    {t.ticker} — {t.name}
                  </option>
                ))}
              </select>
            </div>
          </div>
          {feedPromptTicker && (
            <div id="feed-ticker-error" className="alert alert-err" role="alert">
              No company name was detected in the item text. Please choose an Affected Company above and submit again.
            </div>
          )}
          <div className="field">
            <label htmlFor="feed-text">Article / Post / Document Text</label>
            <textarea
              id="feed-text"
              className="textarea"
              rows={4}
              aria-required="true"
              aria-describedby={error ? "company-error" : undefined}
              value={feedText}
              onChange={(e) => setFeedText(e.target.value)}
              placeholder="Paste any news headline, social post, or injection/manipulation test..."
            />
          </div>
          <button className="btn btn-brown" type="submit" disabled={submittingFeed}>
            {submittingFeed ? "Scanning, Verifying & Re-running..." : "Scan, Verify & Re-run Company"}
          </button>
        </form>

        {rerunTrace && (
          <div className="trace-box" aria-live="polite">
            <div className="kpi-label" style={{ color: "var(--brown-dark)", marginBottom: 8 }}>
              Live Re-run Step Trace ({rerunTrace.rerun.ticker})
            </div>
            <ol style={{ margin: 0, paddingLeft: 20 }}>
              <li>
                <strong>Safety Verdict</strong>:{" "}
                <span
                  className={`badge ${
                    rerunTrace.add.safety_verdict?.status === "trusted" ? "badge-pos" : "badge-neg"
                  }`}
                >
                  {rerunTrace.add.safety_verdict?.status}
                </span>{" "}
                (layer: <span className="mono">{rerunTrace.add.safety_verdict?.layer}</span>) —{" "}
                {rerunTrace.add.safety_verdict?.reason}
              </li>
              <li>
                <strong>Evidence Used</strong>: {rerunTrace.rerun.evidence_used_count} verified cited claims
              </li>
              <li>
                <strong>Forecast Change</strong>:{" "}
                {rerunTrace.rerun.previous_probability != null
                  ? `${(rerunTrace.rerun.previous_probability * 100).toFixed(1)}% -> ${(rerunTrace.rerun.new_probability * 100).toFixed(1)}% (${rerunTrace.rerun.delta >= 0 ? "+" : ""}${(rerunTrace.rerun.delta * 100).toFixed(1)} pp)`
                  : `${(rerunTrace.rerun.new_probability * 100).toFixed(1)}%`}
              </li>
              <li>
                <strong>Why</strong>: {rerunTrace.rerun.what_changed_and_why}
              </li>
            </ol>
          </div>
        )}
      </div>
    </div>
  );
}
