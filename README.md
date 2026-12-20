# J.A.R.V.I.S. — a laptop assistant powered by Claude

**Live interface:** https://aayushkaushik512-debug.github.io/jarvis/

A voice-first assistant modelled on Tony Stark's JARVIS. It talks with you, sees your screen, remembers your projects and deadlines, controls your laptop, and speaks up on its own when something needs your attention.

The brain (`server.py`) runs on your laptop, because that's the only place that can open your apps and files. The live site and `http://127.0.0.1:8765` are two ways to open the same interface.

## Capabilities

| Capability | Try saying |
|---|---|
| Voice conversation, interruptible | "Jarvis…" then talk. "Jarvis, stop" cuts it off mid-sentence. English, Hindi or Hinglish |
| Screen awareness | "What's this error on my screen?" · "Explain this graph" |
| Camera | Press **Show** and hold up a whiteboard or object: "What am I showing you?" |
| App control | "Open VS Code" · "Open Spotify" |
| Web and research | "Research the latest gut microbiome papers and save a summary" (live web search with sources) |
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
2. Create an API key at https://console.anthropic.com. Usage is billed to that account.
3. Download this repo (Code → Download ZIP) and unzip it.
4. In the folder: `pip install -r requirements.txt`
5. Start it:
   - **Windows:** double-click `start-jarvis.bat` (it asks for your key).
   - **macOS/Linux:** `./start-jarvis.sh`
6. Chrome opens `http://127.0.0.1:8765`. Allow the microphone and say **"Jarvis"**.

**Using the live site:** while `server.py` is running, open https://aayushkaushik512-debug.github.io/jarvis/ and paste the pairing code printed in the terminal (it's also in `~/Jarvis/.pairing_code`). If Chrome asks to allow access to devices on your local network, choose Allow.

## Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | Required |
| `JARVIS_THINKING_BUDGET` | `2048` | Thinking tokens per step. `4096` = deeper but slower; `0` = off |
| `JARVIS_MODEL` | `claude-sonnet-5-5` | Claude model |
| `JARVIS_WEB_SEARCH` | `1` | Live web research (`0` to turn off) |
| `JARVIS_OWNER` | `sir` | What Jarvis calls you |
| `JARVIS_PORT` | `8765` | Local port |

Set one permanently on Windows: `setx JARVIS_THINKING_BUDGET 4096` (then open a new terminal).

## Start with Windows automatically

Press Win+R, type `shell:startup`, and put a shortcut to `start-jarvis.bat` there. Set the key once with `setx ANTHROPIC_API_KEY "sk-ant-..."` so it doesn't ask each time.

## Safety design

- The core only listens on 127.0.0.1, accepts requests only from its own page and this GitHub Pages site, and requires the pairing code. Nothing on the internet can send it commands.
- Shell commands, moving files, typing and locking the screen wait for your spoken or clicked "yes". Dangerous commands (formatting, recursive deletes, shutdown) are refused.
- Payments, purchases, transfers and typing passwords or OTPs are left out on purpose. Jarvis opens the page and you finish that step yourself, so a misheard word can't spend your money.
- Memory is a plain file you can read or delete: `~/Jarvis/memory.json`.
- Never commit your API key.

## Not included yet

Gmail and Google Calendar (need Google sign-in setup), smart-home devices and always-on camera monitoring.
