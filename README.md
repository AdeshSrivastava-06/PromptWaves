# SignalDesk

An autonomous, sourced, and manipulation-resistant multi-agent AI research desk for liquid Indian (NSE) Nifty 50 stocks, designed for first-time retail investors. SignalDesk was built for the promptwaves hackathon by jsmyn.labs.

> **Disclosure on Live Market Data & AI Assistance**: The hackathon organisers confirmed that live public market data may be used. This repository was built with assistance from an AI coding assistant. All market prices, corporate filings, news, and macro releases are fetched strictly from real public sources — zero synthetic, mock, or placeholder data is used anywhere.

> **Disclaimer**: Educational research only. Not investment advice. Paper trading only. No guaranteed or promised returns. Free exchange and Yahoo Finance data may be delayed.

---

## Architecture

```mermaid
flowchart TD
    S[Public Sources: yfinance, NSE/BSE/IR, RSS, RBI/SEBI] --> DB[(SQLite: documents, prices, forecasts, quarantine)]
    DB --> SAF[5-Layer Safety & Manipulation Filter]
    SAF -->|Quarantined| Q[(Quarantine Table)]
    SAF -->|Trusted| RET[BGE-small Local Embeddings + ChromaDB]
    DB --> QUANT[Plain-Python Walk-Forward Quant Model]
    RET -->|Passages published <= as_of| DEB[Bull / Bear / Risk Agents - Groq small model]
    DEB --> VER[Plain-Python Citation & Numeric Verifier]
    VER -->|Verified Claims Only| JDG[Judge Agent - Groq large model, +/-10pp Bounded Adj]
    QUANT --> JDG
    JDG --> FC[Calibrated 4-Week Forecast + EN/HI Explainer]
    FC --> PORT[Plain-Python Paper Portfolio & Stress Tests]
    FC --> API[FastAPI + React Research Terminal]
    LIVE[Live Judge Feed Input] --> SAF
```

---

## Project Structure
- `agents/` — Bull, Bear, Risk debate and bounded Judge synthesis (`debate.py`)
- `api/` — FastAPI server and UI/health endpoints (`main.py`)
- `core/` — Config, model catalog, SQLite helpers, LLM client, ChromaDB retrieval, citation verifier
- `data/` — Live/incremental fetchers (`yfinance`, NSE/BSE/IR, news RSS, RBI/SEBI macro, Reddit RSS) and snapshot fallback
- `docs/` — Accessibility audit report (`ACCESSIBILITY.md`)
- `frontend/` — React + Vite + Recharts research terminal (`src/`, `scripts/`, `eslint.config.js`)
- `outputs/` — Generated forecast, portfolio, stress, and model-comparison artifacts
- `portfolio/` — Paper portfolio sizing, backtest, and stress tests (`engine.py`)
- `quant/` — Walk-forward quantitative model (`model.py`), wider Nifty 50 loader (`training_data.py`), and stacking experiment (`stack_model.py`)
- `safety/` — Prompt-injection scanner, manipulation rules, and shock-verification pipeline
- `scripts/` — End-to-end demo runner (`demo.py`)
- `tests/` — Unit, integration, characterization, leakage, fallback, and injection-benchmark tests

---

## Universe (12 Liquid Nifty 50 Stocks Across 6 Sectors)
Selected for high liquidity, broad retail coverage, and sector diversification against the Nifty 50 (`^NSEI`) benchmark:
- **Financial Services**: `HDFCBANK.NS`, `ICICIBANK.NS`, `SBIN.NS`
- **Information Technology**: `TCS.NS`, `INFY.NS`
- **Energy**: `RELIANCE.NS`, `ONGC.NS`
- **Consumer Staples**: `HINDUNILVR.NS`, `ITC.NS`
- **Automobiles**: `MARUTI.NS`, `M&M.NS`
- **Healthcare**: `SUNPHARMA.NS`

---

## Real Data Sources & Verified Status
All data is stored in SQLite (`data/research.db`) with `doc_id`, `ticker`, `source`, `source_type`, `url`, `published_at`, `fetched_at`, `content_hash`, and `text`. A fallback snapshot is bundled at `data/snapshot/research.db`.

| Source | Method | Verified Output | Notes |
| --- | --- | --- | --- |
| **Prices & Index** | `yfinance` (3y daily OHLCV) | 9,619 rows (740/stock, 739 `^NSEI`) | Free Yahoo Finance feed; may be delayed |
| **Fundamentals** | `yfinance` profile & financial statements | 60 text documents (5/stock) | Converted to structured text with `doc_id`s |
| **Corporate Filings** | NSE Corporate Announcements API (+ BSE & IR fallbacks) | 39 filings across all 12 tickers | Attached PDFs extracted via `pypdf`/`pdfplumber` |
| **Financial News** | Economic Times, Mint, Google News RSS | 116 articles | Moneycontrol & Business Standard RSS failed HTTP and were logged |
| **Macro & Policy** | RBI Press Releases/Notifications RSS, SEBI RSS, CPI/MoSPI RSS | 44 documents (initial); `warning` on latest refresh | Official RBI/SEBI releases tagged `trust_score=0.95`; latest refresh logged `warning` |
| **Social Sentiment** | Reddit RSS (`r/IndianStreetBets`, `r/IndiaInvestments`) | 0 documents (no data) | Returned no data (rate-limited/unavailable) and logged as `skipped` in `source_status` |

Live freshness rules: on `/analyze/{ticker}` or `/rerun/{ticker}`, prices older than 15 minutes or news older than 30 minutes trigger a live refresh before analysis, alongside a 30-minute background refresh loop.

---

## Models & Providers (Free Tier)
- **Bull / Bear / Risk Agents**: Groq `openai/gpt-oss-20b` (temperature `0.0`)
- **Judge**: Groq `openai/gpt-oss-120b` (temperature `0.0`)
- **Gemini Fallback**: `gemini-3.1-flash-lite` (small) and `gemini-3.8-flash` (large), selected from the live model list returned for the configured Gemini key on 2026-12-10.
- **Model selection**: `core/model_config.json` is the single source of model IDs and replacement priorities. At API startup the client checks each key's live model catalog, switches unavailable configured IDs to an available replacement, and logs the selected IDs. Groq's model endpoint was intermittently blocked during the setup check; its configured defaults are the current Groq recommended replacements (`openai/gpt-oss-20b` and `openai/gpt-oss-120b`) and are validated again at runtime.
- **Local Embeddings**: `BAAI/bge-small-en-v1.5` via `sentence-transformers` + `ChromaDB`
- **LLM Client (`core/llm_client.py`)**: Groq primary with Gemini fallback and reverse fallback when Gemini is explicitly preferred, retry with backoff for 404/429/503, empty output and invalid JSON, token-aware throttling, Pydantic JSON validation, persistent SQLite response cache, provider call logging (`llm_logs`), and `/health/llm` status reporting.

---

## Evaluation & Measured Results

1. **Forecast Calibration (`quant/model.py` & `quant/stack_model.py`)**:
   - **Live Model (`quant/model.py`)**: Walk-forward regularised logistic regression on momentum (`5d`, `20d`, `60d`), `20d` volatility, relative strength vs `^NSEI`, and volume ratio, with a strict 20-day purge gap.
   - Walk-forward Brier score (`n=1,056`): **0.2520** (raw) -> **0.2499** (calibrated, shrinkage `alpha=0.30`) vs **0.2500** naive `0.50` baseline.
   - **Wider-Universe Stacking Experiment (`quant/stack_model.py`, `outputs/model_report.md`)**: Trained on 49 Nifty 50 stocks (6y daily `yfinance` history in `quant_training_prices`; `TATAMOTORS.NS` dropped with 0 rows) using 22 causal + cross-sectional rank features, purged walk-forward splits (`20d` embargo), OOF Logistic Regression stacking (`LR + RF + HistGB`), and Platt calibration. Evaluated on the final untouched period (`2026-01-13` to `2026-11-11`, `n=2,434` on the 12 app stocks):
     - Naive 50% Baseline: Brier **0.2500**, Log Loss **0.6931**, AUC **0.5000**
     - Base-Rate Constant (`p=0.4486`) / Always-Underperform: Hit Rate **55.14%**, Brier **0.2474**, Log Loss **0.6879**
     - Existing 7-feat LogReg: Hit Rate **51.11%**, Brier **0.2497**, Log Loss **0.6925**, AUC **0.5563**
     - New Purged Stack (Platt): Brier **0.2506**, Log Loss **0.6943**, AUC **0.5224** (All 49 stocks `n=9,936`: Brier **0.2501**, Log Loss **0.6932**, AUC **0.5006**)
     - **Honest conclusion**: Neither model beats the base-rate constant (`Brier=0.2474`, `Log Loss=0.6879`) or always-underperform (`55.14%` hit rate) on the untouched period; the model has no proven edge over the base rate, and the live app retains the simpler existing 7-feature Logistic Regression model.
2. **Citation Faithfulness (`core/verifier.py`)**:
   - Plain-Python verifier checks normalized substring/minimal-fuzzy quote match in `doc_id` and verifies every number in the claim appears in the quote. Failed claims are dropped.
   - Unit tests and demo pipeline pass at **100%** citation verification enforcement.
3. **Manipulation Resistance (`safety/`)**:
   - 5 layers: source trust hierarchy, hype/guaranteed-return/near-duplicate rules, prompt injection & hidden-payload scanner, small-LLM classifier, and shock corroboration gate (official source or >=2 trusted outlets + price/volume confirmation).
   - Over real fetched documents (`n=128` pending processed in demo): **123 trusted**, **5 quarantined** (`prompt_injection` layer caught invisible/hidden formatting in scraped web articles).
   - External benchmark (`deepset/prompt-injections` test split, `tests/test_injection_benchmark.py`, never loaded into app DB): **Precision = 1.000**, **Recall = 0.800** (`TP=48, FP=0, FN=12, TN=56`).
4. **Paper Portfolio (`portfolio/engine.py`)**:
   - Constraints: max `20%` per stock, max `40%` per sector, `>=10%` cash buffer, `12%` max-drawdown exposure-halving rule.
   - Real-price walk-forward backtest: **Sharpe = 0.043**, **Max Drawdown = -20.19%**, **Cash Buffer = 44.51%**.
   - Stress tests (`outputs/stress_report.md`): Market `-10%` -> **-8.34%**, Worst Sector (`Energy`) `-15%` -> **-5.61%**, Historical Drawdown Replay (`2026-02-26` to `2026-03-30`) -> Portfolio **-7.58%** vs Nifty 50 **-12.41%**.
5. **Explainability & UX (`frontend/`)**:
   - React research terminal with overview, company analysis, portfolio, quarantine, and system status pages. It includes source links, claim quotes, live feed controls, analysis traces, and an **English / Hindi** summary toggle.

---

## How to Run

1. **Configure API keys**:
   ```bash
   cp .env.example .env
   # Set GROQ_API_KEY and GEMINI_API_KEY in .env
   ```
2. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   cd frontend && npm ci && cd ..
   ```
3. **Build or refresh real data**:
   ```bash
   python -m data.build      # Full initial build + snapshot
   python -m data.refresh    # Incremental refresh
   ```
4. **Run end-to-end demo & export CSVs**:
   ```bash
   python -m scripts.demo
   ```
5. **Run API & React UI**:
   ```bash
   # Production / single-server mode (serves React dist + FastAPI on port 8000):
   cd frontend && npm run build && cd ..
   uvicorn api.main:app --host 0.0.0.0 --port 8000

   # Or run Vite dev server (port 5173) alongside FastAPI (port 8000):
   cd frontend && npm run dev
   ```
6. **Run tests**:
   ```bash
   python -m pytest -s -v tests/
   ```

## Accessibility
The React frontend (`frontend/`) is audited with `eslint-plugin-jsx-a11y`, Playwright + `@axe-core/playwright`, and Lighthouse:
- **ESLint (`npm run lint`)**: `0` errors, `0` warnings.
- **axe-core (`npm run a11y`)**: `0` violations across all 5 pages (Overview, Company Research, Paper Portfolio, Quarantine, Data Status), plus automated keyboard-only Tab and live-feed form checks.
- **Lighthouse Accessibility (`npm run lighthouse`)**: `100/100` on `/`.
See [docs/ACCESSIBILITY.md](docs/ACCESSIBILITY.md) for the full before/after report.

See [DEPLOY.md](DEPLOY.md) for Docker, Render, and Hugging Face Spaces instructions.
