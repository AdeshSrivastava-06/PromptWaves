# SignalDesk Deployment Guide

## Option 1: Render (Free Tier, One Public URL)
1. Push this repository (including `data/snapshot/research.db`, `Dockerfile`, and `render.yaml`) to GitHub. Verify `.env` is gitignored and never committed.
2. In the Render Dashboard, click **New -> Blueprint** and connect your GitHub repository.
3. Render reads `render.yaml` (`runtime: docker`, `plan: free`, `healthCheckPath: /health`).
4. When prompted for the `sync: false` environment variables, enter:
   - `GROQ_API_KEY`
   - `GEMINI_API_KEY`
5. Click **Apply** / **Deploy**. Render builds the Docker image (compiling `frontend/dist` and installing Python dependencies), binds `uvicorn` to `0.0.0.0:$PORT`, and checks `/health`.
6. On startup, if `data/research.db` is missing, `restore_snapshot_if_needed()` restores `data/snapshot/research.db`, and `/analyze` or `/rerun` refreshes stale prices/news on request.

### Render Free Tier Caveats
- **Idle Sleep**: Free web services spin down after ~15 minutes of inactivity; the first request after sleep takes ~30–60 seconds to cold-start.
- **Ephemeral Filesystem**: Any writes to `data/research.db`, `data/chroma/`, or `outputs/` are lost whenever the container restarts or redeploys, falling back to the bundled `data/snapshot/research.db` on boot.
- **512 MB Memory Limit**: Render's free tier provides 512 MB RAM. Loading full PyTorch + `sentence-transformers` (`BAAI/bge-small-en-v1.5`) exceeds 512 MB RSS unless replaced with a lighter ONNX/fastembed runtime or lightweight retrieval fallback.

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
