# Transcriber Hub

A local-first, full-stack media transcription and AI structuring workspace built with **React**, **TypeScript**, **FastAPI**, **PostgreSQL**, **LangChain**, and **faster-whisper**.

Designed to eliminate paid transcription subscriptions, file size limits, and manual audio-extraction workarounds when processing long YouTube lectures, technical talks, and recorded interviews.

---

## Key Features

- **Hybrid Batch Ingestion:**
  - **YouTube URLs:** Fetches native captions in ~1 second via `youtube-transcript-api` when available, or extracts audio-only streams via `yt-dlp` + `FFmpeg` for local Whisper transcription (with an option to force local Whisper).
  - **Local Audio & Video Files:** Drag-and-drop multiple files (`.mp4`, `.mkv`, `.mov`, `.avi`, `.mp3`, `.wav`, `.m4a`, `.webm`, `.ogg`) for automatic audio extraction and transcription.
- **Local Speech-to-Text (`faster-whisper`):** Runs locally with `VAD` filtering, automatic language detection, and custom technical vocabulary hints (`initial_prompt`) to prevent phonetic misspellings of engineering terms.
- **LangChain LLM Cascade & Output Presets:**
  - Prioritizes **Groq** (`openai/gpt-oss-120b` → `openai/gpt-oss-20b` → `qwen/qwen3.8-27b`) and falls back automatically to **Google Gemini** (`gemini-3.6-flash` → `gemini-3.5-flash-lite` → `gemini-3.8-flash`) via `.with_fallbacks()`, splitting long transcripts automatically with `RecursiveCharacterTextSplitter`.
  - **Presets:**
    - `study` — Executive summary, key concepts/commands, and topic-structured transcript.
    - `summary` — Concise executive summary and key takeaways without the full transcript wall.
    - `interview` — Extracted questions, candidate feedback, and speaker-separated dialogue (`Interviewer` vs. `Candidate`).
    - `raw` — Punctuation, paragraphing, and technical term cleanup without summarizing.
    - `none` — Direct Whisper/caption output with zero LLM calls.
- **Real-Time Progress Queue (SSE):** Streams live job progress (`queued` → `ingesting` → `transcribing` → `refining` → `done`) over Server-Sent Events (`/api/jobs/stream`).
- **Searchable PostgreSQL History:** Stores only structured text and metadata (raw media files are automatically deleted after processing) with PostgreSQL `GIN` full-text search indexing and one-click preset reprocessing.
- **Multi-Format Export:** One-click clipboard copy and direct file downloads in **`.md`** (with YAML frontmatter), **`.txt`**, and **`.pdf`**.

---

## Architecture Overview

```text
transcriber_hub/
├── backend/
│   ├── app/
│   │   ├── api/            # Thin FastAPI route handlers (/api/*)
│   │   ├── core/           # Environment & settings loader (backend/.env)
│   │   ├── repositories/   # PostgreSQL persistence & GIN full-text search (Psycopg v3)
│   │   ├── schemas/        # Pydantic v2 DTOs and Enums
│   │   ├── services/       # Media ingestion, Whisper STT, LangChain refiner, exporters & SSE job manager
│   │   └── main.py         # FastAPI app initialization, CORS & DB lifespan hook
│   ├── .env                # Local environment secrets (ignored by Git)
│   └── requirements.txt
└── frontend/
    └── src/
        ├── components/     # Navbar, NewTranscriptionTab (SSE queue), HistoryTab (split-view reader)
        ├── services/       # Typed API client & EventSource stream helper
        └── types/          # TypeScript interfaces & union types
```

---

## Prerequisites

Make sure the following tools are installed on your system before running the project:

1. **Python 3.11+**
2. **Node.js 20+** and **npm**
3. **PostgreSQL 15+** (running locally)
4. **FFmpeg & FFprobe** available in your system `PATH`:
   ```powershell
   # Windows (via winget)
   winget install Gyan.FFmpeg
   ```
5. **Free API Keys:**
   - [Groq Cloud API Key](https://console.groq.com/) (`GROQ_API_KEY`)
   - [Google AI Studio API Key](https://aistudio.google.com/) (`GEMINI_API_KEY`)

---

## Getting Started

### 1. Clone the Repository

```bash
git clone https://github.com/<your-username>/transcriber_hub.git
cd transcriber_hub
```

### 2. Create the PostgreSQL Database

Connect to your local PostgreSQL instance and create an empty database (tables and full-text search indexes are created automatically when the backend starts):

```sql
CREATE DATABASE transcriber_hub;
```

### 3. Configure Environment Variables

Create `backend/.env` with your local credentials:

```env
DATABASE_URL=postgresql://postgres:YOUR_PASSWORD@localhost:5432/transcriber_hub
GROQ_API_KEY=your_groq_api_key_here
GEMINI_API_KEY=your_gemini_api_key_here
WHISPER_MODEL=large-v3-turbo
```

*(Optional)* If you want to customize the frontend API endpoint, create `frontend/.env`:

```env
VITE_API_URL=http://localhost:8000/api
```

### 4. Start the Backend (FastAPI)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

- API base URL: `http://localhost:8000/api`
- Interactive Swagger docs: `http://localhost:8000/docs`

> **Note:** On the first local audio transcription, `faster-whisper` will automatically download the configured `WHISPER_MODEL` weights from Hugging Face and cache them locally.

### 5. Start the Frontend (React + Vite)

Open a second terminal in the repository root:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser.

---

## API Endpoints Reference

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/jobs/youtube` | Enqueue one or more YouTube URLs for caption/Whisper transcription |
| `POST` | `/api/jobs/files` | Upload and enqueue one or more local audio/video files (`multipart/form-data`) |
| `GET` | `/api/jobs/stream` | Server-Sent Events (SSE) stream with real-time job progress |
| `GET` | `/api/transcriptions` | List saved transcriptions (`?search=` and `?preset=` query filters) |
| `GET` | `/api/transcriptions/{id}` | Retrieve full raw transcript and structured Markdown by ID |
| `POST` | `/api/transcriptions/{id}/reprocess` | Re-run LangChain refinement on an existing transcript with a new preset/provider |
| `GET` | `/api/transcriptions/{id}/export/{fmt}` | Download transcript as `md`, `txt`, or `pdf` |
| `DELETE` | `/api/transcriptions/{id}` | Delete a transcription record from PostgreSQL |

---

## License

MIT
