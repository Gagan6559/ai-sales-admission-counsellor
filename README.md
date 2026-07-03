# 🎓 AI Admission Assistant

> An agentic AI counsellor that guides students through college admissions for **Amity, Manipal, Symbiosis, NMIMS, DPU & LPU** — while silently capturing lead data (name, email, phone) in real time.

---

## Architecture

```
React UI (port 3000)
      ↓  /api/*  (Vite proxy)
Node.js Gateway (port 4000)   ←→  SQLite Lead DB
      ↓
Python AI Service (port 8000)
      ↓
ChromaDB (local)  +  OpenAI API
      ↑
shared-data/ (JSON knowledge base)
```

---

## Project Structure

```
ai-admission-assistant/
├── node-server/              # Express API Gateway
│   ├── controllers/
│   │   ├── chatController.js   # Session + AI orchestration
│   │   └── leadController.js   # SQLite lead CRUD
│   ├── routes/
│   │   ├── chatRoutes.js
│   │   └── leadRoutes.js
│   ├── services/
│   │   ├── pythonService.js    # HTTP client for Python
│   │   └── cacheService.js     # Session + response cache
│   ├── utils/logger.js
│   ├── app.js                  # Express middleware setup
│   ├── server.js               # HTTP server entry
│   └── package.json
│
├── python-ai-service/        # FastAPI RAG Engine
│   ├── app/
│   │   ├── main.py             # FastAPI app factory
│   │   ├── routes/chat.py      # /api/v1/chat endpoint
│   │   └── services/
│   │       ├── rag_service.py      # Retrieval + generation
│   │       ├── embedding_service.py
│   │       └── prompt_service.py   # All prompt engineering
│   ├── db/chroma_client.py     # ChromaDB singleton
│   ├── scripts/ingest.py       # KB ingestion script
│   └── requirements.txt
│
├── react-ui/                 # React + Vite frontend
│   ├── src/
│   │   ├── App.jsx             # Root layout
│   │   ├── hooks/useChat.js    # All chat state & logic
│   │   ├── utils/api.js        # Node gateway client
│   │   ├── components/
│   │   │   ├── ChatWindow.jsx      # Messages + input
│   │   │   ├── MessageBubble.jsx   # User & AI bubbles
│   │   │   ├── CollegeSidebar.jsx  # College cards
│   │   │   ├── LeadProgressBar.jsx # Lead capture tracker
│   │   │   └── QuickReplies.jsx    # Contextual chips
│   │   └── index.css           # Design system (CSS vars)
│   └── package.json
│
├── shared-data/              # Common knowledge base
│   ├── colleges/             # amity, manipal, symbiosis, nmims, dpu, lpu
│   ├── courses/              # mba, bba
│   ├── faqs/                 # general
│   ├── sales/                # course_comparison, objections, roi_and_outcomes, success_stories, urgency_triggers 
│   └── leads.db              # Auto-created SQLite DB
│
├── tests/api.test.js         # Integration tests
├── .env                      # All environment variables
└── README.md
```

---

## Quick Start

### Prerequisites
- Node.js ≥ 18
- Python ≥ 3.11
- OpenAI API key

---

### Step 1 — Configure Environment

```bash
# Edit .env at project root
nano .env

# Set your OpenAI API key:
OPENAI_API_KEY=sk-your-key-here
```

---

### Step 2 — Python AI Service

```bash
cd python-ai-service

# Create virtual environment
python -m venv venv
source venv/bin/activate       # Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Ingest knowledge base into ChromaDB (run once)
python scripts/ingest.py

# Start the FastAPI server
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

You should see:
```
✅ ChromaDB ready — 45 documents in 'admission_kb' collection
🚀 Python AI Service starting…
```

---

### Step 3 — Node.js Gateway

```bash
cd node-server

# Install dependencies
npm install

# Start the server
npm run dev
```

You should see:
```
🎓 AI Admission Assistant – Node.js Gateway
Server  : http://localhost:4000
Chat    : POST http://localhost:4000/api/chat
Leads   : GET  http://localhost:4000/api/leads
```

---

### Step 4 — React UI

```bash
cd react-ui

# Install dependencies
npm install

# Start dev server
npm run dev
```

Open: **http://localhost:3000**

---

### Step 5 — Run Tests

```bash
# With Node server running:
node tests/api.test.js
```

---

## API Reference

### Chat

```http
POST /api/chat
Content-Type: application/json

{
  "message": "Tell me about NMIMS MBA",
  "sessionId": "optional-uuid"        // omit for new session
}
```

**Response:**
```json
{
  "success": true,
  "sessionId": "uuid",
  "message": "NMIMS is ranked Top 10 among Indian B-Schools...",
  "intent": "fee_query",
  "lead": { "name": null, "email": null, "phone": null },
  "meta": {
    "contextUsed": 5,
    "collegesMentioned": ["nmims"]
  }
}
```

---

### Leads

```http
POST /api/leads              # Submit lead manually
GET  /api/leads              # List all leads (add auth!)
GET  /api/leads/stats        # Dashboard stats
PATCH /api/leads/:id/status  # Update lead status
```

---

## Lead Capture Flow

1. Student sends any message → session is created
2. AI (Aria) naturally asks for name, email, phone during conversation
3. Node.js extracts lead data from AI response
4. When `name + (email OR phone)` is available → **auto-saved to SQLite**
5. `LeadProgressBar` in UI shows real-time capture progress
6. `/api/leads` exposes all captured leads for CRM use

**Lead statuses:** `new` → `contacted` → `qualified` → `enrolled` / `lost`

---

## Key Design Decisions

| Decision | Reason |
|---|---|
| Node as gateway, Python as AI engine | Node handles auth/caching/DB; Python owns ML stack |
| ChromaDB for vector store | Zero infrastructure, local persistence, fast for this scale |
| Session cache in Node (node-cache) | No Redis dependency for MVP; easy to swap later |
| SQLite for leads | Zero setup, sufficient for thousands of leads |
| JSON structured prompts | Forces consistent schema for lead extraction |
| RAG over pure OpenAI | Prioritises our KB; reduces hallucination about college details |
| Regex + AI dual extraction | Catches phone/email even if AI misses them |

---

## Extending the Knowledge Base

```bash
# Add a new college — create shared-data/colleges/newcollege.json
# Follow the same schema as amity.json

# Re-ingest to update ChromaDB
cd python-ai-service
python scripts/ingest.py
```

No server restart needed — ChromaDB updates immediately.

---

## Environment Variables Reference

| Variable | Default | Description |
|---|---|---|
| `OPENAI_API_KEY` | — | **Required.** OpenAI API key |
| `OPENAI_CHAT_MODEL` | `gpt-4o` | Chat completion model |
| `NODE_PORT` | `4000` | Node.js server port |
| `PYTHON_SERVICE_URL` | `http://localhost:8000` | Python service URL |
| `CHROMA_PERSIST_DIR` | `./chroma_db` | ChromaDB storage path |
| `RAG_TOP_K` | `5` | Number of KB chunks to retrieve |
| `CHAT_RATE_LIMIT` | `30` | Messages per minute per IP |
| `LEAD_DB_PATH` | `../shared-data/leads.db` | SQLite database path |

---

## Production Checklist

- [ ] Set `NODE_ENV=production` in .env
- [ ] Add authentication middleware to `GET /api/leads`
- [ ] Replace `node-cache` with Redis for multi-instance deployments
- [ ] Add HTTPS / SSL termination (nginx/Caddy)
- [ ] Set `ALLOWED_ORIGINS` to your production domain
- [ ] Set up ChromaDB backup cron job
- [ ] Configure log rotation
- [ ] Add Sentry / error tracking

---

## License
MIT — Built for education consultancy use.
