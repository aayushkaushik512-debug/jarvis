# J.A.R.V.I.S. — your personal voice assistant (free, powered by Google Gemini)

There are two versions:

| | **Online** (any phone or computer) | **Laptop** (controls your PC) |
|---|---|---|
| Open it | **https://aayushkaushik512-debug.github.io/jarvis/** | run `server.py`, then http://127.0.0.1:8765 |
| Install | Nothing | Python + `pip install -r requirements.txt` |
| Who can use it | Anyone, with their own free Gemini key | You, on your laptop |
| Voice | Tap-to-talk, or hands-free "Jarvis" | Hands-free "Jarvis" from any tab or app |
| Sees | Phone/laptop camera, shared screen (computers) | Webcam + whole screen automatically |
| Does | Chat, research with sources, memory, deadlines, timers, links to tap (YouTube, maps, calls, messages) | All of that plus opening apps and files, volume, brightness, typing, commands |

## Online version (phone or computer)

1. Open **https://aayushkaushik512-debug.github.io/jarvis/** in Chrome.
2. Get a free key at https://aistudio.google.com/api-keys (sign in with Google → **Create API key**, no card).
3. Paste it, type your name, tap **Activate J.A.R.V.I.S.**
4. Tap the reactor and speak (tap again to send right away). Or turn on **Hands-free** and say "Jarvis…".

- Your key, memory and chat are stored **only in your browser** and sent **only to Google**. On a shared device, use ⚙ → Change / remove key.
- On a phone, add it to your home screen (Chrome menu → **Add to Home screen**) so it opens like an app.
- Phones pause web pages in the background, so keep Jarvis open on screen while you use it. Hands-free keeps the screen awake; tap-to-talk is smoothest on phones.
- ⚙ Settings: model, thinking budget (0 = fastest), pause length, follow-up time, clear memory.

## Laptop version

A voice-first assistant modelled on Tony Stark's JARVIS. It talks with you, sees your screen, remembers your projects and deadlines, controls your laptop, and speaks up on its own when something needs your attention.

It runs on **Google Gemini's free tier**, so you don't have to pay for an API key. The brain (`server.py`) runs on your laptop, because that's the only place that can open your apps and files. `http://127.0.0.1:8765` and https://aayushkaushik512-debug.github.io/jarvis/laptop.html are two ways to open its interface.

### Laptop capabilities

| Capability | Try saying |
|---|---|
| Background listening | Uses your laptop's microphone, so "Jarvis…" works from any tab, any app, or with the browser minimised |
| Natural Hinglish conversation | Replies in Hinglish with Chrome's natural Google Hindi voice. Long sentences stay whole (it waits for a real pause). After a reply, keep talking for 12 seconds without saying "Jarvis" again. "Jarvis, stop" interrupts |
| Always-on vision | Camera and screen are attached to every command: "What am I holding?" · "What's this error on my screen?" · "How do I look?" |
| App control | "Open VS Code" · "Open Spotify" |
| Web research | "Research the latest gut microbiome papers" — answers with sources via Google Search |
| File management | "Find my bioinformatics assignment" · "Read that PDF and summarise it" · "Move all PDFs in Downloads into Documents/Papers" (asks first) |
| Document creation | "Write a lab report outline and save it" → saved in `~/Jarvis/Documents` and opened |
| Study support | "Quiz me on Unit 3 of probability, one question at a time" · "Start a 45-minute study session" |
| Coding help | "Run my tests" · "git status in my project folder" (asks first) |
| Long-term memory | "Remember I prefer short answers" · "Forget that" |
| Projects / where you left off | "I'm working on the oncotripsy paper" → opens its files, tells you where you stopped, mentions its deadlines |
| Deadlines and proactive alerts | "My P&S exam is on 5 Jan at 10 am" → warned a day, 3 hours and 30 minutes before. Low-battery warnings too |
| Background tasks | Timers, "Tell me when the dataset finishes downloading" |
| Laptop controls | Volume, mute, brightness, play/pause, next track, system status |
| Typing | "Type 'meeting at 5' into this window" (asks first) |
| Dashboard | Side panels show system status, approvals, timers, deadlines, projects |

Deep thinking is on by default (`JARVIS_THINKING_BUDGET=2048`), so Jarvis reasons step by step before multi-step tasks.

## Setup (about 5 minutes)

1. Install Python 3.10+ and Chrome (or Edge).
2. Get a **free** API key: go to https://aistudio.google.com/api-keys, sign in with your Google account, and click **Create API key**. No card needed. It starts with `AIza`.
3. Download this repo (Code → Download ZIP) and unzip it.
4. In the folder: `pip install -r requirements.txt`
5. Start it:
   - **Windows:** double-click `start-jarvis.bat` (it asks for your key).
   - **macOS/Linux:** `./start-jarvis.sh`
6. Chrome opens `http://127.0.0.1:8765`. Click **Activate J.A.R.V.I.S.** once (Chrome needs one click before a page can talk), then say **"Jarvis"** from any tab.

**Keep the Jarvis tab open** — it can sit in the background. To stop Chrome from freezing it after a while: Chrome Settings → Performance → "Always keep these sites active" → add `127.0.0.1`. If the tab is closed, Jarvis still listens and answers with the laptop's Windows voice.

**Using the laptop interface from GitHub:** while `server.py` is running, open https://aayushkaushik512-debug.github.io/jarvis/laptop.html and paste the pairing code printed in the terminal (it's also in `~/Jarvis/.pairing_code`). If Chrome asks to allow access to devices on your local network, choose Allow.

## Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | — | Required. Free, from aistudio.google.com |
| `JARVIS_THINKING_BUDGET` | `2048` | Thinking tokens per step. Higher = deeper but slower; `0` = off; `-1` = automatic |
| `JARVIS_MODEL` | `gemini-3.5-flash-lite` | Gemini model (free tier) |
| `JARVIS_FALLBACK_MODELS` | `gemini-flash-lite-latest,gemini-flash-latest,gemini-3.5-flash` | Tried automatically when the main model is busy (503) or retired |
| `JARVIS_WEB_SEARCH` | `1` | Web research with Google Search (`0` to turn off) |
| `JARVIS_BACKGROUND_VOICE` | `1` | Listen through the laptop mic in any tab (`0` = only in the Jarvis tab) |
| `JARVIS_VISION` | `1` | Camera + screen with every command (`0` = off; camera light goes off) |
| `JARVIS_VOICE_LANG` | `en-IN` | Speech recognition language. `en-IN` understands Hinglish |
| `JARVIS_LAPTOP_VOICE` | `0` | `1` = always use the Windows voice instead of the browser's Google Hindi voice |
| `JARVIS_PAUSE` | `1.6` | Seconds of quiet that end a sentence. Raise to `2.2` if it still cuts you off |
| `JARVIS_MIC_THRESHOLD` | `260` | Mic sensitivity. Lower (e.g. `150`) if it misses you; higher (e.g. `500`) in a noisy room |
| `JARVIS_FOLLOWUP` | `12` | Seconds it keeps listening after a reply without "Jarvis" (`0` = always need "Jarvis") |
| `JARVIS_VOICE` | — | Windows voice used when no Jarvis tab is open, e.g. `Ravi`, `David` |
| `JARVIS_OWNER` | `sir` | What Jarvis calls you |
| `JARVIS_PORT` | `8765` | Local port |

The **Background listening** and **Vision** switches in the interface turn these on and off while it runs.

**Privacy:** with vision on, the camera stays on (its light will be lit) and a webcam photo plus a screenshot go to Google Gemini with each command. Turn Vision off when you don't want that.

Set one permanently on Windows: `setx GEMINI_API_KEY "AIza..."` (then open a new terminal).

## About the free tier

Google's free Gemini tier has daily and per-minute limits. For personal use that's usually plenty; if Jarvis says it hit the limit, wait a minute and try again. The limits reset each day.

## Start with Windows automatically

Press Win+R, type `shell:startup`, and put a shortcut to `start-jarvis.bat` there. Set the key once with `setx GEMINI_API_KEY "AIza..."` so it doesn't ask each time.

## Safety design

- The core only listens on 127.0.0.1, accepts requests only from its own page and this GitHub Pages site, and requires the pairing code. Nothing on the internet can send it commands.
- Shell commands, moving files, typing and locking the screen wait for your spoken or clicked "yes". Dangerous commands (formatting, recursive deletes, shutdown) are refused.
- Payments, purchases, transfers and typing passwords or OTPs are left out on purpose. Jarvis opens the page and you finish that step yourself, so a misheard word can't spend your money.
- Memory is a plain file you can read or delete: `~/Jarvis/memory.json`.
- Never commit your API key.

## Not included yet

Gmail and Google Calendar (need extra sign-in setup) and smart-home devices.
