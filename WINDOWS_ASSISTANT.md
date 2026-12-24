# Chrona ATC for Windows

## Voice accuracy and opening Windows apps

Keep Speech language on **auto**. The local multilingual **small** model is preferred when installed. A manually selected model still takes priority. This PC already has the new model. To install it on another configured PC without changing wake settings, quit the tray, run the following from the project root and select small in the tray.

~~~powershell
.\companion\.venv\Scripts\python.exe -B companion\models.py --speech small --skip-wake
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-Chrona.ps1 -NoBrowser
~~~

Say “Hey Chrona”, pause briefly and say “Aur bhai kaisa hai?” or ask a question in English. Ctrl+F3 also works. The command recognizer retains brief pre-roll on an open microphone and separates a paused wake phrase. It applies consistent gain across each utterance. A short uncertain utterance can get a second local decoding pass. Recognition errors are possible in background noise. Use Choose microphone if the wrong input is selected, calibrate in a quiet room and raise End silence above 1000 ms for longer pauses. A low-confidence command can prompt a retry.

Say “Open VS Code”, “Spotify kholo”, “Launch Calculator”, “Open WhatsApp” or “Bhai Chrome open karo”. A unique standalone name such as “VS Code” can work too. For ambiguous terms such as Word, say “Open Word”. App names come from the Windows AppsFolder. Apps with unsuitable targets, ambiguous names, paths, arguments, installer entries, unsupported punctuation or compound requests may be skipped. A suggestion never starts an app automatically. Use the Start menu name or restart the tray after installing a new app. The cache can take two minutes to refresh. Opening Spotify launches its desktop app only. Playback still uses the website add-on.

To repeat the four local microphone trials, quit the tray and run the following in the project root. No actions run, and the test does not save recordings or transcripts. Use the second command to restart.

~~~powershell
.\companion\.venv\Scripts\python.exe -B companion\check_commands.py
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-Chrona.ps1 -NoBrowser
~~~

## Screen analysis and desktop language update

### Enable once

1. Start the current backend and desktop companion following the upgrade steps below. Sign in at the usual browser origin. Keep the paired tab open. Minimized is fine. Keep the same server, database, Windows account, device grant and browser profile. Check that the desktop assistant is enabled in Chrona settings.
2. Pick **Speech language → auto** in the tray. Turn off **Offline Q&A only** for Gemini. The local multilingual Whisper model understands mixed input. Windows speech prefers an installed Indian English voice for Roman Hinglish. Install one under Windows Settings → Time & language → Speech if desired.
3. Choose **Allow screen analysis (Gemini)** in the tray. Read the one-time notice. Choose Yes only if you agree to send the foreground app's content through your paired server to Google Gemini for each explicit request. This setting starts off and is bound to the pairing. Disable it in the same menu to cancel and clear screen context. A new pairing requires fresh consent.
4. Focus the material, hide passwords, private identifiers and unrelated panels, and activate with Ctrl+F3, “Hey Chrona” or “Hey ATC”. Speak one of the examples below. Keep the target and selected chat stable. Use Ctrl+F3 again or Cancel / dismiss during processing to stop. A request already transmitted cannot be recalled.
5. To try speech without sharing a window, ask “Bhai mujhe DBMS mein normalization samjha de”, “English mein bata”, or “Explain artificial intelligence in simple words”. To try vision, use “Explain this code”, “Bhai ye question solve karde”, “Read this screen and summarize it”, “Is page ke short notes bana de” or “Explain this diagram in two lines”. After an analysis say “Isko aur easy bana de”, “Iske important questions bana de”, “Iska 8 marks ka answer bana de” or “Explain that again”. Say “Ab naya page analyse kar” for a fresh view.

### Data flow and limits

* Local recognition transcribes the original language. Explicit requests for English or Hinglish take priority, then the utterance and Whisper language hint, recent preference for ambiguous follow-ups and finally English. Hindi maps to Roman Hinglish. The master, specialist research and Gemini receive desktop-only language instructions. A request-local policy prevents bleed into website chat. Replies are buffered until validation. An invalid generated reply gets one language repair attempt, then a clarification. Technical notation, URLs, code, names and approved email content may keep their original spelling. Language and intent detection use heuristics and can miss noisy, unfamiliar or ambiguous speech.
* At activation the client remembers a foreground window handle, process, class and title. There is no frame grab during idle listening or activation. Local command parsing requires a visual task and a referent. Negations and ambiguous requests are handled conservatively. A worker uses Win32 PrintWindow for the target client area at physical resolution, independent of other top-level windows. Display affinity excludes the Chrona windows where supported. The overlay is temporarily hidden when necessary. Chrona validates the target, rejects common sensitive titles, protected windows, blank frames and changes of focus. These checks cannot recognize every secret or distinguish every same-title tab. Close sensitive content first. Never use on confidential material without permission.
* The signed WebSocket requires a live browser selection and valid grant. The server checks ownership, turn identity, scope and revision. It validates and normalizes ordered JPEGs with the website question solver, then uses the same Gemini transport, credentials and model fallbacks with a read-only task prompt. Website uploads use the existing authenticated chat form and the solver's paper format. Screen turns bypass all action tools, persistent memories and conversation writes. Chrona holds frames in memory only. Google’s own data handling and quota rules still apply. Analysis text is retained for up to five minutes of inactivity, scoped to device, owner, grant, tab and conversation. A clear follow-up uses that text without another picture. Switching context or disconnecting can end the session sooner.
* The online backend needs its existing GEMINI_API_KEY and GROQ_API_KEY. GEMINI_IMAGE_QUESTION_MODEL optionally selects the vision model. The solver has its own default and can fall back to GEMINI_MODEL. Keep keys in backend-python/.env only. No Ollama installation is required. The backend must be deployed alongside companion/dialogue.py. Use one backend worker. For remote deployments use HTTPS and allow WebSocket messages up to 16 MiB.
* Native capture covers the client view, including visible PDF pages and editors. It never scrolls your desktop. Fit a complete PDF page to the window to analyze it all. Repeat on each desired PDF page. Unsupported surfaces, minimized windows, protected applications, black frames and secure desktops can fail. A frame may contain the rest of the application's visible panels. Frames are bounded to 32 megapixels in aggregate, resized within 3000 × 3000 each, with a maximum of eight tiles and 8 MiB total JPEG payload. Zoom or resize for very small text. Request timeout is 95 seconds for model generation and correction.

### Optional extended webpages

1. To analyze ordinary visible windows, skip this section. For offscreen material, open chrome://extensions or edge://extensions, turn on Developer mode, select **Load unpacked** and choose the project’s **page-extension** folder. Only install the supplied extension if you trust its debugger permission. Chromium may show a debugging notice during capture. The companion does not enable remote debugging.
2. In the tray, select **Pair / disconnect full-page extension**. Copy the temporary code, open a trusted regular HTTP or HTTPS page, click the extension icon, paste the code and select **Allow this page**. This creates a session on loopback port 17647. The code authenticates the extension and stays in memory. Do not share it. Pair again after navigation, closing the tab or restarting the companion.
3. Keep that tab in front and ask “Explain this entire webpage in Hinglish”. Only explicit requests for the entire page use the optional integration. Chromium captures ordered clips of the rendered layout without scrolling. It waits for layout stability and skips overly long pages (over 16000 CSS pixels high or 3000 wide). Infinite lists, nested scrolling, unloaded images and virtualized sections may be missing. Screen responses identify the available scope. Unsupported pages normally fall back to the visible window. A detected sensitive form stops sharing. Use **Disconnect** or select the tray pairing option again to close it.
4. If pairing fails, check the current code, tab permission, port availability and browser policy. Use normal visible analysis for restricted browser pages. For “Gemini unavailable”, check backend connectivity, the configured model and quota. A usage-limit message means to wait before retrying. For stale replies, focus the right chat and make a fresh analysis. For language misses check the input device and auto mode. Install the multilingual small model if missing and select it in the tray.

### Update, verify and distribute

Quit the previous tray and stop only this project's previous FastAPI server before updating later. Reuse an existing compatible Next dev server. For a local update in Windows PowerShell, run the following from the project folder.

~~~powershell
Set-Location 'D:\CHRONA\Chrona-ATC-Chrona-ke-chole'
$backend = if (Test-Path '.\backend-python\.venv\Scripts\python.exe') { '.\backend-python\.venv\Scripts\python.exe' } else { 'python.exe' }
& $backend -m pip install -r .\backend-python\requirements.txt
.\companion\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r .\companion\requirements.txt
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-Chrona.ps1
~~~

For a new machine use First installation below. For a packaged build, quit the running packaged app before replacing its generated folder.

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\companion\Build.ps1
.\companion\.venv\Scripts\python.exe -B .\companion\bundle.py
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-Chrona.ps1 -Packaged
~~~

Distribute companion/dist/ChronaAssistant.zip. Extract it and keep the entire folder intact. Run ChronaAssistant.exe with the updated service and paired website available. The ZIP includes the optional extension and setup files. Models, keys, credentials, consent and personal calibration remain per installation.

### Test evidence and source inventory

* 72 isolated backend tests and 21 desktop tests passed. The catalog test fixture isolates the optional Groq key so a developer's .env cannot trigger live review research during offline tests. check_mail_socket.py uses synthetic devices, browser presence and intercepted email delivery. Its optional --live-screen mode sent a generated algebra exercise through the signed socket to live Gemini, obtained x = 7, answered a Roman Hinglish text follow-up and verified no new chat messages. Separate live master tests used short English, Hindi and mixed prompts.
* Windows synthetic windows passed in Chrome, Edge, PDF viewers, Word, PowerPoint, VS Code and PowerShell. The Qt test verified identical pixels with and without the overlaid logo, window closure and visible fallback. Tests used one physical monitor at 125% scaling. Chromium's real extension worker captured three tiles and preserved scroll in a disposable test browser with a test-only fixture origin grant. The toolbar grant itself, physical multi-monitor setups, mixed DPI, private user material and actual Hindi microphone accuracy were not verified. Synthetic speech exercises covered Indian English and Hinglish and six wake-to-command runs. Browser and app checks verify capture separately from live Gemini. Do not infer that all applications or all voice commands were tested end to end.
* Backend added desktop_language.py, question_solver.py, screen_analysis.py and test_screen_analysis.py. Modified main.py, voice_sessions.py, companion_api.py, amazon_shopping.py, desktop_mail.py, check_mail_socket.py and test_amazon.py (fixture configuration only).
* Companion added dialogue.py, screen_capture.py, page_bridge.py, test_dialogue.py, check_apps.py, check_browser.py and check_window.py. Modified assistant.py, audio.py, speech_output.py, channel.py, check_pipeline.py, requirements.txt and bundle.py.
* Also modified frontend-next/components/Workspace.jsx, Setup-Assistant.ps1, Start-Chrona.ps1 and WINDOWS_ASSISTANT.md. Added page-extension/manifest.json, worker.js, popup.js and popup.html. Build.ps1 regenerates the PyInstaller spec and distribution artifacts.

## Using the updated companion

* Speak “Hey Chrona” or “Hey A T C”, or press Ctrl+F3. Ordinary unrelated desktop prompts start fresh. Their results still appear in the selected website history. Short contextual questions may reference the latest answer. Screen requests use the private flow above. For a follow-up say “last prompt” in your command, for example “Last prompt, give me a shorter example.” The current signed-in chat's last exchange is included for that request. Automatic cross-chat recall is disabled for desktop requests. Website chat keeps its original behaviour. Explicit replies to structured inputs, like a requested product link or an email approval, stay scoped to the active task.
* Windows speech is on by default. Mute on any answer immediately stops speech and keeps future replies silent. Unmute reads the current completed answer and re-enables future replies. Mute assistant in the tray separately disables activation. Windows speech uses locally installed voices. Install the desired speech language in Windows for better pronunciation.
* Ask for an email draft. Read it, click the Chrona logo, then say “Yes” or “No”. The logo starts a new voice capture. An unrelated command will not approve the draft. When prompted for an address, click the logo again and say “alice at example dot org”, or use Enter address to type it. With a spoken address the panel shows the interpreted address for eight seconds. Close or press Cancel during this window to prevent submission. The typed Send button submits directly. After submission, delivery cannot be undone.
* If needed, click Connect Gmail in the desktop response, use the same signed-in browser profile and authorize your Chrona email address on Google. Return to the draft panel and provide the requested input. Authorization uses the website's existing Gmail OAuth configuration. Keep the same chat active. A reply is bound to the signed-in owner, paired device, saved draft and revision. Each step expires in ten minutes. If a connection fails after submission, check Gmail Sent before retrying.
* Wake listening uses automatic gain, sherpa-onnx and a second local phonetic detector with brief local Whisper checks on candidate phrases. The server never receives microphone audio from this companion. To adapt “Hey Chrona” to your pronunciation, choose Calibrate Hey Chrona with my voice in the tray. Press Start countdown and say the phrase once during each of four prompts. Three patterns are matched against the fourth before saving. Only encrypted derived features are kept in %LOCALAPPDATA%\Chrona\Assistant\chrona-wake-v1.bin under your Windows user. Choose Delete Hey Chrona calibration to remove them. This is wake matching, not identity verification. Similar-sounding phrases can still activate the assistant.
* If wake misses persist, check Diagnostics for the live input level, gain and active detectors. A setup repair installs PocketSphinx if missing. When the tray is closed, run the following optional local tools from the project root. The first listens for 30 seconds with a countdown. The second requires a click to start training.

~~~powershell
.\companion\.venv\Scripts\python.exe -B companion\check_wake.py --guided
.\companion\.venv\Scripts\python.exe -B companion\personal_wake.py
~~~

## Upgrade this installation

This is the D:\CHRONA\Chrona-ATC-Chrona-ke-chole project. The running stack uses frontend-next, backend-python and companion. Keep the current .env, user profile, browser origin, Windows Credential Manager entry and database. No second set of AI keys is needed. An already updated running copy needs only a refresh of the signed-in tab.

For a later upgrade, quit the old tray app and stop your own old FastAPI and Next dev servers in their terminals before launching the new code. If started hidden, inspect the owners first. Stop only your confirmed old Chrona processes. The launcher reuses listening services. It does not hot-reload FastAPI or replace a running tray instance.

~~~powershell
Set-Location 'D:\CHRONA\Chrona-ATC-Chrona-ke-chole'
Get-NetTCPConnection -State Listen -LocalPort 3000,8000 | Select-Object LocalPort,OwningProcess
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Setup-Assistant.ps1 -RepairWake
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-Chrona.ps1
~~~

The repair uses the existing virtual environment, rechecks the archive SHA-256, restores model assets and atomically replaces the generated keyword list. It leaves Whisper weights and preferences alone. Start-Chrona checks both labels and triggers repair for the old single-label installation. Use -NoBrowser to reuse an open browser. Refresh that tab after an update.

## First installation only

### Windows 10 or 11 x64

Use Python 3.13 x64, Node.js 22 LTS, npm, the Microsoft Visual C++ x64 runtime and a reachable MongoDB. A GPU is optional. Skip packages already installed. Reopen PowerShell after installing programs.

~~~powershell
winget install -e --id Python.Python.3.13
winget install -e --id OpenJS.NodeJS.LTS
winget install -e --id Microsoft.VCRedist.2015+.x64
# Only for a new local database
winget install -e --id MongoDB.Server
~~~

~~~powershell
Set-Location 'D:\CHRONA\Chrona-ATC-Chrona-ke-chole'
python --version
node --version
python -m venv backend-python\.venv
.\backend-python\.venv\Scripts\python.exe -m pip install -r backend-python\requirements.txt
npm.cmd ci --prefix frontend-next
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Setup-Assistant.ps1
~~~

If backend dependencies are already installed in the active Python environment, skip the two backend environment commands. Setup creates companion\.venv, installs the pinned-range requirements and downloads the speech models. The one-command startup prefers backend-python\.venv when present. Keep the existing backend-python\.env and OAuth callback settings. The browser and companion never need a provider key.

For a fresh install configure backend-python\.env privately, for example

~~~ini
MONGODB_URI=mongodb://127.0.0.1:27017
MONGODB_DB=chrona_atc
PORT=8000
JWT_SECRET=replace-with-a-unique-random-secret-before-use
~~~

Keep the existing JWT_SECRET. For a fresh deployment generate a random value once. Leave CHRONO_LOCAL_DEMO_DB unset for persistent data. Configure GROQ_API_KEY on the server for the master agent, drafts, voice chat and public research. Existing GROQ_MASTER_MODEL, GROQ_MASTER_FALLBACK_MODEL, GROQ_WEB_SEARCH_MODEL, specialist models, GEMINI_API_KEY, Gmail OAuth and Amazon credentials remain server-side. Provider availability, quotas and charges depend on your configuration. There is no added provider. Login with Amazon and catalog access remain separate. See AMAZON_SETUP.md. Run a single FastAPI worker because the live presence hub and approval tickets are in memory.

The desktop uses http://127.0.0.1:8000 and opens http://localhost:3000 by default. Use the same browser profile and origin as before. For a trusted deployment set CHRONA_ASSISTANT_API and CHRONA_WEB_ORIGIN in the environment inherited by the tray app. Use HTTPS origins without paths, and proxy the device WebSocket and streaming presence. Changing API origin changes which Windows device credential is used. Never put secrets into URL parameters.

## Microphone, models and pairing

1. In Windows 11, open Settings → Privacy & security → Microphone. Allow microphone access and desktop apps. On Windows 10 use Settings → Privacy → Microphone. Check input and level in System → Sound. The tray can select a specific input. Re-select it after a device rename.
2. Sign into Chrona in your normal browser. For a new pairing only, select Pair browser from the tray, enter the ten-character code in Chrona Settings and approve the correct account on this PC. Existing pairings survive upgrades using the same Windows user, installation data and browser origin.
3. Turn on Enable on this PC. For both phrases, also turn on Listen locally in Settings and Allow local wake listening on this PC in the tray. Ctrl+F3 can operate with wake off. Mute disables both. Quit stops the companion. Logout, revoked access, Windows lock and lost presence stop listening. Minimized tabs work while the browser keeps the lease live. Refresh a discarded tab. Reconnect is automatic when possible.
4. The default is the configured Chrona chat. An explicit old cloud opt-out prompts before sending text. Offline Q&A only (Ollama) is optional and intentionally local, without tools or shared chat. It still needs the paired browser for activation. Only that mode needs a running local Ollama and a local model such as qwen2.5:3b. CHRONA_OLLAMA_MODEL overrides that name.
5. Model files live in %LOCALAPPDATA%\Chrona\Assistant\models. Setup downloads the multilingual small model by default. The commands below repair an installation, then show optional alternatives. Run the command for the model you want and choose that installed model in Speech model. Quit and restart after repairing missing weights.

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Setup-Assistant.ps1 -Model small
.\companion\.venv\Scripts\python.exe companion\models.py --speech tiny --skip-wake
.\companion\.venv\Scripts\python.exe companion\models.py --speech base --skip-wake
.\companion\.venv\Scripts\python.exe companion\assistant.py --check-models --model small
~~~

The small model needs more disk, memory and CPU. Select base for lower latency on slower computers. Use auto, hi or en in Speech language. Do not install a second always-on transcription service.

## Check the actual microphone

* Select Diagnostics. Inspect paired/backend state, provider configuration, selected open input, native rate, input level, local speech model, keyword state and last activation. A configured key is not a successful live request. The engine returns a label and no calibrated confidence probability.
* Close the answer panel first. In a quiet room select Calibrate and stay quiet for about two seconds. This sets a floor for speech endpointing. Select Test both wake phrases. During its 30 seconds say “Hey Chrona”, then “Hey ATC”, then “Hey A T C” separately with a second between them. Check separate detection times. Wake testing does not route detected commands or save audio. Avoid using the shortcut during this test.
* If the level is zero, check the device, hardware mute, exclusive access and Windows permissions. Try the default input or reselect the mic. The tray sensitivity value is multiplied by 100. Start at 18, lower toward 12 if phrases are missed, or raise it for false wakes. Adjust End silence (1000 ms default), No-speech timeout and Maximum command length separately.
* After testing ends, focus a signed-in conversation and minimize the browser. From Explorer, VS Code and Word try “Hey Chrona, what is supervised learning?”, “Hey ATC, last prompt, give me an example of that”, “Hey A T C, open Notepad”, Ctrl+F3 followed by “Delhi ka weather batao”, and “Hey Chrona, Notepad kholo”. Check for one response per command. Repeat with a pinned answer, then with music playing. Try “Hey Siri”, “Hey Tony” and “Hey Corona” without issuing commands.
* Test unplug/replug and sleep/resume, then lock, unlock, logout and reconnect. Confirm mic closure on lock and logout. If the Windows audio host does not re-enumerate inputs, restart the tray app. A busy shortcut can be changed in the tray. For browser sleeping, check the browser's sleeping-tab exceptions and reconnect to Chrona. A short renewal grace is expected when the last tab closes.
* Verify the logo in light and dark apps on every display at 100%, 125% and 150%. Try Copy, Pin, hover, Close, Escape, automatic timeout, long answers, code and comparison scrolling. These physical observations cannot be inferred from a unit test.

## Daily use and safety

Focus the Chrona chat you want, then switch to another program. A new desktop conversation can start from a blank workspace. Other signed-in tabs can stay open. During a browser send or ambiguous selection, finish the browser turn and focus the desired chat. The active chat is the destination for new turns. Only explicit follow-ups use prior discussion. Unsaved text, selected files and edits stay in the browser. Select Open in Chrona to open the owner-checked chat and, where applicable, the matching dialog. Browser handoff requires the same signed-in browser profile. Attachments, Gmail delivery, OAuth and system operations require explicit interaction. A file is never silently selected.

Try “Compare two Amazon products”. Use Add input to type an exact model or paste a full Amazon.in product URL. Repeat for the second. You may also supply it through that same browser chat. Use Cancel, “stop”, “leave it” or “rehne do” to cancel the comparison. Closing the panel dismisses it. Pending comparison input expires after 15 minutes. Use names if a short URL or ASIN cannot be resolved. Check sources yourself. Public evidence can be incomplete. Chrona does not scrape Amazon product pages. Catalog, enabled account and approval rules still apply. Search links and citations require a user click. Product data is transient. A reopened shopping turn restores its reference and eligible links, not the whole live catalog response.

Audio is held locally in short memory buffers. Local actions go through a constrained registry. Spoken requests for chat are sent as text through the paired channel and become history under the same account. Explicit follow-up context and the current request can go to your configured providers. Research sends the requested query to the web research provider. Local Google searches open an encoded query in your browser. Product cards may fetch size-limited images over HTTPS from approved Amazon image hosts. Embedded Markdown cannot load resources. Copy writes only when clicked. Paste requires explicit input. The local launcher can open the installed Spotify app. Spotify playback and OAuth remain in the website add-on. For local files choose a music folder and say “Play Guzarish song”.

## Architecture and diagnosis

The old local default selected Ollama and its cloud switch used a one-off raw Groq stream. That route skipped the authenticated website coordinator, history, add-on gates and specialist routing. Both entry points now use main.chat_service. The browser uses HTTP JSON. Desktop replies now complete as a unit so that only checked prose is displayed. Screen analysis uses a separate read-only path on the same authenticated socket. A rejected router JSON response can fall back to a guarded text answer. Tool permissions remain outside model output.

The browser posts an authenticated renewable presence stream with per-tab selection, focus time and busy state. The server associates the device key with its owner, checks membership, reloads current user settings and selects the most recently focused live tab. The assistant claims a per-device turn ID, guards conversation revisions and appends a pair. Browser saves carry a revision to protect simultaneous desktop replies. Desktop events refresh history without replaying a typed Spotify command. Turn IDs expire after a day. Long sessions renew at about 100 seconds. Closing the last browser stream has six seconds of grace. A disconnected turn can require a fresh request. Check history before retrying.

The installed pairing and both opt-ins were enabled. The default input enumerated as a 44.1 kHz Intel microphone array. The old generated file contained seven HEY_CHRONA paths and zero HEY_ATC paths. Both US synthetic voices already detected Chrona in isolation. A concrete reactivation defect was an infinite audio cooldown after capture that only dismissal cleared. A visible or pinned answer prevented another wake, while the shortcut used a different entry path. The old standby message was set before microphone startup. This does not identify the cause of every miss on the physical microphone.

The model remains the local sherpa-onnx GigaSpeech keyword spotter. The checksum-checked archive supplies the int8 network, decoder, SentencePiece model and token vocabulary. Twenty validated token paths include both independent labels, spaced letters and acoustic variants observed on SAPI, including Indian English. Similar pronunciations can still false-trigger. A single mono input and streaming soxr resampler feed 16 kHz frames to one reusable spotter. A short rolling buffer retains up to 2.4 seconds of command pre-roll during wake listening. Whisper and local VAD run after activation. Wake prefixes are trimmed only on the wake path. A short cooldown re-arms after completion, including while a popup is visible. The tray reports listening only once audio frames arrive. The shortcut, labels and input replies share a turn handler.

## Website feature inventory

| Website capability | Desktop voice support | Integration method | Status | Verification |
|---|---|---|---|---|
| General chat, Q&A and contextual follow-ups | Yes | Shared guard, master, explicit last prompt, configured fallback | Integrated | Live isolated question, follow-up, JSON recovery, automated deltas |
| Code, math, translation, summaries and explanations | Yes | Same general model and Markdown renderer | Integrated | Shared routing and render tests, content quality varies |
| Browser history, personalization and active conversation | Yes | Owner selection, revision-guarded storage and presence updates | Integrated | Context, duplicate, conflict, cross-account, tab and browser checks |
| Web search, current information and research | Yes | Existing Groq browser search tool, explicit local search shortcuts | Integrated | Live public Python homepage, weather routing fixture |
| Amazon product search, refinements, details, recommendations, variants | Yes | Shared shopping service, account gate, trusted thumbnails and links | Integrated subject to access | Offline catalog and browser suites |
| Amazon product comparison | Yes | Shared comparison state and review search, popup table | Integrated subject to evidence | Two-step voice/browser fixture with mocked providers |
| YouTube notes and downloads | Yes | Spoken request plus pasted link or website tool | Integrated and handoff | Mock notes, link prompt, no live download |
| Resume, PDF, DOCX, TXT analysis | Yes | Current resume context or Resume dialog and file attachment | Handoff for files | Routing tested, no live Gemini assessment |
| Image check | Yes | Image dialog in selected workspace | Handoff | Routing tested, no live image inference |
| Drafts, edits, recipient, Gmail | Yes | Shared drafting, logo reply, one-use permission, existing Gmail sender | Integrated with browser OAuth | Isolated send, approval, expiry, replay and OAuth navigation tests |
| Agent list, profile, theme, add-ons, authentication and settings | Yes | Signed-in page handoff, account changes manual | Integrated navigation | Auth and pairing tested, visual settings remain manual |
| Notepad launch, local media | Yes | Fixed local app and user-selected audio directory | Integrated | Real command classification, silent WAV playback |
| Apps, calculator, screenshots, volume, file operations, lock and power | With review | Existing deterministic planner and owner-bound approval ticket | Browser confirmation, note writing requires manual continuation | Approval checks, no destructive execution |
| Website microphone and speech controls | Equivalent input | Local Whisper and activation, browser Speak remains available | Spoken replies with persistent mute | SAPI memory-stream test and local mic calibration |
| Spotify | Launch app only | Local Windows catalog | Playback stays in the website | Local command recognition and installed-name resolution |
| Reminders and dedicated task scheduling | No standalone scheduling service found | Existing chat can help draft a plan | No scheduled execution | Inventory only |

The older Express/static frontend and Electron operator are separate entry points. No parallel authentication system or legacy wake listener is started. Question photos are handled by the authenticated chat route. The separate image-check dialog is for classification.

## Earlier companion test record

The earlier isolated checks covered 67 backend and 15 desktop tests. Windows SAPI rendered speech into memory. A native Qt test exercised the logo click, scoped Yes, address preview and cancellation. Six US English synthetic wake-plus-command cases reached the expected Notepad route. Gmail navigation used a substitute consent page. Gmail delivery used isolated test doubles. These checks did not send a real message. The personal wake matcher was also tested on two synthetic voices with local encrypted template round-trips. Physical performance depends on the microphone, noise and pronunciation.

### Earlier baseline and repeatable commands

* 59 isolated backend tests passed, including 43 voice, pairing and Spotify tests and 16 Amazon tests. 13 desktop tests passed. These include fake input loss/recovery, the original artwork hash, direction changes, size bounds, inert Markdown, links, Copy, Pin, Close and expiry. Provider and account fixtures are isolated. The Next production build and three browser suites passed, including signed desktop deltas to browser history, two tabs, logout, disable, re-enable, reconnect, manual Spotify and Amazon. The Amazon suite needs a running Next page at 3000 with its offline fixture. The signed browser suite was run before the final presence grant recheck. The browser suites use synthetic accounts and external API fixtures.
* A live provider run used synthetic questions and an in-memory user. Web and desktop returned equivalent definitions of supervised learning. The desktop definition arrived in 1.14 s. The follow-up recovered after two model JSON errors and returned a spam-filter example in 3.82 s with 64 callback events including resets. Public web research returned the Python homepage in 3.07 s in a separate run. These are observations, not latency guarantees.
* The original ATC and spaced ATC baseline missed 4/4 US voice samples. The final spotter hit 18/18 clear positives and 17/18 with synthetic 20 dB noise at each of thresholds 0.12 and 0.18, with 0/36 sampled negatives per condition. A fast noisy Chrona sample was missed. A clear run took 2.55 s of keyword test time over 195.5 s of generated clips including silence, stopping at the first hit in positive clips. This is not a continuous CPU reading.
* Two Windows en-IN voices yielded 12/12 target detections and 0/6 negative detections. All eight English and Hinglish Notepad phrases routed to Notepad. Weather and shopping transcriptions remained approximate. Six US wake-plus-command fixtures passed the resampler, spotter, VAD, Whisper and route check. The independent Hindi text tests do not establish natural spoken Hindi accuracy.
* A real Windows hotkey registration with posted events passed. Simulated lock, disarm and late-result rejection passed. A silent WAV reached playback without a success card. A hidden Qt warm test over ten dispatched activations measured 0.64–2.09 ms to the listening state. Physical display latency, GPU frame rate, real mic recall, multi-monitor DPI, sleep, hardware removal, live Gmail, production OAuth playback/catalog and other real user sessions were not certified. The unsigned PyInstaller build, packaged logo check and --check-models exited successfully.

Run these from the project root. Use the backend interpreter with test dependencies installed. For the isolated TestClient and browser suites install mongomock, httpx, Playwright, websockets and Chromium if absent. Quit the tray before check_session.py so it can register Ctrl+F3. It plays a silent local fixture. No recording is needed for synthetic tests.

~~~powershell
Set-Location 'D:\CHRONA\Chrona-ATC-Chrona-ke-chole'
Push-Location backend-python
python -B -m unittest test_voice_sessions test_desktop_mail test_companion test_spotify
python -B check_mail_socket.py
python -B -c "import os,unittest,test_amazon;os.environ['GROQ_API_KEY']='';unittest.main(module=test_amazon)"
Pop-Location
Push-Location companion
.\.venv\Scripts\python.exe -B -m unittest test_assistant
.\.venv\Scripts\python.exe -B check_voice.py
.\.venv\Scripts\python.exe -B check_speech.py
.\.venv\Scripts\python.exe -B check_speech.py --india
.\.venv\Scripts\python.exe -B check_pipeline.py
.\.venv\Scripts\python.exe -B check_session.py
Pop-Location
~~~

The --india diagnostic requires installed Microsoft Heera and Ravi OneCore voices. If they are missing, install English (India) text-to-speech via Windows language options, or use the tray test. For Playwright first stop the 3000 dev instance before building into .next. Run the Amazon check after restarting the stack.

~~~powershell
Push-Location frontend-next
npm.cmd run build
python -B tests/assistant_browser.py
python -B tests/spotify_browser.py
Pop-Location
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-Chrona.ps1 -NoBrowser
Push-Location frontend-next
python -B -c "import os,sys,runpy;sys.path.insert(0,'../backend-python');import test_amazon;os.environ['GROQ_API_KEY']='';runpy.run_path('tests/amazon_browser.py',run_name='__main__')"
Pop-Location
~~~

## Build, run and distribute

Quit any running packaged instance first. Run these from the project root. Use -Packaged instead of launching a second tray app. A packaged process can also be launched directly with the final command when the servers are already running.

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\companion\Build.ps1
.\companion\dist\ChronaAssistant\ChronaAssistant.exe --check-models
.\companion\.venv\Scripts\python.exe companion\bundle.py
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-Chrona.ps1 -Packaged
.\companion\dist\ChronaAssistant\ChronaAssistant.exe
~~~

The output is a directory application. Keep _internal next to the executable. Extract companion\dist\ChronaAssistant.zip on another PC, run the included Setup-Assistant.ps1 from the extracted ChronaAssistant directory to provision the user's local speech models, then start the EXE. The bundle contains the companion and notices only. The upgraded backend and website must be available separately. Never ship account data, local preferences, .env or device credentials. This build is unsigned. Test in a clean Windows account and review the notices before distribution.

## Troubleshooting

* No AI answer — Check http://127.0.0.1:8000/api/health and the server's existing provider configuration, quotas and network. A JSON rejection can require an additional text completion. If you see an Ollama error, turn off Offline Q&A only or run your chosen local model. No Ollama process is needed for normal chat.
* Stale history or wrong chat — Focus the desired signed-in chat. Wait for previous sends to finish. Check that the correct Next project owns 3000 and this FastAPI owns 8000. Restart an old backend if the launcher rejects its schema. Use one worker and a reachable persistent database.
* Wake model error — Quit the tray, run -RepairWake, then --check-models. For missing packages or weights use full Setup. For audio failures check Windows input levels, consent and microphone choice. The keyboard shortcut can still activate if the wake model fails and local speech works.
* Missing paired status — Check the browser profile and protocol, Windows account, endpoint and database first. A 403 can indicate a revoked grant or wrong account. Pair again only when a valid pairing no longer exists.
* No listing or unreadable comparison — Enable Amazon for this user. Supply canonical Amazon.in links, not third-party redirects. Try precise model names or your own specifications when public evidence is missing.

## Files changed in this upgrade

* Additional voice update files include backend-python/desktop_mail.py, backend-python/test_desktop_mail.py, backend-python/check_mail_socket.py, frontend-next/tests/companion_gmail.py and companion/{personal_wake.py, phonetic.py, wake.dict, wake.list, speech_output.py, check_voice.py, check_wake.py, requirements.txt, Build.ps1, bundle.py, answer_view.py}.
* Backend — backend-python/main.py, companion_api.py, amazon_shopping.py, desktop_agent/security.py and new voice_sessions.py and test_voice_sessions.py.
* Web — frontend-next/components/DesktopAssistant.jsx, frontend-next/components/Workspace.jsx and frontend-next/tests/assistant_browser.py.
* Desktop — companion/assistant.py, audio.py, channel.py, core.py, models.py, overlay.py, check_speech.py, check_pipeline.py, check_session.py, test_assistant.py and new answer_view.py.
* Operations — Setup-Assistant.ps1, Start-Chrona.ps1 and WINDOWS_ASSISTANT.md. Regenerated local keywords and wake model assets, Next build output, PyInstaller spec, logs, build directory, dist executable and distribution ZIP are generated files. The original logo, main style and animation code, .env, credentials and manual Spotify source were preserved.

### Dependencies and redistribution

* [sherpa-onnx keyword spotting](https://k2-fsa.github.io/sherpa/onnx/kws/pretrained_models/index.html) and the [official GigaSpeech archive](https://github.com/k2-fsa/sherpa-onnx/releases/tag/kws-models). Its bundled README declares Apache License 2.0. Keep the model notice. Verify separate training data and downstream licensing obligations before redistribution.
* [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and [Whisper base weights](https://huggingface.co/Systran/faster-whisper-base) use MIT terms. Check terms for your own Ollama model. [Ollama chat](https://docs.ollama.com/api/chat) streams from loopback.
* [Qt for Python licensing](https://doc.qt.io/qtforpython-6/licenses.html) requires compliance with the applicable LGPL/GPL or commercial terms. Preserve replaceable runtime libraries and all required notices. Review Qt Multimedia codecs, Unidecode and Mutagen GPL licenses and the other bundled dependencies before shipping outside private development. This unsigned build does not grant redistribution rights.
* The embedded Chrona WebP is the supplied original with SHA-256 5db33bef9cdc63214f14f9f5565025d43c8ec5fdf0aae1d28c9012fbfd705c82. Keep your rights to the logo and branding separate from third-party software.
