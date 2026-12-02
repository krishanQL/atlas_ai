# ATLAS Enterprise AI

A production-grade enterprise knowledge and workflow assistant powered by **Google Gemini**, **LangGraph**, **FastAPI**, **Next.js**, and **Supabase**.

---

## Overview

ATLAS Enterprise AI enables organisations to:

- Upload and manage business documents (PDF, DOCX, TXT)
- Ask natural-language questions grounded in uploaded documents
- Receive answers with traceable source citations
- Maintain multi-turn conversational context
- Run structured AI workflows via LangGraph
- Enforce input/output guardrails
- Require human approval for sensitive AI actions
- Review audit logs, feedback, and usage analytics

---

## Architecture

```
User
 └─► Next.js Frontend (Vercel)
       └─► FastAPI Backend (Render)
             └─► LangGraph Orchestration
                   ├─ Input Guardrail
                   ├─ Conversation Memory
                   ├─ Query Understanding
                   ├─ RAG Retrieval (pgvector)
                   ├─ Gemini Response Generation
                   ├─ Output Guardrail
                   └─ Human Approval Routing
             └─► Supabase
                   ├─ PostgreSQL + pgvector
                   ├─ Storage (private bucket)
                   └─ Authentication
```

---

## Repository Structure

```
atlas_ai/
├── backend/          # FastAPI application
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── db.py
│   │   ├── auth.py
│   │   ├── storage.py
│   │   ├── llm.py
│   │   ├── embeddings.py
│   │   ├── vector.py
│   │   ├── rag.py
│   │   ├── memory.py
│   │   ├── guardrails.py
│   │   ├── graph.py
│   │   ├── observability.py
│   │   ├── routes/
│   │   ├── services/
│   │   ├── schemas/
│   │   └── worker/
│   ├── migrations/
│   ├── tests/
│   ├── Dockerfile
│   ├── requirements.txt
│   └── .env.example
├── frontend/         # Next.js application
│   ├── src/
│   │   ├── app/
│   │   ├── components/
│   │   ├── lib/
│   │   ├── hooks/
│   │   └── types/
│   ├── public/
│   ├── package.json
│   └── .env.example
└── README.md
```

---

## Technology Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 14 (App Router), TypeScript, Tailwind CSS, shadcn/ui |
| Backend | Python 3.12, FastAPI, Pydantic v2, Uvicorn |
| AI | Google Gemini API (LLM + Embeddings) |
| Orchestration | LangGraph, LangChain |
| Database | Supabase PostgreSQL + pgvector |
| Storage | Supabase Storage |
| Auth | Supabase Auth |
| Observability | GlassFlow RIUS (optional) |
| Deployment | Vercel (frontend), Render (backend) |

---

## Getting Started

### Prerequisites

- Python 3.12+
- Node.js 20+
- A Supabase project with pgvector enabled
- Google AI Studio API key (Gemini)

### Backend

```bash
cd backend
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
# Fill in .env values
uvicorn app.main:app --reload
```

### Frontend

```bash
cd frontend
npm install
cp .env.example .env.local
# Fill in .env.local values
npm run dev
```

---

## Development Phases

| Phase | Description | Status |
|---|---|---|
| 1 | Project structure & setup | ✅ |
| 2 | Supabase DB & storage | ✅ |
| 3 | FastAPI foundation | ✅ |
| 4 | Gemini integration | ✅ |
| 5 | Document ingestion | ✅ |
| 6 | Vector search & RAG | ✅ |
| 7 | LangGraph, memory & guardrails | ✅ |
| 8 | Human-in-the-loop approvals | ✅ |
| 9 | Next.js frontend | ✅ |
| 10 | Observability & testing | ✅ |
| 11 | Deployment | ✅ |

---

## Security

- All secrets are environment-variable-only — never committed
- Supabase service-role key is used server-side only
- Row Level Security (RLS) enforces per-user data isolation
- CORS is restricted to the configured frontend origin in production
- File content is validated beyond extension checking
- User IDs are derived from verified JWT tokens, never from client input

---

## License

Proprietary — ATLAS Enterprise AI
