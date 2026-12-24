# Chrona ATC deployment

The active applications are frontend-next, backend-python and companion. The older backend, frontend and desktop directories are not deployment targets. Keep the repository root as Render's build context because backend-python/desktop_language.py loads companion/dialogue.py. The desktop models and Windows libraries belong only on the PC.

## Before the first deployment

1. Reserve a stable Vercel domain, a Render service name and a public GitHub distribution repository. Replace YOUR-SITE, YOUR-API and OWNER/REPO in the examples. Use lowercase HTTPS origins without paths or trailing slashes. Keep .env.example as a template. Never commit a populated .env, private key, credential export, installer, virtual environment or model cache. This checkout has no Git metadata. Review the file list before initializing and pushing to a private source repository.
2. Create an Atlas cluster and a dedicated database user with readWrite only on chrona_atc. Allow the Render service's outbound addresses under Network Access. Temporarily allow your workstation address only if performing a migration. Copy the SRV URI, URL-encode credentials and store it as MONGODB_URI on Render. Leave CHRONO_LOCAL_DEMO_DB unset. Use MONGODB_DB=chrona_atc.
3. Back up the current database before migration. Stop writes and restore all collections together using Atlas migration tools or mongodump and mongorestore with protected connection strings. Preserve ObjectIds, encrypted provider fields and previous encryption keys. Check for duplicate users.email and googleSub entries before starting. The startup routine creates indexes including unique email, sparse unique Google subject, user chat ordering and TTL indexes for OAuth flows, quotas, revoked sessions and desktop turns. It replaces legacy plaintext Gmail refresh tokens with encrypted values. If development Gmail tokens have already been encrypted using the local secret fallback, the production key must match the local key or those users must reconnect. To reproduce the fallback in a secure local shell with GMAIL_OAUTH_CLIENT_SECRET already exported, use the following command and transfer the result directly to the secret store. Never paste its output into a ticket or CI log.

~~~sh
python -c "import os,hmac,base64; print(base64.urlsafe_b64encode(hmac.digest(os.environ['GMAIL_OAUTH_CLIENT_SECRET'].encode(),b'chrona/local/gmail/v1','sha256')).decode())"
~~~

4. For a fresh install generate a different Fernet key for GMAIL_TOKEN_KEY, SPOTIFY_TOKEN_KEY and AMAZON_TOKEN_KEY. Keep stable secure backups and use a separate random JWT_SECRET. Do not rotate encryption keys without re-encrypting existing records or arranging reconnection.

~~~sh
python -m pip install cryptography
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
python -c "import secrets; print(secrets.token_urlsafe(48))"
~~~

## Render

Import render.yaml as a Blueprint or create one Python web service at the repository root. Set Python 3.12.12, health path /healthz, one instance and exactly one worker. Use these commands in order.

~~~sh
pip install -r backend-python/requirements-production.txt
cd backend-python && python -m uvicorn main:app --host 0.0.0.0 --port $PORT --workers 1 --proxy-headers --forwarded-allow-ips '*' --no-access-log --ws websockets --ws-max-size 12582912 --ws-max-queue 2 --timeout-graceful-shutdown 25
~~~

Render sets PORT. Trust forwarded headers only behind the platform's trusted TLS proxy with no untrusted direct access to the server port. On another host restrict forwarded-allow-ips to proxy addresses. Use CHRONA_ENV=production and WEB_ORIGIN=https://YOUR-SITE.vercel.app. Fill the Render block in .env.example in the Render dashboard. The Blueprint generates JWT_SECRET on first creation. Keep it stable on redeploys. Configure the listed provider model overrides with IDs available to your accounts. Gemini and Groq access, provider quotas, content permissions and billing remain account-specific. Run GET /healthz to check Mongo connectivity and GET /api/health to inspect model configuration.

The Mongo client uses bounded pooling, retries and server selection timeouts. Startup refuses insecure settings or missing required keys. Failure to create indexes blocks production startup. File uploads are request-scoped, video intermediates are temporary and screenshot data stays in the current analysis path. Chat results and profile data persist in Mongo. Review platform retention and redact request URLs before enabling external logging. Never log OAuth codes, authorization headers, screenshots or request bodies.

Only the paired PC runs approved desktop actions. The server blocks the legacy local OS execution endpoints in production. Browser presence uses a renewable authenticated streaming POST. The Windows client connects outbound to wss://YOUR-API.onrender.com/api/assistant/device, rejects browser-origin connections server-side and proves its private key on each handshake. A separate presence hub is used for each device. Pairing requests and live streams are process-local. Scaling past one worker or one instance requires shared device routing, pending requests and presence, or explicit sticky routing. During restarts repeat pending pairing. Reconnect does not replay commands. Browser sessions renew near expiry up to a 30-day absolute limit. Old sessions without the new session ID must sign in once again.

## Vercel

Import the same source with root frontend-next, Next.js preset, Node 22, npm ci, npm run build and default output. Set FASTAPI_URL=https://YOUR-API.onrender.com and the two NEXT_PUBLIC_COMPANION_* values in .env.example. Rebuild after changing them. Only the API origin, version and installer URL are public. The proxy forwards a limited set of headers. Large forms, individual conversation requests, YouTube and assistant presence go directly to the HTTPS backend using the user's bearer. This avoids [Vercel's default request limit](https://vercel.com/docs/functions/limitations). Only the configured website origin is accepted in production. Use a separate backend for preview URLs.

## OAuth

* Create a Google Cloud OAuth web application and enable the Gmail API. Add https://YOUR-SITE.vercel.app to authorized origins. Register https://YOUR-API.onrender.com/api/email/gmail/callback exactly as GMAIL_OAUTH_REDIRECT_URI. Both Google login and Gmail linking use this callback. For local development preserve the local callback http://127.0.0.1:8000/api/email/gmail/callback or the matching registered localhost address. Add test users before testing. Publish accurate privacy, data deletion, support and consent information and complete applicable Google verification for public use. See [Google OAuth web server flow](https://developers.google.com/identity/protocols/oauth2/web-server), [identity validation](https://developers.google.com/identity/openid-connect/openid-connect) and [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes).
* Continue with Google requests identity and send-only Gmail access together. Chrona checks signature, issuer, audience, nonce, verified email and subject, consumes single-use state and requires a browser-held proof for the short-lived ticket. Only reusable send consent connects Gmail. A denied scope permits sign-in without new sending access. Users who cancel the whole prompt remain signed out. A password account with the same address must sign in with its password and use Settings → Connect Google once. Existing Google-linked accounts can use Google thereafter. Disconnect Gmail removes the local sending credential. To withdraw the Google grant too, remove access in Google Account settings. Disconnecting Gmail leaves the Google login identity in place. Users still approve outgoing messages.
* Spotify Dashboard redirect URI is https://YOUR-SITE.vercel.app/spotify/callback. Keep Spotify controls manual. Login with Amazon Allowed Origins includes https://YOUR-SITE.vercel.app and Allowed Return URLs includes https://YOUR-SITE.vercel.app/amazon/callback. Use the separate Amazon token key and leave optional catalog credentials empty for limited access.

## Limits and launch checks

AI_PER_MINUTE, AI_PER_DAY, IMAGE_PER_MINUTE and IMAGE_PER_DAY are per-account, fixed-window admission limits shared in Mongo. Defaults are 12, 150, 4 and 25. MAX_AI_REQUESTS bounds expensive HTTP concurrency per process. Set independent provider spending limits. Restrict sign-up at the edge if abuse appears. Account creation is public, and these limits do not replace provider quotas. Image, document and voice limits are 10, 8 and 25 MiB respectively. On low-memory instances lower concurrency and test long videos and large images. A cold [Render free service](https://render.com/docs/free) can sleep after 15 minutes without inbound traffic. Active socket traffic can consume free runtime hours. Expect reconnections, interruptions and possible memory pressure. See [Render WebSockets](https://render.com/docs/websocket).

Before inviting users, test HTTPS, Google consent, signed-in refresh, manual and desktop email approval with a test mailbox, add-on callbacks, model availability, voice input and image analysis. Test a second account, denial of another user's chats and devices, revocation, logout, minimized tabs and reconnection after a restart. Do not distribute the test installer. See WINDOWS_INSTALLATION.md and RELEASE_GUIDE.md.

For local development install backend-python/requirements.txt, retain local backend-python/.env and run python main.py there. In frontend-next run npm.cmd ci and npm.cmd run dev. Existing port 3000 cleanup still applies. Use Setup-Assistant.ps1 and Start-Chrona.ps1 for the local developer companion. Never point a development server with legacy OS capabilities at public traffic.

## Changed file inventory

Root and automation
- .env.example, .gitignore, render.yaml, .github/workflows/windows.yml
- DEPLOYMENT.md, WINDOWS_INSTALLATION.md, RELEASE_GUIDE.md

Under backend-python
- main.py, production.py, google_auth.py, companion_api.py, voice_sessions.py, desktop_agent/security.py
- requirements.txt, requirements-production.txt
- test_companion.py, test_google_auth.py, test_screen_analysis.py, check_linux.py, check_mail_socket.py, linux_check.sh

Under frontend-next
- next.config.mjs, app/page.jsx, app/globals.css, app/api/[...path]/route.js, app/gmail/link/page.jsx
- components/AuthScreen.jsx, components/DesktopAssistant.jsx, components/GmailSettings.jsx, components/Intro.jsx, components/remote.js, components/TaskDialogs.jsx, components/Workspace.jsx
- tests/assistant_browser.py

Under companion
- assistant.py, channel.py, core.py, distribution.py, models.py, windows_apps.py
- Build.ps1, Installer.iss, Release.ps1
- check_distribution.py, test_assistant.py, test_distribution.py, test_transcription.py

Generated outputs are excluded from source. The packaging process regenerates companion/ChronaAssistant.spec, build/ and dist/. The verified local test installer and SHA-256 file are under companion/dist/test/. Frontend verification used frontend-next/.next-check/. Test logs and downloaded test data are local artifacts.

## Verification scope

The Linux smoke runs production mode with a temporary local MongoDB server substituted for Atlas, local TLS and synthetic accounts. The browser and backend suites intercept AI, Google and mail transports. No external email is needed. The model smoke uses actual public downloads in an isolated cache and exercises the packaged runtime. The installer was installed twice into an isolated directory on the development Windows machine, then uninstalled. This does not cover a new Windows VM, a signed version upgrade, a real microphone, live Atlas or public cloud permissions. Validate those before publishing. No production origin was supplied for this build.
