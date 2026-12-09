# Deployment Guide

## Option 1: Render (Free Tier, One Public URL)
1. Push this repository (including `data/snapshot/research.db` and `render.yaml`) to GitHub.
2. In Render Dashboard, select **New -> Blueprint** and connect your GitHub repository.
3. Render reads `render.yaml` and prompts for environment variables:
   - `GROQ_API_KEY`
   - `GEMINI_API_KEY`
4. Deploy. The app starts on `$PORT` and automatically restores `data/snapshot/research.db` if `data/research.db` is absent, then refreshes prices/news on request (if older than 15m/30m).

## Option 2: Hugging Face Spaces (Docker, Free Tier)
1. Create a new Space on Hugging Face with **SDK = Docker** and **Port = 8501** (or set `app_port: 8501` in Space `README.md` frontmatter).
2. Push this repository to the Space git remote.
3. Add `GROQ_API_KEY` and `GEMINI_API_KEY` under **Settings -> Variables and secrets**.
4. The Space builds `Dockerfile` and serves the Streamlit research terminal at the public Space URL.

## Option 3: Local Docker Compose (API + UI)
```bash
cp .env.example .env
# Add GROQ_API_KEY and GEMINI_API_KEY to .env
docker compose up --build
```
- Streamlit UI: `http://localhost:8501`
- FastAPI Docs: `http://localhost:8000/docs`
