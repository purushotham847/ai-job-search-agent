# AI Job Application Agent (Local-First, ₹0/month)

A lightweight, human-in-the-loop job search and application tracking agent powered by **SQLite**, **FastAPI**, **Next.js + Tailwind CSS**, optional **Ollama** (local LLM), and optional **Playwright** (assisted browser pre-fill).

No Neon, Render, or Cloudflare R2 required. All persistent data lives inside `data/` (gitignored):
- `data/applications.db` — SQLite (WAL mode, foreign keys, indexed)
- `data/documents/{master,resumes,cover_letters,evidence}/` — versioned PDFs and screenshots
- `data/backups/` — safe snapshots created via SQLite's online backup API

## Quick Start (Windows, Local Mode)

```powershell
.\start-local.ps1
```

This creates `backend\.venv`, installs Python & Node dependencies if missing, and launches:
- **Dashboard:** `http://localhost:3000`
- **API & Swagger Docs:** `http://127.0.0.1:8000/docs`

## Optional: Enable Local AI (Ollama)

Without Ollama installed, the agent works cleanly in **heuristic/template mode** (skill-overlap scoring, grounded resume/cover letter PDFs, Q&A bank matching). To upgrade to local LLM scoring and drafting:

1. Install Ollama from https://ollama.com
2. Pull a lightweight model suited to your RAM:
   ```powershell
   ollama pull llama3.2:3b     # ~8 GB RAM
   # or
   ollama pull qwen2.5:7b      # ~16 GB+ RAM
   ```
3. Verify it shows **Ready** in the dashboard sidebar or **Settings**.

## Optional: Enable Playwright Form Assistant

```powershell
.\backend\.venv\Scripts\python.exe -m pip install -r .\backend\requirements-optional.txt
.\backend\.venv\Scripts\python.exe -m playwright install chromium
```

Clicking **Assist Apply** opens a visible Chromium window, pre-fills standard fields and uploads your tailored resume/cover letter, then **waits for you** to review, handle any login/CAPTCHA, and click **Submit**. Closing the window captures a viewport screenshot in `data/documents/evidence/`.

## Optional: Scheduled Discovery (No Always-On Server)

Use Windows Task Scheduler to run:
```powershell
.\backend\.venv\Scripts\python.exe .\backend\scripts\scheduled_discover.py
```
It fetches enabled Greenhouse/Lever/Ashby/RSS sources, deduplicates into SQLite, scores new roles, and saves a fresh DB backup.

## Optional: Free Remote Dashboard (Vercel Hobby + Tunnel, ₹0/month)

A Vercel-hosted site cannot directly hit `localhost:8000` on your PC. When you want to check your dashboard from another device at ₹0:

1. Set a strong secret in `.env` at the repo root:
   ```env
   API_AUTH_TOKEN=replace-with-a-long-random-token
   CORS_ORIGINS=https://your-app.vercel.app,http://localhost:3000
   ```
2. Expose your local port `8000` securely using a free **Cloudflare Tunnel** (`cloudflared tunnel --url http://127.0.0.1:8000`) or **Tailscale**.
3. Deploy the `frontend/` directory to **Vercel Hobby** (personal, non-commercial use) with:
   - `NEXT_PUBLIC_API_URL=https://your-tunnel-url`
   - `NEXT_PUBLIC_API_TOKEN=replace-with-a-long-random-token`

When your PC is asleep, the dashboard automatically displays a **Local Python agent is offline** notice instead of crashing.
