const API_BASE =
  import.meta.env.VITE_API_BASE ||
  (import.meta.env.DEV ? "/api" : "");

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      detail = err.detail || JSON.stringify(err);
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return res.json();
}

export const api = {
  health: () => request("/health"),
  llmHealth: () => request("/health/llm"),
  overview: () => request("/overview"),
  status: () => request("/status"),
  getForecast: (ticker) => request(`/forecasts/${encodeURIComponent(ticker)}`),
  analyzeTicker: (ticker) =>
    request(`/analyze/${encodeURIComponent(ticker)}`, { method: "POST" }),
  getPrices: (ticker) => request(`/prices/${encodeURIComponent(ticker)}`),
  getPortfolio: () => request("/portfolio"),
  getQuarantine: () => request("/quarantine"),
  addFeedItem: (payload) =>
    request("/feed/add", { method: "POST", body: JSON.stringify(payload) }),
  rerunTicker: (ticker, docId) =>
    request(`/rerun/${encodeURIComponent(ticker)}`, {
      method: "POST",
      body: JSON.stringify({ doc_id: docId || null }),
    }),
  refreshAll: () => request("/refresh", { method: "POST" }),
};
