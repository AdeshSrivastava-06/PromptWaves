# Promptwaves Hackathon Project Plan

## Goal
Build an autonomous, sourced, manipulation-resistant multi-agent AI research desk for Indian NSE stocks aimed at first-time retail investors. Every claim must be backed by a real fetched document and exact quoted passage, forecasts must be reproducible and calibrated against the Nifty 50 (`^NSEI`), and all output must stay within educational paper-trading guardrails.

## Architecture Overview
1. **Data Layer (`data/`)**: Real, live-capable ingestion into SQLite (`data/research.db`) and local ChromaDB (`data/chroma/`).
2. **LLM & Retrieval Layer (`core/`)**: Unified LLM client (Groq `llama-3.1-8b-instant` for bulk/debate, `llama-3.3-70b-versatile` for judge/explainer, Gemini free tier fallback, SQLite prompt/response cache, rate-limit backoff) + local `BAAI/bge-small-en-v1.5` embeddings + deterministic plain-Python citation verifier.
3. **Manipulation Resistance (`safety/`)**: Multi-layer defense (source trust hierarchy, rule-based hype/duplication checks, prompt injection scanner/quarantine, small-LLM classifier, and shock corroboration gate).
4. **Forecasting & Debate (`agents/`, `quant/`)**: Plain-Python walk-forward logistic regression base model + Bull/Bear/Risk debate agents + Judge bounded adjustment (`+/- 10` percentage points) + walk-forward calibration (Platt/shrinkage) + Brier score evaluation.
5. **Paper Portfolio (`portfolio/`)**: Plain-Python portfolio construction with position (`<= 20%`), sector (`<= 40%`), cash buffer, and max-drawdown limits, plus historical backtest (Sharpe, max drawdown) and stress tests.
6. **API & UI (`api/`, `app/`)**: FastAPI backend (`/analyze/{ticker}`, `/portfolio`, `/feed/add`, `/rerun/{ticker}`, `/health`, `/status`) and a clean, table-first Streamlit research terminal with English/Hindi plain-language explainers, live feed injection/re-run trace, and data-status/quarantine views.
7. **Tests, Deployment & Docs (`tests/`, `scripts/`, `Dockerfile`, `DEPLOY.md`, `README.md`)**: Unit, integration, end-to-end, and public Hugging Face `deepset/prompt-injections` benchmark tests; containerized deployment with bundled fallback snapshot.

## Stock Universe (12 Liquid Nifty 50 Stocks Across 6 Sectors)
1. **Financial Services**: `HDFCBANK.NS`, `ICICIBANK.NS`, `SBIN.NS`
2. **Information Technology**: `TCS.NS`, `INFY.NS`
3. **Energy & Petrochemicals**: `RELIANCE.NS`, `ONGC.NS`
4. **Consumer Staples (FMCG)**: `HINDUNILVR.NS`, `ITC.NS`
5. **Automobiles**: `MARUTI.NS`, `M&M.NS`
6. **Healthcare / Telecom**: `SUNPHARMA.NS` (or `BHARTIARTL.NS` — will verify live data completeness during Phase 1 and drop/replace any ticker with insufficient data).
Benchmark: `^NSEI` (Nifty 50 Index).

## Build Phases (in order)

### Phase 1: Real & Live Data Pipeline
- Implement SQLite schema (`documents`, `prices`, `quarantine`, `forecasts`, `llm_cache`, `source_status`) with `doc_id`, `ticker`, `source`, `source_type`, `url`, `published_at`, `fetched_at`, `content_hash`, `text`.
- Implement `python -m data.build` and `python -m data.refresh` with polite headers, rate-limit delays, and content-hash deduplication:
  - Prices & index (`yfinance`, >= 2 years daily OHLCV).
  - Fundamentals (`yfinance` financials/info converted to text documents).
  - Filings, results & transcripts (NSE/BSE public corporate announcements + PDF text extraction via `pypdf`/`pdfplumber`, falling back to company IR pages if blocked).
  - News RSS (Economic Times, Moneycontrol, Business Standard, Mint, Google News RSS per company).
  - Macro (RBI press releases/MPC statements, MoSPI/RBI inflation, SEBI circulars).
  - Social (public Reddit RSS for `r/IndianStreetBets`, `r/IndiaInvestments`, skipped if unavailable).
- Implement live-on-request freshness checks (prices > 15 min, news > 30 min) and 30-minute background refresh, plus bundled snapshot fallback with explicit timestamp labeling.

### Phase 2: Retrieval & Citations
- Chunk documents, embed locally with `sentence-transformers` (`BAAI/bge-small-en-v1.5`), and index in ChromaDB with `doc_id`, `ticker`, `source_type`, `published_at`.
- Enforce strict time-travel filtering (`published_at <= as_of`).
- Enforce structured JSON claims (`{claim, doc_id, quote}`) and build a plain-Python citation verifier: normalized substring/minimal-fuzzy quote match in `doc_id` + every number in `claim` must appear in `quote`. Drop failed claims and track overall & per-agent pass rates.

### Phase 3: Manipulation Resistance
- Implement 5-layer `safety/` pipeline:
  1. Source trust scoring (Official Exchange/RBI/SEBI > Financial Press > Social/User Feed).
  2. Rule checks (guaranteed-return phrases, urgency/hype, pump patterns, near-duplicate coordination via hashing/cosine similarity, low-trust/new sources).
  3. Prompt injection & hidden-content scan (instruction overrides, role-play, zero-width/invisible chars, hidden HTML, base64/encoded payloads) on all ingested docs and live `/feed/add` items.
  4. Small-LLM classifier (`llama-3.1-8b-instant`, temp 0) labeling `real`, `unverified`, or `manipulative` with a one-line reason.
  5. Shock corroboration gate (fraud/raid/resignation/default/rate-change claims require official or >= 2 independent trusted outlets + price/volume consistency).
- Quarantine rejected/unverified items in SQLite `quarantine` table so they never reach debate agents.
- Benchmark injection detector against `deepset/prompt-injections` in `tests/` (never loaded into app DB).

### Phase 4: Debate, Judge & Forecast
- Build plain-Python walk-forward logistic regression base model on momentum, volatility, relative strength vs `^NSEI`, and volume trend (target: 4-week outperformance vs `^NSEI`).
- Run Bull, Bear, and Risk agents on retrieved, non-quarantined, verified passages; run Judge (`llama-3.3-70b-versatile`) to produce thesis, risks, invalidation triggers, and bounded adjustment (`[-0.10, +0.10]`), clipped to `[0.05, 0.95]`.
- Calibrate probabilities via walk-forward backtest and report Brier score vs 0.50 naive baseline.
- Persist forecasts to SQLite and export `outputs/forecasts.csv`.
- **Milestone**: Commit Phases 1-4 + draft `README.md` (Round 1 checkpoint).

### Phase 5: Paper Portfolio
- Plain-Python portfolio optimizer/allocator: max 20% per stock, max 40% per sector, cash buffer, max-drawdown rule, sizing from probability edge and volatility.
- Backtest on real historical prices (Sharpe ratio, max drawdown) and run stress tests (market -10%, sector -15%, real historical drawdown replay).
- Export `outputs/portfolio.csv` and `outputs/stress_report.md`.

### Phase 6: API, Live Re-run & Frontend
- Build FastAPI service (`/analyze/{ticker}`, `/portfolio`, `/feed/add`, `/rerun/{ticker}`, `/health`, `/status`).
- Build plain, table-first Streamlit research terminal (`.streamlit/config.toml` neutral palette, no emojis/gradients/hype, Plotly charts, inline citations, English/Hindi plain-language toggle, risk footer on every page, live `/feed/add` + `/rerun` step trace).
- Visually inspect screenshots of every page and fix layout issues.

### Phase 7: Quality, Deployment & Docs
- Complete test suite (`tests/`), `python -m scripts.demo`, `Dockerfile`, `docker-compose.yml`, free-host deploy config, `DEPLOY.md`, and final `README.md`.
