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

Amazon manual comparisons also use Groq browser search to summarize current public reviews and ratings. The default search model is `openai/gpt-oss-20b`; set `GROQ_WEB_SEARCH_MODEL` in `backend-python/.env` to select another Groq model that supports browser search.

## Amazon Shopping

For local sign-in, add `http://localhost:3000` to Allowed JavaScript Origins in Amazon Web Settings. See [Amazon setup and activation](AMAZON_SETUP.md) for limited search links and comparisons in the main chat, HTTPS deployment and optional catalog access.

## Spotify add-on

Open **Add-ons → Connect Spotify**, authorize your own account and check **Enable Spotify**. In the main chat box type `Play Tum Hi Ho by Arijit Singh` or `Play Tum Hi Ho on Spotify` and press Enter. These typed shortcuts go directly to the Spotify player, outside the AI and conversation history. Add-ons also accepts a song title without the command.

Playback uses the active Spotify device first. If there is only one available idle device, Chrona targets it directly. If several are idle, choose one on the music card. On a local Windows workspace, a typed play request with no available device opens the installed Spotify desktop app automatically. Chrona waits up to six discovery checks for Spotify Connect and starts the song when the device appears. Keep the desktop app signed in to the same Spotify account. If the local app is unavailable, Chrona tries the Spotify link and keeps a manual fallback for blocked tabs. Direct playback requires a Premium account with player access.

### Server setup

1. Register a Web API app in the [Spotify dashboard](https://developer.spotify.com/dashboard). Register the exact redirect URI `http://127.0.0.1:3000/spotify/callback`. Use the same port as Next.js. For deployment, use the workspace's own HTTPS origin and the same callback path.
2. Install the updated Python requirements. In `backend-python/.env`, set `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, and `SPOTIFY_REDIRECT_URI` from your Spotify app. Never configure a personal Spotify access or refresh token.
3. Generate a key once with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. Store it privately as `SPOTIFY_TOKEN_KEY` on the backend. Keep it stable across restarts and workers. Changing it requires reconnecting each account.
4. Leave `SPOTIFY_PRIVATE_PROFILE=0` for Personal apps. Set it to `1` only if Spotify grants your tier access to `user-read-private` and subscription information. Reconnect after changing scopes. Restart FastAPI after updating settings.

Each user must be allowed under the app's [Spotify access tier](https://developer.spotify.com/documentation/web-api/concepts/quota-modes). For limited access apps, add testers in the dashboard. A missing profile product is treated as unknown. Explicit Premium-required player errors suppress additional playback attempts for 15 minutes when product is unavailable. A confirmed Premium profile overrides the cooldown. Links use HTTPS so the device can open Spotify or its Web Player.

The backend stores encrypted user tokens and connection settings in the user's MongoDB record. Disconnect in Add-ons to remove them and cancel pending authorization. The user can also revoke access in [Spotify account settings](https://www.spotify.com/account/apps/). Publish an appropriate privacy notice and confirm your use case and distribution rights under the [Spotify Developer Policy](https://developer.spotify.com/policy) before rollout. Keep this manual player separate from assistant and voice integrations.

### Offline checks

Run `python -m unittest test_spotify` from `backend-python`. For the mobile browser flow, run `npm run build` then `python tests/spotify_browser.py` from `frontend-next` with Python Playwright and Chromium installed. These checks simulate Spotify. Live OAuth and device playback require a registered app and consenting test users.

## Windows voice assistant

See [Windows setup, pairing, models, troubleshooting and packaging](WINDOWS_ASSISTANT.md). The new native tray app runs separately from the legacy Electron operator below. Use one at a time.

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
