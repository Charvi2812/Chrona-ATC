# Chrona ATC — Next.js + FastAPI

The original design and user workflows have been migrated to a React/Next.js frontend and a FastAPI/Python backend. The legacy HTML/CSS/JS and Express implementation remain in place as an untouched reference.

## Run locally

Open two PowerShell terminals from the repository root.

```powershell
# Terminal 1: FastAPI backend
cd backend-python
Copy-Item .env.example .env
python -m pip install -r requirements.txt
python main.py
```

```powershell
# Terminal 2: Next.js frontend
cd frontend-next
npm install
npm run dev
```

Open http://localhost:3000. Next.js proxies `/api/*` requests to FastAPI at `http://127.0.0.1:8000`.

Set `GEMINI_API_KEY` and `GROQ_API_KEY` in `backend-python/.env` to use the live models. Without keys, resume analysis and email drafting retain their existing local fallback behavior.
