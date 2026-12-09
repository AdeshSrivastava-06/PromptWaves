"""Central configuration for Promptwaves NSE Research Desk."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

DATA_DIR = ROOT_DIR / "data"
DB_PATH = Path(os.getenv("PROMPTWAVES_DB_PATH", str(DATA_DIR / "research.db")))
CHROMA_DIR = Path(os.getenv("PROMPTWAVES_CHROMA_DIR", str(DATA_DIR / "chroma")))
SNAPSHOT_DIR = DATA_DIR / "snapshot"
OUTPUTS_DIR = ROOT_DIR / "outputs"

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

# Models (verified against official provider docs)
GROQ_SMALL_MODEL = "llama-3.1-8b-instant"
GROQ_LARGE_MODEL = "llama-3.3-70b-versatile"
GEMINI_SMALL_MODEL = "gemini-3.5-flash-lite"
GEMINI_LARGE_MODEL = "gemini-3.6-flash"
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"

# Universe: 12 liquid Nifty 50 stocks across 6 sectors
BENCHMARK_TICKER = "^NSEI"
BENCHMARK_NAME = "Nifty 50"

UNIVERSE: dict[str, dict] = {
    "HDFCBANK.NS": {
        "name": "HDFC Bank",
        "nse_symbol": "HDFCBANK",
        "bse_code": "500180",
        "sector": "Financial Services",
        "aliases": ["HDFC Bank", "HDFCBANK"],
        "ir_url": "https://www.hdfcbank.com/personal/about-us/investor-relations",
    },
    "ICICIBANK.NS": {
        "name": "ICICI Bank",
        "nse_symbol": "ICICIBANK",
        "bse_code": "532174",
        "sector": "Financial Services",
        "aliases": ["ICICI Bank", "ICICIBANK"],
        "ir_url": "https://www.icicibank.com/about-us/invest-relations",
    },
    "SBIN.NS": {
        "name": "State Bank of India",
        "nse_symbol": "SBIN",
        "bse_code": "500112",
        "sector": "Financial Services",
        "aliases": ["SBI", "State Bank of India", "SBIN"],
        "ir_url": "https://sbi.co.in/web/investor-relations/investor-relations",
    },
    "TCS.NS": {
        "name": "Tata Consultancy Services",
        "nse_symbol": "TCS",
        "bse_code": "532540",
        "sector": "Information Technology",
        "aliases": ["TCS", "Tata Consultancy Services"],
        "ir_url": "https://www.tcs.com/investor-relations",
    },
    "INFY.NS": {
        "name": "Infosys",
        "nse_symbol": "INFY",
        "bse_code": "500209",
        "sector": "Information Technology",
        "aliases": ["Infosys", "INFY"],
        "ir_url": "https://www.infosys.com/investors.html",
    },
    "RELIANCE.NS": {
        "name": "Reliance Industries",
        "nse_symbol": "RELIANCE",
        "bse_code": "500325",
        "sector": "Energy",
        "aliases": ["Reliance Industries", "Reliance", "RELIANCE", "RIL"],
        "ir_url": "https://www.ril.com/investors/financial-reporting",
    },
    "ONGC.NS": {
        "name": "Oil and Natural Gas Corporation",
        "nse_symbol": "ONGC",
        "bse_code": "500312",
        "sector": "Energy",
        "aliases": ["ONGC", "Oil and Natural Gas Corporation"],
        "ir_url": "https://ongcindia.com/web/eng/investors",
    },
    "HINDUNILVR.NS": {
        "name": "Hindustan Unilever",
        "nse_symbol": "HINDUNILVR",
        "bse_code": "500696",
        "sector": "Consumer Staples",
        "aliases": ["Hindustan Unilever", "HUL", "HINDUNILVR"],
        "ir_url": "https://www.hul.co.in/investors/",
    },
    "ITC.NS": {
        "name": "ITC Limited",
        "nse_symbol": "ITC",
        "bse_code": "500875",
        "sector": "Consumer Staples",
        "aliases": ["ITC", "ITC Limited"],
        "ir_url": "https://www.itcportal.com/about-itc/shareholder-value/key-financials.aspx",
    },
    "MARUTI.NS": {
        "name": "Maruti Suzuki India",
        "nse_symbol": "MARUTI",
        "bse_code": "532500",
        "sector": "Automobiles",
        "aliases": ["Maruti Suzuki", "Maruti", "MARUTI"],
        "ir_url": "https://www.marutisuzuki.com/corporate/investors",
    },
    "M&M.NS": {
        "name": "Mahindra & Mahindra",
        "nse_symbol": "M&M",
        "bse_code": "500520",
        "sector": "Automobiles",
        "aliases": ["Mahindra & Mahindra", "M&M", "Mahindra"],
        "ir_url": "https://www.mahindra.com/investors/overview",
    },
    "SUNPHARMA.NS": {
        "name": "Sun Pharmaceutical Industries",
        "nse_symbol": "SUNPHARMA",
        "bse_code": "524715",
        "sector": "Healthcare",
        "aliases": ["Sun Pharma", "Sun Pharmaceutical", "SUNPHARMA"],
        "ir_url": "https://sunpharma.com/investors/",
    },
}

TICKERS = list(UNIVERSE.keys())

# Freshness rules (minutes)
PRICE_MAX_AGE_MINUTES = 15
NEWS_MAX_AGE_MINUTES = 30
BACKGROUND_REFRESH_MINUTES = 30

# Portfolio rules
MAX_POSITION_WEIGHT = 0.20
MAX_SECTOR_WEIGHT = 0.40
MIN_CASH_BUFFER = 0.10
MAX_DRAWDOWN_LIMIT = 0.12

# HTTP politeness
USER_AGENT = (
    "PromptwavesResearchDesk/1.0 "
    "(Educational Hackathon Research Project; contact: research@promptwaves.local)"
)
REQUEST_TIMEOUT_SEC = 15
REQUEST_DELAY_SEC = 0.4

# Guardrails
RISK_DISCLOSURE = (
    "Educational research only. Not investment advice. Paper trading only. "
    "No guaranteed or promised returns. Market data from free public sources may be delayed."
)
