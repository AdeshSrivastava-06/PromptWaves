# SignalDesk Deployment Guide

## Option 1: Render (One Public URL)
1. Push this repository (including `data/snapshot/research.db` and `render.yaml`) to GitHub.
2. In Render Dashboard, select **New -> Blueprint** and connect your GitHub repository.
3. Render reads `render.yaml` and prompts for environment variables:
   - `GROQ_API_KEY`
   - `GEMINI_API_KEY`
4. Deploy. The Docker build compiles the React frontend, and FastAPI serves the UI and API from the same public URL on `$PORT`. The app restores `data/snapshot/research.db` if `data/research.db` is absent, then refreshes prices/news on request when stale.

## Option 2: Hugging Face Spaces (Docker)
1. Create a new Space on Hugging Face with **SDK = Docker** and **Port = 8000** (or set `app_port: 8000` in Space `README.md` frontmatter).
2. Push this repository to the Space git remote.
3. Add `GROQ_API_KEY` and `GEMINI_API_KEY` under **Settings -> Variables and secrets**.
4. The Space builds `Dockerfile` and serves the React research terminal and FastAPI endpoints at the public Space URL.

## Option 3: Local Docker Compose (API + React UI)
```bash
cp .env.example .env
# Add GROQ_API_KEY and GEMINI_API_KEY to .env
docker compose up --build
```
- React research terminal: `http://localhost:8000`
- FastAPI Docs: `http://localhost:8000/docs`
