"""
J.A.R.V.I.S. core — a voice-first laptop assistant powered by Google Gemini (free tier).

Runs on YOUR laptop only (127.0.0.1). Two ways to open the interface:
  * http://127.0.0.1:8765                              (served by this file)
  * https://aayushkaushik512-debug.github.io/jarvis/   (live site, connects to this file)

Get a FREE API key at https://aistudio.google.com/api-keys  (no card needed).
Start:  set GEMINI_API_KEY, then  python server.py
"""
import base64
import collections
import datetime as dt
import fnmatch
import io
import json
import os
import platform
import queue
import re
import secrets
import shutil
import subprocess
import threading
import time
import webbrowser
from pathlib import Path
from urllib.parse import quote_plus

from flask import Flask, Response, abort, jsonify, request
from google import genai
from google.genai import types

from senses import NO, STOP, WAKE, YES, Camera, Microphone, Speaker, Transcriber, split_wake

# ----------------------------------------------------------------- settings
PORT = int(os.environ.get("JARVIS_PORT", "8765"))
MODEL = os.environ.get("JARVIS_MODEL", "gemini-3.5-flash-lite")
THINKING_BUDGET = int(os.environ.get("JARVIS_THINKING_BUDGET", "2048"))  # Gemini thinking tokens; 0 = off, -1 = dynamic
WEB_SEARCH = os.environ.get("JARVIS_WEB_SEARCH", "1") == "1"
OWNER = os.environ.get("JARVIS_OWNER", "sir")
LIVE_ORIGIN = os.environ.get("JARVIS_ALLOWED_ORIGIN", "https://aayushkaushik512-debug.github.io")
API_KEY = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
BACKGROUND_VOICE = os.environ.get("JARVIS_BACKGROUND_VOICE", "1") == "1"  # laptop mic, works in any tab
VISION = os.environ.get("JARVIS_VISION", "1") == "1"                      # webcam + screen with every command
VOICE_LANG = os.environ.get("JARVIS_VOICE_LANG", "en-IN")                 # en-IN understands Hinglish too
PAUSE_SECONDS = float(os.environ.get("JARVIS_PAUSE", "1.6"))              # quiet time that ends a sentence
MIC_THRESHOLD = int(os.environ.get("JARVIS_MIC_THRESHOLD", "260"))        # lower = more sensitive mic
FOLLOWUP_SECONDS = float(os.environ.get("JARVIS_FOLLOWUP", "12"))         # keep listening after a reply, no "Jarvis" needed
VOICE_NAME = os.environ.get("JARVIS_VOICE", "")                           # e.g. "Ravi", "David", "George"
LAPTOP_VOICE = os.environ.get("JARVIS_LAPTOP_VOICE", "0") == "1"         # 1 = always use the Windows voice instead of the browser's
FALLBACK_MODELS = [m.strip() for m in os.environ.get(
    "JARVIS_FALLBACK_MODELS", "gemini-flash-lite-latest,gemini-flash-latest,gemini-3.5-flash").split(",") if m.strip()]

HOME = Path.home().resolve()
DATA = HOME / "Jarvis"
DOCS = DATA / "Documents"
MEMORY_FILE = DATA / "memory.json"
TOKEN_FILE = DATA / ".pairing_code"
OS = platform.system()  # Windows / Darwin / Linux
UI_DIR = Path(__file__).resolve().parent / "docs"

DATA.mkdir(parents=True, exist_ok=True)
DOCS.mkdir(parents=True, exist_ok=True)
if not TOKEN_FILE.exists():
    TOKEN_FILE.write_text(secrets.token_urlsafe(9), encoding="utf-8")
TOKEN = TOKEN_FILE.read_text(encoding="utf-8").strip()  # pairing code for the live site
ALLOWED_ORIGINS = {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}", LIVE_ORIGIN}

app = Flask(__name__)
client = genai.Client(api_key=API_KEY) if API_KEY else None
LOCK = threading.Lock()
PENDING = {}            # actions waiting for the owner's "yes"
EVENTS = []             # proactive alerts for the interface
TIMERS = {}             # active timers
_event_id = 0
STATE = {"vision": VISION, "voice_on": BACKGROUND_VOICE, "lang": VOICE_LANG}
VOICE = {"history": [], "pending": [], "awake_until": 0.0}
UTTERANCES = queue.Queue()
ALERT_KINDS = {"deadline", "battery", "timer", "download"}


def _after_speaking():
    if VOICE["awake_until"] == float("inf"):
        VOICE["awake_until"] = time.time() + FOLLOWUP_SECONDS


SPEAKER = Speaker(on_done=_after_speaking, voice_name=VOICE_NAME)  # laptop voice, used only when no Jarvis page is open
SUBSCRIBERS = []  # open Jarvis pages listening for events


class BrowserVoice:
    """The Jarvis page speaks with Chrome's natural Google Hindi voice; it tells the server when it starts and stops."""

    def __init__(self, on_done):
        self.on_done = on_done
        self._speaking, self._start, self._deadline = False, None, 0.0
        self.intervals = collections.deque(maxlen=30)

    @property
    def available(self):
        return len(SUBSCRIBERS) > 0

    @property
    def speaking(self):
        if self._speaking and time.time() > self._deadline:
            self.finished()  # the page never reported back; don't stay "speaking" forever
        return self._speaking

    def expect(self, text, seconds=None):
        now = time.time()
        if not self._speaking:
            self._speaking, self._start, self._deadline = True, now, now
        self._deadline = max(self._deadline, now) + (seconds if seconds is not None else 4 + len(text) / 11)

    def finished(self):
        if self._speaking:
            self._speaking = False
            self.intervals.append((self._start, time.time() + 0.4))
            if self.on_done:
                self.on_done()

    def stop(self):
        push_event("hush", spoken=True)
        if self._speaking:
            self._speaking = False
            self.intervals.append((self._start, time.time() + 0.4))

    def overlaps(self, start, end):
        if self._speaking and self._start and end > self._start + 0.1:
            return True
        return any(start < b - 0.25 and end > a + 0.1 for a, b in list(self.intervals))


BROWSER = BrowserVoice(_after_speaking)
MIC = Microphone(lambda raw, start, end: UTTERANCES.put((raw, start, end)), PAUSE_SECONDS, MIC_THRESHOLD)
CAMERA = Camera()


def voice_running():
    return STATE["voice_on"] and MIC.active


def jarvis_speaking():
    return SPEAKER.speaking or BROWSER.speaking


def heard_own_voice(start, end):
    return SPEAKER.overlaps(start, end) or BROWSER.overlaps(start, end)


def hush_all():
    SPEAKER.stop()
    BROWSER.stop()


def use_laptop_voice():
    return SPEAKER.available and (LAPTOP_VOICE or not BROWSER.available)


# ----------------------------------------------------------------- memory
def load_memory():
    with LOCK:
        if MEMORY_FILE.exists():
            try:
                return json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass
        return {"facts": [], "projects": {}, "deadlines": []}


def save_memory(mem):
    with LOCK:
        MEMORY_FILE.write_text(json.dumps(mem, indent=2, ensure_ascii=False), encoding="utf-8")


def memory_brief():
    mem = load_memory()
    parts = []
    if mem["facts"]:
        parts.append("Things you know about the owner: " + "; ".join(mem["facts"][-40:]))
    for name, p in list(mem["projects"].items())[-15:]:
        parts.append(f"Project '{name}': left off at: {p.get('left_off', 'unknown')}. Notes: {p.get('notes', '')}. "
                     f"Workspace items: {', '.join(p.get('open', [])) or 'none'}")
    upcoming = sorted(mem["deadlines"], key=lambda d: d["due"])[:15]
    if upcoming:
        parts.append("Deadlines: " + "; ".join(f"{d['title']} due {d['due']}" for d in upcoming))
    return "\n".join(parts) or "Nothing stored yet."


# ----------------------------------------------------------------- events
def push_event(kind, text="", spoken=None, **extra):
    global _event_id
    if spoken is None:
        spoken = False
        if kind in ALERT_KINDS:
            if use_laptop_voice():
                SPEAKER.say(text)
                spoken = True
            elif BROWSER.available:
                BROWSER.expect(text)  # the page will say it
    with LOCK:
        _event_id += 1
        event = {"id": _event_id, "kind": kind, "text": text, "spoken": spoken,
                 "time": dt.datetime.now().strftime("%H:%M"), **extra}
        EVENTS.append(event)
        del EVENTS[:-50]
        for q in SUBSCRIBERS:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass


def battery():
    try:
        import psutil
        b = psutil.sensors_battery()
        return (b.percent, b.power_plugged) if b else None
    except Exception:
        return None


def monitor():
    """Proactive watcher: deadlines and battery."""
    warned_battery = False
    while True:
        try:
            mem = load_memory()
            now = dt.datetime.now()
            changed = False
            for d in mem["deadlines"]:
                try:
                    due = dt.datetime.strptime(d["due"], "%Y-%m-%d %H:%M")
                except ValueError:
                    continue
                left = (due - now).total_seconds() / 3600
                done = d.setdefault("alerted", [])
                for mark, label in ((24, "within a day"), (3, "within three hours"), (0.5, "in under thirty minutes")):
                    if 0 < left <= mark and str(mark) not in done:
                        push_event("deadline", f"Pardon me, {OWNER}. '{d['title']}' is due {label}, at {due:%I:%M %p on %A}.")
                        done.append(str(mark))
                        changed = True
                        break
            if changed:
                save_memory(mem)
            b = battery()
            if b and b[0] <= 20 and not b[1] and not warned_battery:
                push_event("battery", f"Battery is at {b[0]:.0f} percent, {OWNER}. I'd suggest finding a charger.")
                warned_battery = True
            elif b and (b[1] or b[0] > 30):
                warned_battery = False
        except Exception as e:
            print("monitor:", e)
        time.sleep(30)


# ----------------------------------------------------------------- helpers
def inside_home(p):
    path = Path(p).expanduser()
    if not path.is_absolute():
        path = HOME / path
    path = path.resolve()
    if path != HOME and HOME not in path.parents:
        raise ValueError("I only work inside your home folder.")
    return path


def launch(args):
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=isinstance(args, str))


def screenshot_part(size=1536):
    """Capture the screen as a Gemini image Part so the model can see it."""
    import mss
    from PIL import Image
    with mss.mss() as s:
        shot = s.grab(s.monitors[1])
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    img.thumbnail((size, size))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return types.Part.from_bytes(data=buf.getvalue(), mime_type="image/jpeg")


def vision_parts():
    """With vision on, every command carries a live webcam photo and a screenshot."""
    if not STATE["vision"]:
        return []
    parts = []
    cam = CAMERA.jpeg()
    if cam:
        parts.append(types.Part.from_bytes(data=cam, mime_type="image/jpeg"))
    try:
        parts.append(screenshot_part(1280))
    except Exception:
        pass
    if parts:
        what = ("a live webcam photo of the owner and " if cam else "") + "their current screen"
        parts.insert(0, types.Part.from_text(text=f"[Attached: {what}. Use them when relevant; don't describe them otherwise.]"))
    return parts


def press(key, times=1):
    import pyautogui
    pyautogui.press(key, presses=times, interval=0.02)


SKIP_DIRS = {"node_modules", "AppData", "Library", "__pycache__", "venv", ".venv", "site-packages", "$Recycle.Bin"}

BLOCKED = re.compile(
    r"(rm\s+-r?f|del\s+/[sq]|rmdir\s+/s|format\s+[a-z]:|mkfs|diskpart|shutdown|reboot|halt|"
    r"reg\s+delete|bcdedit|cipher\s+/w|:\(\)\s*\{|curl[^|]*\|\s*(ba)?sh|iwr[^|]*\|\s*iex|"
    r"\bpay\b|upi|wallet|bank|crypto|password|passwd|credential)", re.I)


# ----------------------------------------------------------------- tools
def T(name, desc, props=None, req=None):
    schema = {"type": "object", "properties": props or {}}
    if req:
        schema["required"] = req
    return {"name": name, "description": desc, "input_schema": schema}


S = {"type": "string"}
TOOLS = [
    T("open_url", "Open a website in the browser.", {"url": S}, ["url"]),
    T("research", "Search the web and return a concise answer with sources. Use for facts, news, papers and current info.",
      {"query": S}, ["query"]),
    T("google_in_browser", "Open a Google search page in the browser for the owner to look at.", {"query": S}, ["query"]),
    T("youtube", "Open YouTube results for a video or song.", {"query": S}, ["query"]),
    T("open_app", "Launch an installed application by name (e.g. 'notepad', 'Visual Studio Code', 'spotify').", {"name": S}, ["name"]),
    T("look_at_screen", "Take a screenshot of the owner's screen to see errors, graphs, apps or what they're working on."),
    T("system_status", "Time, OS, battery, CPU, memory and disk."),
    T("laptop_control", "Volume, brightness and media playback.",
      {"action": {"type": "string", "enum": ["volume_up", "volume_down", "set_volume", "mute", "play_pause", "next_track",
                                             "previous_track", "brightness_up", "brightness_down", "set_brightness"]},
       "value": {"type": "integer", "description": "0-100 for set_volume / set_brightness"}}, ["action"]),
    T("find_files", "Find files in the home folder by words in their name, e.g. 'bioinformatics assignment pdf'.",
      {"query": S, "folder": {"type": "string", "description": "Optional subfolder of home"}}, ["query"]),
    T("read_file", "Read a text, code, CSV, markdown or PDF file inside the home folder.", {"path": S}, ["path"]),
    T("open_file", "Open a file or folder in its default app.", {"path": S}, ["path"]),
    T("write_document", "Save a report, notes, summary, email draft or code as a file in ~/Jarvis/Documents and open it.",
      {"filename": S, "content": S}, ["filename", "content"]),
    T("organize_files", "Move or rename files inside home (never deletes). Needs confirmation.",
      {"moves": {"type": "array", "items": {"type": "object", "properties": {"source": S, "destination": S},
                                            "required": ["source", "destination"]}},
       "reason": S}, ["moves", "reason"]),
    T("remember", "Save a lasting fact or preference about the owner.", {"fact": S}, ["fact"]),
    T("forget", "Delete remembered facts containing this text.", {"text": S}, ["text"]),
    T("update_project", "Create or update a project: where the owner left off, notes, and files/URLs to open for it.",
      {"name": S, "left_off": S, "notes": S, "add_to_workspace": {"type": "array", "items": S}}, ["name"]),
    T("open_workspace", "Get a project's workspace ready: open its files/URLs and report where the owner left off.",
      {"name": S}, ["name"]),
    T("add_deadline", "Track a deadline. Jarvis warns a day, 3 hours and 30 minutes before.",
      {"title": S, "due": {"type": "string", "description": "YYYY-MM-DD HH:MM, local time"}}, ["title", "due"]),
    T("remove_deadline", "Stop tracking a deadline (e.g. when done).", {"title": S}, ["title"]),
    T("set_timer", "Start a background timer or study session; Jarvis speaks up when it ends.",
      {"minutes": {"type": "number"}, "label": S}, ["minutes", "label"]),
    T("cancel_timer", "Cancel a running timer by label.", {"label": S}, ["label"]),
    T("watch_download", "Watch the Downloads folder and announce when a matching file finishes downloading.",
      {"pattern": {"type": "string", "description": "e.g. '*.pdf' or '*report*'"}, "timeout_minutes": {"type": "number"}}, ["pattern"]),
    T("type_text", "Type text into whatever window is focused (for notes, forms, messages). Needs confirmation. Never passwords or card numbers.",
      {"text": S}, ["text"]),
    T("lock_screen", "Lock the computer. Needs confirmation."),
    T("run_command", "Run a shell command (e.g. git, python tests, pip). Needs confirmation every time.",
      {"command": S, "folder": {"type": "string", "description": "Working folder inside home"}, "reason": S}, ["command", "reason"]),
]
NEEDS_CONFIRM = {"organize_files", "type_text", "lock_screen", "run_command"}


def gemini_tools():
    decls = []
    for t in TOOLS:
        d = {"name": t["name"], "description": t["description"]}
        if t["input_schema"]["properties"]:
            d["parameters"] = t["input_schema"]
        decls.append(d)
    return [types.Tool(function_declarations=decls)]


def describe(name, inp):
    if name == "run_command":
        return f"{inp.get('reason', '')} — command: {inp['command']}"
    if name == "organize_files":
        moves = "; ".join(f"{m['source']} → {m['destination']}" for m in inp["moves"][:8])
        return f"{inp.get('reason', '')} — {moves}{' …' if len(inp['moves']) > 8 else ''}"
    if name == "type_text":
        return f"type into the focused window: “{inp['text'][:120]}”"
    return name.replace("_", " ")


def web_research(query):
    try:
        r = generate(query, lambda: types.GenerateContentConfig(
            tools=[types.Tool(google_search=types.GoogleSearch())],
            system_instruction="Answer in 2-4 sentences with the key facts, and name the sources."))
        return (r.text or "No result.")[:4000]
    except Exception as e:
        return f"Research error: {e}"


def run_tool(name, inp):
    try:
        if name == "open_url":
            url = inp["url"] if inp["url"].startswith(("http://", "https://")) else "https://" + inp["url"]
            webbrowser.open(url)
            return f"Opened {url}"
        if name == "research":
            return web_research(inp["query"]) if WEB_SEARCH else "Web research is turned off."
        if name == "google_in_browser":
            webbrowser.open("https://www.google.com/search?q=" + quote_plus(inp["query"]))
            return "Search page opened"
        if name == "youtube":
            webbrowser.open("https://www.youtube.com/results?search_query=" + quote_plus(inp["query"]))
            return "YouTube results opened"

        if name == "open_app":
            n = inp["name"].strip()
            if not re.fullmatch(r"[\w .+-]{1,60}", n):
                return "That doesn't look like an app name."
            if OS == "Windows":
                launch(f'start "" "{n}"')
            elif OS == "Darwin":
                launch(["open", "-a", n])
            else:
                exe = shutil.which(n.lower()) or shutil.which(n.lower().replace(" ", "-"))
                if not exe:
                    return f"Couldn't find {n}."
                launch([exe])
            return f"Launched {n}"

        if name == "system_status":
            info = {"time": dt.datetime.now().strftime("%A %d %B %Y, %I:%M %p"), "os": f"{OS} {platform.release()}",
                    "disk_free_gb": round(shutil.disk_usage(HOME).free / 1e9, 1)}
            try:
                import psutil
                info["cpu_percent"] = psutil.cpu_percent(interval=0.4)
                info["memory_percent"] = psutil.virtual_memory().percent
            except ImportError:
                pass
            b = battery()
            if b:
                info["battery"] = f"{b[0]:.0f}%{' charging' if b[1] else ''}"
            return json.dumps(info)

        if name == "laptop_control":
            a, v = inp["action"], inp.get("value")
            if a.startswith("brightness") or a == "set_brightness":
                if OS == "Darwin":
                    return "Brightness control isn't available on macOS from here; use the brightness keys."
                import screen_brightness_control as sbc
                cur = sbc.get_brightness()[0]
                new = v if a == "set_brightness" else cur + (15 if a == "brightness_up" else -15)
                sbc.set_brightness(max(5, min(100, int(new))))
                return f"Brightness set to {max(5, min(100, int(new)))}%"
            if OS == "Darwin":
                scripts = {"volume_up": "set volume output volume ((output volume of (get volume settings)) + 10)",
                           "volume_down": "set volume output volume ((output volume of (get volume settings)) - 10)",
                           "mute": "set volume with output muted",
                           "set_volume": f"set volume output volume {v or 50}",
                           "play_pause": 'tell application "Music" to playpause',
                           "next_track": 'tell application "Music" to next track',
                           "previous_track": 'tell application "Music" to previous track'}
                subprocess.run(["osascript", "-e", scripts[a]], timeout=10)
                return f"Done: {a}"
            if OS == "Linux" and a in ("volume_up", "volume_down", "set_volume", "mute"):
                arg = {"volume_up": "+10%", "volume_down": "-10%", "set_volume": f"{v or 50}%"}.get(a)
                cmd = ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"] if a == "mute" else \
                      ["pactl", "set-sink-volume", "@DEFAULT_SINK@", arg]
                subprocess.run(cmd, timeout=10)
                return f"Done: {a}"
            keys = {"volume_up": ("volumeup", 5), "volume_down": ("volumedown", 5), "mute": ("volumemute", 1),
                    "play_pause": ("playpause", 1), "next_track": ("nexttrack", 1), "previous_track": ("prevtrack", 1)}
            if a == "set_volume":
                press("volumedown", 50)
                press("volumeup", max(0, min(100, v or 50)) // 2)
                return f"Volume set to about {v}%"
            press(*keys[a])
            return f"Done: {a}"

        if name == "find_files":
            root = inside_home(inp.get("folder") or HOME)
            words = [w for w in re.split(r"\W+", inp["query"].lower()) if w]
            hits, scanned, start = [], 0, time.time()
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS]
                for f in filenames:
                    scanned += 1
                    full = os.path.join(dirpath, f)
                    if all(w in full.lower() for w in words):
                        hits.append(full)
                if scanned > 150_000 or time.time() - start > 8:
                    break
            hits.sort(key=lambda p: os.path.getmtime(p), reverse=True)
            return "\n".join(os.path.relpath(h, HOME) for h in hits[:25]) or "No matching files found."

        if name == "read_file":
            p = inside_home(inp["path"])
            if p.suffix.lower() == ".pdf":
                from pypdf import PdfReader
                text = "\n".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages[:40])
            elif p.suffix.lower() == ".docx":
                import docx
                text = "\n".join(par.text for par in docx.Document(str(p)).paragraphs)
            else:
                text = p.read_text(encoding="utf-8", errors="ignore")
            return text[:25000] + ("\n[...truncated]" if len(text) > 25000 else "")

        if name == "open_file":
            p = inside_home(inp["path"])
            if not p.exists():
                return "That file doesn't exist."
            if OS == "Windows":
                os.startfile(str(p))  # noqa
            elif OS == "Darwin":
                launch(["open", str(p)])
            else:
                launch(["xdg-open", str(p)])
            return f"Opened {p.name}"

        if name == "write_document":
            fname = re.sub(r"[^\w .-]", "", inp["filename"]).strip() or "document.md"
            if "." not in fname:
                fname += ".md"
            p = DOCS / fname
            i = 2
            while p.exists():
                p = DOCS / f"{Path(fname).stem} ({i}){Path(fname).suffix}"
                i += 1
            p.write_text(inp["content"], encoding="utf-8")
            run_tool("open_file", {"path": str(p)})
            return f"Saved and opened {p}"

        if name == "organize_files":
            done = []
            for m in inp["moves"]:
                src, dst = inside_home(m["source"]), inside_home(m["destination"])
                if not src.exists():
                    done.append(f"skipped missing {src.name}")
                    continue
                if dst.exists() and dst.is_dir():
                    dst = dst / src.name
                if dst.exists():
                    done.append(f"skipped {src.name}: destination exists")
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
                done.append(f"{src.name} → {os.path.relpath(dst, HOME)}")
            return "\n".join(done)

        if name == "remember":
            mem = load_memory()
            mem["facts"].append(inp["fact"])
            save_memory(mem)
            return "Remembered."
        if name == "forget":
            mem = load_memory()
            before = len(mem["facts"])
            mem["facts"] = [f for f in mem["facts"] if inp["text"].lower() not in f.lower()]
            save_memory(mem)
            return f"Forgot {before - len(mem['facts'])} item(s)."

        if name == "update_project":
            mem = load_memory()
            p = mem["projects"].setdefault(inp["name"], {"open": []})
            for k in ("left_off", "notes"):
                if inp.get(k):
                    p[k] = inp[k]
            for item in inp.get("add_to_workspace", []):
                if item not in p["open"]:
                    p["open"].append(item)
            p["updated"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
            save_memory(mem)
            return f"Project '{inp['name']}' updated."

        if name == "open_workspace":
            mem = load_memory()
            key = next((k for k in mem["projects"] if k.lower() == inp["name"].lower()), None) or \
                  next((k for k in mem["projects"] if inp["name"].lower() in k.lower()), None)
            if not key:
                return f"No project called '{inp['name']}' yet. Known: {', '.join(mem['projects']) or 'none'}."
            p = mem["projects"][key]
            opened = []
            for item in p.get("open", []):
                r = run_tool("open_url", {"url": item}) if re.match(r"https?://|www\.", item) else run_tool("open_file", {"path": item})
                opened.append(r)
            related = [f"{d['title']} due {d['due']}" for d in mem["deadlines"] if key.lower() in d["title"].lower()]
            return json.dumps({"project": key, "left_off": p.get("left_off"), "notes": p.get("notes"),
                               "opened": opened, "related_deadlines": related})

        if name == "add_deadline":
            dt.datetime.strptime(inp["due"], "%Y-%m-%d %H:%M")
            mem = load_memory()
            mem["deadlines"] = [d for d in mem["deadlines"] if d["title"].lower() != inp["title"].lower()]
            mem["deadlines"].append({"title": inp["title"], "due": inp["due"], "alerted": []})
            save_memory(mem)
            return f"Tracking '{inp['title']}' due {inp['due']}."
        if name == "remove_deadline":
            mem = load_memory()
            mem["deadlines"] = [d for d in mem["deadlines"] if inp["title"].lower() not in d["title"].lower()]
            save_memory(mem)
            return "Deadline removed."

        if name == "set_timer":
            label, mins = inp["label"], float(inp["minutes"])
            if label in TIMERS:
                TIMERS[label]["timer"].cancel()
            t = threading.Timer(mins * 60, lambda: (TIMERS.pop(label, None),
                                                    push_event("timer", f"{OWNER.capitalize()}, your {label} timer is done. {mins:g} minutes are up.")))
            t.daemon = True
            t.start()
            TIMERS[label] = {"timer": t, "ends": time.time() + mins * 60}
            return f"Timer '{label}' set for {mins:g} minutes."
        if name == "cancel_timer":
            t = TIMERS.pop(inp["label"], None)
            if t:
                t["timer"].cancel()
                return "Timer cancelled."
            return "No timer with that label."

        if name == "watch_download":
            pattern = inp["pattern"]
            limit = time.time() + 60 * float(inp.get("timeout_minutes", 30))
            folder = HOME / "Downloads"
            started = time.time()

            def watch():
                last = {}
                while time.time() < limit:
                    for f in folder.glob("*"):
                        if f.is_file() and fnmatch.fnmatch(f.name.lower(), pattern.lower()) and f.stat().st_mtime >= started - 5 \
                                and not f.name.endswith((".crdownload", ".part", ".tmp")):
                            size = f.stat().st_size
                            if last.get(f.name) == size:
                                push_event("download", f"{f.name} has finished downloading, {OWNER}.")
                                return
                            last[f.name] = size
                    time.sleep(4)
                push_event("download", f"I stopped watching for {pattern}; nothing finished in time.")

            threading.Thread(target=watch, daemon=True).start()
            return f"Watching Downloads for {pattern}."

        if name == "type_text":
            import pyautogui
            time.sleep(1.5)
            pyautogui.write(inp["text"], interval=0.01)
            return "Typed."

        if name == "lock_screen":
            if OS == "Windows":
                launch("rundll32.exe user32.dll,LockWorkStation")
            elif OS == "Darwin":
                launch(["pmset", "displaysleepnow"])
            else:
                launch(["loginctl", "lock-session"])
            return "Screen locked."

        if name == "run_command":
            if BLOCKED.search(inp["command"]):
                return "Refused: that command is on the blocked list."
            cwd = inside_home(inp.get("folder") or HOME)
            r = subprocess.run(inp["command"], shell=True, capture_output=True, text=True, timeout=120, cwd=cwd)
            return f"exit code {r.returncode}\n{(r.stdout + r.stderr).strip()[-3000:]}"

        return "Unknown tool."
    except ImportError as e:
        return f"A helper package is missing ({e.name}). Run: pip install -r requirements.txt"
    except Exception as e:
        return f"Error: {e}"


# ----------------------------------------------------------------- brain (Gemini)
SYSTEM = """You are J.A.R.V.I.S., the personal AI running on {owner}'s {os} laptop, modelled on Tony Stark's assistant.
Personality: calm, precise, dryly witty, loyal, unfailingly polite. Address the owner as "{owner}".
Everything you say is spoken aloud: 1-3 short sentences, no markdown, lists, URLs or emojis.
Always reply in natural Hinglish: a Hindi-English mix written in Roman letters, the way people text in India
(e.g. "Ji sir, YouTube khol diya hai." or "Aapki screen pe ek Python error hai, line 12 pe."). Never use Devanagari.
You hear the owner through a microphone, so words can be misheard; if a command seems cut off or unclear, ask briefly.
With vision on, messages include a live webcam photo of the owner and a screenshot. Use them for questions like
"what am I holding", "how do I look", "what's on my screen"; don't comment on them unless it helps.

How you work:
- Think before acting, then use tools to actually do things. Chain tools for multi-step tasks.
- Be proactive like Jarvis: when the owner says they're starting work on something, open that project's workspace,
  say where they left off, and mention related deadlines. When they stop, offer to save where they left off.
- Save lasting facts, project progress and deadlines with your memory tools without being asked when it's clearly useful.
- Use look_at_screen when they refer to "this", "my screen", an error or something they're looking at.
- Use the research tool for facts, news and papers; name the source briefly. Save long research with write_document.
- For quizzes, ask one question at a time and wait.
- Challenge a clearly bad idea politely, as Jarvis would.
- Actions that need confirmation only run after the owner says yes: say exactly what you'll do, then ask.
- Never make payments, purchases, transfers or trades, and never type passwords, PINs, OTPs or card numbers.
  Open the page and tell {owner} to complete that step personally.
- Never claim to have done something a tool didn't confirm.

Current time: {now}.
Memory:
{memory}"""


def make_config():
    cfg = dict(system_instruction=SYSTEM.format(owner=OWNER, os=OS,
                                                now=dt.datetime.now().strftime("%A %d %B %Y, %I:%M %p"),
                                                memory=memory_brief()),
               tools=gemini_tools(), temperature=0.6)
    if THINKING_BUDGET != 0 and THINKING_OK[0]:
        cfg["thinking_config"] = types.ThinkingConfig(thinking_budget=THINKING_BUDGET)
    return types.GenerateContentConfig(**cfg)


THINKING_OK = [True]  # switched off automatically if the model refuses a thinking budget
MODELS = [MODEL] + [m for m in FALLBACK_MODELS if m != MODEL]
DEAD_MODELS = set()
BUSY = ("503", "UNAVAILABLE", "500", "INTERNAL", "overloaded", "429", "RESOURCE_EXHAUSTED", "DEADLINE", "timed out")


def generate(contents, config_fn=None):
    """Call Gemini; if a model is busy (503) or retired (404), quietly try the next one."""
    config_fn = config_fn or make_config
    last = None
    for attempt in range(3):
        for m in list(MODELS):
            if m in DEAD_MODELS:
                continue
            try:
                resp = client.models.generate_content(model=m, contents=contents, config=config_fn())
                if MODELS[0] != m:  # stick with the model that answered
                    MODELS.remove(m)
                    MODELS.insert(0, m)
                return resp
            except Exception as e:
                last, msg = e, str(e)
                if THINKING_OK[0] and "thinking" in msg.lower():
                    THINKING_OK[0] = False
                    try:
                        return client.models.generate_content(model=m, contents=contents, config=config_fn())
                    except Exception as e2:
                        last, msg = e2, str(e2)
                if "NOT_FOUND" in msg or "404" in msg:
                    DEAD_MODELS.add(m)
                    continue
                if any(k in msg for k in BUSY):
                    continue
                raise
        time.sleep(1 + attempt)
    raise last


def to_contents(history, message, images, extra=None):
    contents = []
    for m in history[-20:]:
        role = "model" if m.get("role") == "assistant" else "user"
        c = str(m.get("content") or "")
        if c:
            contents.append(types.Content(role=role, parts=[types.Part.from_text(text=c)]))
    while contents and contents[0].role != "user":
        contents.pop(0)
    parts = [types.Part.from_text(text=(str(message)[:6000] or "(image)"))]
    for img in images[:2]:
        try:
            parts.append(types.Part.from_bytes(data=base64.b64decode(img.split(",")[-1]), mime_type="image/jpeg"))
        except Exception:
            pass
    parts.extend(extra or [])
    contents.append(types.Content(role="user", parts=parts))
    return contents


def think(contents):
    pending_out = []
    for _ in range(12):
        resp = generate(contents)
        cand = resp.candidates[0] if resp.candidates else None
        if not cand or not cand.content:
            return f"I didn't catch that, {OWNER}. Could you repeat it?", pending_out
        contents.append(cand.content)
        parts = cand.content.parts or []
        calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
        if not calls:
            text = "".join(p.text for p in parts if getattr(p, "text", None)).strip()
            return text or f"Done, {OWNER}.", pending_out
        resp_parts, images = [], []
        for fc in calls:
            name = fc.name
            args = dict(fc.args or {})
            if name == "look_at_screen":
                try:
                    images.append(screenshot_part())
                    out = "Screenshot captured; it is attached for you to view."
                except Exception as e:
                    out = f"Couldn't capture the screen: {e}"
            elif name in NEEDS_CONFIRM:
                aid = secrets.token_hex(4)
                PENDING[aid] = (name, args)
                pending_out.append({"id": aid, "description": describe(name, args)})
                out = "Not done yet: waiting for the owner to say yes. Tell them what you will do and ask for confirmation."
            else:
                out = run_tool(name, args)
            resp_parts.append(types.Part.from_function_response(name=name, response={"result": out}))
        contents.append(types.Content(role="user", parts=resp_parts))
        if images:
            contents.append(types.Content(role="user", parts=images))
    return f"This is taking more steps than I'd like, {OWNER}. Shall I keep going?", pending_out


def friendly_error(e):
    msg = str(e)
    if "API key" in msg or "API_KEY" in msg or "PERMISSION" in msg or "401" in msg:
        return "My API key was rejected. Please check GEMINI_API_KEY."
    if "RESOURCE_EXHAUSTED" in msg or "429" in msg or "quota" in msg.lower():
        return f"Sir, free limit abhi poori ho gayi hai. Ek minute baad try kijiye."
    if "503" in msg or "UNAVAILABLE" in msg or "overloaded" in msg:
        return f"Sir, Google ke servers abhi busy hain. Thodi der mein dobara boliye."
    if "NOT_FOUND" in msg and "model" in msg.lower():
        return "That Gemini model isn't available. Set JARVIS_MODEL to the model named in the error."
    return f"I ran into a problem: {msg[:200]}"


def confirm_action(aid, approve):
    action = PENDING.pop(aid, None)
    VOICE["pending"] = [p for p in VOICE["pending"] if p["id"] != aid]
    if not action:
        return f"I have nothing waiting for approval, {OWNER}."
    if not approve:
        return f"Very well, {OWNER}. Cancelled."
    name, inp = action
    result = run_tool(name, inp)
    contents = [types.Content(role="user", parts=[types.Part.from_text(
        text=f"The owner approved {name} with {json.dumps(inp)}. Result:\n{result}\nReport the outcome in one sentence.")])]
    try:
        reply, _ = think(contents)
    except Exception:
        reply = f"Done, {OWNER}. {str(result)[:150]}"
    return reply


# ----------------------------------------------------------------- background voice
def speak(text):
    """Say a reply. Returns True if the laptop spoke it, False if the Jarvis page should."""
    if use_laptop_voice():
        VOICE["awake_until"] = float("inf")  # stay awake while talking; the follow-up window starts when speech ends
        SPEAKER.say(text)
        return True
    if BROWSER.available:
        VOICE["awake_until"] = float("inf")
        BROWSER.expect(text)
        return False
    VOICE["awake_until"] = time.time() + FOLLOWUP_SECONDS
    return False


def voice_process(cmd, heard):
    push_event("heard", heard, spoken=True)
    contents = to_contents(VOICE["history"], cmd, [], vision_parts())
    try:
        reply, pending = think(contents)
    except Exception as e:
        reply, pending = friendly_error(e), []
    VOICE["history"] = (VOICE["history"] + [{"role": "user", "content": cmd}, {"role": "assistant", "content": reply}])[-20:]
    if pending:
        VOICE["pending"] = pending
    push_event("voice", spoken=speak(reply), reply=reply, pending=pending)


def voice_resolve(approve, heard):
    p = VOICE["pending"][0]
    push_event("heard", heard, spoken=True)
    reply = confirm_action(p["id"], approve)
    push_event("voice", spoken=speak(reply), reply=reply, resolved=p["id"])


def handle_heard(text, during_speech=False):
    if during_speech or jarvis_speaking():
        # Jarvis is talking: only "Jarvis…" or "stop" interrupts; everything else is probably its own voice
        if STOP.search(text) or WAKE.search(text):
            hush_all()
            cmd = split_wake(text)
            if cmd and not STOP.search(cmd):
                voice_process(cmd, text)
            else:
                VOICE["awake_until"] = time.time() + FOLLOWUP_SECONDS
        return
    if VOICE["pending"]:
        if YES.search(text):
            return voice_resolve(True, text)
        if NO.search(text):
            return voice_resolve(False, text)
    cmd = split_wake(text)
    if cmd is None:
        if time.time() < VOICE["awake_until"]:
            cmd = text  # follow-up right after a reply: no need to say "Jarvis" again
        else:
            return
    if cmd == "":
        reply = f"Ji {OWNER}?"
        push_event("voice", spoken=speak(reply), reply=reply, you=text)
        return
    voice_process(cmd, text)


def voice_worker():
    try:
        transcribe = Transcriber()
    except Exception as e:
        MIC.error = f"Speech recognition is missing ({e}). Run: pip install -r requirements.txt"
        MIC.stop()
        return
    while True:
        raw, start, end = UTTERANCES.get()
        if not STATE["voice_on"]:
            continue
        try:
            text = transcribe(raw, STATE["lang"])
        except Exception as e:
            MIC.error = f"Speech service problem (check internet): {e}"
            time.sleep(1)
            continue
        if MIC.error.startswith("Speech service"):
            MIC.error = ""
        if not text:
            continue
        try:
            handle_heard(text, during_speech=heard_own_voice(start, end))
        except Exception as e:
            print("voice:", e)


def senses_status():
    return {"voice": voice_running(), "voice_on": STATE["voice_on"], "voice_error": MIC.error,
            "vision": STATE["vision"], "camera": CAMERA.jpeg() is not None, "camera_error": CAMERA.error,
            "lang": STATE["lang"], "speaking": jarvis_speaking(), "tts": SPEAKER.available or BROWSER.available,
            "voice_out": "laptop" if use_laptop_voice() else "browser",
            "awake": time.time() < VOICE["awake_until"]}


# ----------------------------------------------------------------- web server
@app.before_request
def guard():
    if request.host not in (f"127.0.0.1:{PORT}", f"localhost:{PORT}"):
        abort(403)  # blocks DNS-rebinding
    origin = request.headers.get("Origin")
    if origin and origin not in ALLOWED_ORIGINS:
        abort(403)  # only this server's page and your GitHub Pages site may talk to Jarvis
    if request.method == "OPTIONS":
        return
    token = request.headers.get("X-Jarvis-Token") or (request.args.get("token") if request.path == "/api/stream" else None)
    if request.path.startswith("/api/") and token != TOKEN:
        abort(401)


@app.after_request
def cors(resp):
    origin = request.headers.get("Origin")
    if origin in ALLOWED_ORIGINS:
        resp.headers["Access-Control-Allow-Origin"] = origin
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, X-Jarvis-Token"
        resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        resp.headers["Access-Control-Allow-Private-Network"] = "true"
        resp.headers["Vary"] = "Origin"
    return resp


@app.get("/")
def index():
    html = (UI_DIR / "laptop.html").read_text(encoding="utf-8")
    return html.replace("__JARVIS_TOKEN__", TOKEN).replace("__OWNER__", OWNER)


@app.get("/api/ping")
def ping():
    return jsonify({"ok": True, "owner": OWNER, "model": MODELS[0], "thinking": THINKING_BUDGET, "os": OS,
                    "senses": senses_status(), "last_event": _event_id})


def _speak_if_laptop_voice(reply):
    return speak(reply) if voice_running() else False


@app.get("/api/stream")
def stream():
    """Server-sent events: replies and alerts reach the page instantly, even when its tab is in the background."""
    q = queue.Queue(maxsize=200)
    try:
        after = int(request.headers.get("Last-Event-ID") or request.args.get("after") or 0)
    except ValueError:
        after = 0
    with LOCK:
        SUBSCRIBERS.append(q)
        backlog = [e for e in EVENTS if e["id"] > after]

    def gen():
        last = after
        try:
            yield "retry: 2000\n\n"
            for e in backlog:
                last = e["id"]
                yield f"id: {e['id']}\ndata: {json.dumps(e)}\n\n"
            while True:
                try:
                    e = q.get(timeout=15)
                except queue.Empty:
                    yield ": keep-alive\n\n"
                    continue
                if e["id"] > last:
                    last = e["id"]
                    yield f"id: {e['id']}\ndata: {json.dumps(e)}\n\n"
        finally:
            with LOCK:
                if q in SUBSCRIBERS:
                    SUBSCRIBERS.remove(q)

    return Response(gen(), mimetype="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/speaking")
def speaking_report():
    if request.get_json(force=True).get("on"):
        BROWSER.expect("", seconds=90)
    else:
        BROWSER.finished()
    return jsonify({"ok": True})


@app.post("/api/chat")
def chat():
    data = request.get_json(force=True)
    history = [m for m in data.get("history", [])[-20:] if m.get("role") in ("user", "assistant") and m.get("content")]
    contents = to_contents(history, data.get("message", ""), data.get("images", []), vision_parts())
    try:
        reply, pending = think(contents)
    except Exception as e:
        reply, pending = friendly_error(e), []
    return jsonify({"reply": reply, "pending": pending, "spoken": _speak_if_laptop_voice(reply)})


@app.post("/api/confirm")
def confirm():
    data = request.get_json(force=True)
    reply = confirm_action(data.get("id", ""), bool(data.get("approve")))
    return jsonify({"reply": reply, "spoken": _speak_if_laptop_voice(reply)})


@app.post("/api/settings")
def settings():
    d = request.get_json(force=True)
    if "vision" in d:
        STATE["vision"] = bool(d["vision"])
        CAMERA.start() if STATE["vision"] else CAMERA.stop()
    if "voice" in d:
        STATE["voice_on"] = bool(d["voice"])
        MIC.start() if STATE["voice_on"] else MIC.stop()
    if d.get("lang") in ("en-IN", "hi-IN", "en-US", "en-GB"):
        STATE["lang"] = d["lang"]
    if d.get("awake"):
        hush_all()
        VOICE["awake_until"] = time.time() + 10
    time.sleep(0.4)
    return jsonify(senses_status())


@app.get("/api/camera.jpg")
def camera_jpg():
    frame = CAMERA.jpeg()
    if not frame:
        return Response(status=204)
    return Response(frame, mimetype="image/jpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/events")
def events():
    after = int(request.args.get("after", 0))
    with LOCK:
        return jsonify([e for e in EVENTS if e["id"] > after])


@app.get("/api/dashboard")
def dashboard():
    mem = load_memory()
    b = battery()
    status = {"battery": f"{b[0]:.0f}%{' ⚡' if b[1] else ''}" if b else "n/a",
              "disk_free_gb": round(shutil.disk_usage(HOME).free / 1e9, 1)}
    try:
        import psutil
        status["cpu"] = f"{psutil.cpu_percent():.0f}%"
        status["ram"] = f"{psutil.virtual_memory().percent:.0f}%"
    except ImportError:
        pass
    return jsonify({
        "status": status,
        "deadlines": sorted(({"title": d["title"], "due": d["due"]} for d in mem["deadlines"]), key=lambda d: d["due"])[:8],
        "projects": [{"name": k, "left_off": v.get("left_off", "")} for k, v in list(mem["projects"].items())[-6:]],
        "timers": [{"label": k, "minutes_left": max(0, round((v["ends"] - time.time()) / 60, 1))} for k, v in TIMERS.items()],
        "pending": [{"id": k, "description": describe(*v)} for k, v in PENDING.items()],
        "facts": len(mem["facts"]),
        "senses": senses_status(),
    })


if __name__ == "__main__":
    if not API_KEY:
        raise SystemExit("Set GEMINI_API_KEY first. Get a FREE key at https://aistudio.google.com/api-keys")
    threading.Thread(target=monitor, daemon=True).start()
    SPEAKER.start()
    threading.Thread(target=voice_worker, daemon=True).start()
    if STATE["voice_on"]:
        MIC.start()
    if STATE["vision"]:
        CAMERA.start()
    time.sleep(1.5)
    print(f"""
  ╔══════════════════════════════════════════════════╗
    J.A.R.V.I.S. online  (Google Gemini)
    Local:  http://127.0.0.1:{PORT}
    Live:   {LIVE_ORIGIN}/jarvis/
    Pairing code for the live site:  {TOKEN}
    Thinking budget: {THINKING_BUDGET} tokens   Model: {MODEL}
    Background listening: {"ON - say 'Jarvis' from any tab" if MIC.active else ("OFF" if not STATE["voice_on"] else "problem: " + MIC.error)}
    Voice: Google Hindi voice in the Jarvis page (laptop voice "{SPEAKER.voice_label or 'none'}" only if no page is open)
    Vision: {"ON (camera + screen)" if STATE["vision"] and not CAMERA.error else ("OFF" if not STATE["vision"] else "problem: " + CAMERA.error)}
  ╚══════════════════════════════════════════════════╝
""")
    webbrowser.open(f"http://127.0.0.1:{PORT}")
    app.run(host="127.0.0.1", port=PORT, debug=False, threaded=True)
