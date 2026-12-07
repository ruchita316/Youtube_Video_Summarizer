# YouTube Video Summarizer

A full-stack YouTube video summarizer built with **FastAPI**, **Next.js (TypeScript + Tailwind CSS)**, and **Google `gemini-3.5-flash-lite`**.

## Architecture

- **Backend (`backend/`)**:
  - Parses YouTube URLs (`watch`, `youtu.be`, `shorts`, `live`) and extracts `video_id`.
  - Fetches metadata via YouTube oEmbed and captions via `youtube-transcript-api`.
  - Summarizes transcripts using `google-genai` (`gemini-3.5-flash-lite`), with automatic map-reduce chunking for very long videos and SSE streaming (`/api/summarize/stream`).
  - Caches summaries in SQLite (`summaries.db`) by `(video_id, mode)`.
- **Frontend (`frontend/`)**:
  - Next.js App Router UI with streaming Markdown rendering, mode selector (`detailed`, `concise`, `bullets`, `timestamps`), copy-to-clipboard, and recent summary history.

## Setup & Running Locally

### 1. Backend (FastAPI)

```bash
cd backend
cp .env.example .env
# Edit .env and set GEMINI_API_KEY=...
.venv/bin/uvicorn app.main:app --reload --port 8000
```

Run backend tests:

```bash
PYTHONPATH=backend backend/.venv/bin/pytest backend/tests/test_api.py -v
```

### 2. Frontend (Next.js)

```bash
cd frontend
cp .env.local.example .env.local
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).
