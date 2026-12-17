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

## Chrona desktop operator

The web workspace remains unchanged. The Electron companion adds the floating top-right control orb and communicates only with the authenticated local FastAPI service.

```powershell
# Once: install optional local desktop capabilities and the Playwright browser
cd backend-python
python -m pip install -r requirements-desktop.txt
python -m playwright install chromium

# Start the existing API, then in another terminal:
cd ../desktop
npm install
npm start
```

In the orb Settings, paste the Chrona session token from an authenticated local web session; Electron keeps it in Windows secure storage. The agent supports typed app launch, Playwright web search, screenshots, volume, constrained Desktop/Documents/Downloads file creation and Recycle Bin deletion, lock, shutdown, and restart. The existing Gmail review-and-send flow remains the email channel. High-risk actions always need fresh confirmation and use a local audit log that excludes private content.

To enable local “Hey Chrona” detection, configure a locally trained OpenWakeWord model through `OPENWAKEWORD_MODEL_PATH` and launch Electron with `CHRONA_WAKE_WORD=1`. Until then, the orb does not pretend to provide an always-listening service or upload idle microphone audio.
