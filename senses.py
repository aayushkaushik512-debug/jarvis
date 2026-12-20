"""
Jarvis's senses: an always-on microphone with wake-word detection, a voice, and eyes (camera).
They run inside server.py on your laptop, so Jarvis hears you in any tab, or with the browser minimised.
"""
import collections
import platform
import queue
import re
import threading
import time

OS = platform.system()
SAMPLE_RATE = 16000
BLOCK = 480  # 30 ms of audio

# "Jarvis" as speech recognisers actually write it, in English and Hindi script
WAKE = re.compile(
    r"(?:\b(?:hey|hi|ok|okay|hello|hai)\s+)?"
    r"(?:\b(?:jarvis|jarviss|jarvish|jarves|jarvees|jarvas|jervis|jarwis|jaarvis|jarbis|javis)\b"
    r"|जार्विस|जारविस|जर्विस|जार्वेस|जारवीस|जाविस|जार्विश)",
    re.I)
STOP = re.compile(r"^\s*(?:stop|wait|enough|quiet|shut up|chup|ruko|bas|band karo|रुको|बस|चुप)\b", re.I)
YES = re.compile(r"^\s*(?:yes|yeah|yep|haan|han|ha|ji|confirm|proceed|do it|go ahead|sure|okay|ok|approve|हाँ|हां|जी)\b", re.I)
NO = re.compile(r"^\s*(?:no|nope|nahi|nahin|cancel|don'?t|abort|mat karo|नहीं|ना)\b", re.I)
_TRIM = " \t\n,.!?।:;-"


def split_wake(text):
    """None if the wake word isn't in the text; otherwise the command around it ("" if only the wake word)."""
    m = WAKE.search(text)
    if not m:
        return None
    return (text[:m.start()].strip(_TRIM) + " " + text[m.end():].strip(_TRIM)).strip(_TRIM)


class Segmenter:
    """Cuts the microphone stream into whole utterances.
    It waits for a real pause (default 1.6 s of quiet) so long sentences aren't chopped in half."""

    def __init__(self, pause=1.6, min_threshold=260, max_seconds=45):
        self.pause_blocks = max(1, int(pause * 1000 / 30))
        self.max_blocks = int(max_seconds * 1000 / 30)
        self.min_threshold = min_threshold
        self.noise = None
        self.pre = collections.deque(maxlen=10)  # keeps 0.3 s before speech starts
        self.rec, self.recording, self.loud, self.silence, self.voiced = [], False, 0, 0, 0

    @staticmethod
    def energy(block):
        import numpy as np
        a = np.frombuffer(block, dtype=np.int16).astype(np.float32)
        return float(np.sqrt(np.mean(a * a))) if a.size else 0.0

    def feed(self, block, now=None):
        """Feed 30 ms of int16 audio. Returns (audio_bytes, start_time, end_time) when an utterance ends."""
        e = self.energy(block)
        if self.noise is None:
            self.noise = e
            return None
        thr = max(self.noise * 2.8, self.min_threshold)
        if not self.recording:
            self.pre.append(block)
            if e > thr:
                self.loud += 1
            else:
                self.loud = 0
                self.noise = 0.97 * self.noise + 0.03 * e
            if self.loud >= 3:
                self.recording, self.rec, self.silence, self.voiced = True, list(self.pre), 0, self.loud
            return None
        self.rec.append(block)
        if e > thr * 0.75:
            self.silence = 0
            self.voiced += 1
        else:
            self.silence += 1
        if self.silence >= self.pause_blocks or len(self.rec) >= self.max_blocks:
            if len(self.rec) >= self.max_blocks:
                self.noise = max(self.noise, e)  # constant loud noise (fan, music): raise the bar
            end = now if now is not None else time.time()
            out = (b"".join(self.rec), end - len(self.rec) * 0.03, end) if self.voiced >= 12 else None
            self.rec, self.recording, self.loud = [], False, 0
            self.pre.clear()
            return out
        return None


class Microphone:
    """Listens continuously in the background and hands each utterance to on_utterance."""

    def __init__(self, on_utterance, pause=1.6, threshold=260):
        self.on_utterance, self.pause, self.threshold = on_utterance, pause, threshold
        self.running = False
        self.active = False
        self.error = ""

    def start(self):
        if not self.running:
            self.running = True
            threading.Thread(target=self._loop, daemon=True).start()

    def stop(self):
        self.running = False

    def _loop(self):
        try:
            import sounddevice as sd
        except Exception as e:
            self.error, self.running = f"Background listening needs: pip install sounddevice numpy ({e})", False
            return
        blocks = queue.Queue(maxsize=4000)

        def callback(indata, frames, t, status):
            try:
                blocks.put_nowait(bytes(indata))
            except queue.Full:
                pass

        try:
            stream = sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=BLOCK, channels=1, dtype="int16", callback=callback)
            stream.start()
        except Exception as e:
            self.error, self.running = f"Microphone not available: {e}", False
            return
        self.error, self.active = "", True
        seg = Segmenter(self.pause, self.threshold)
        try:
            while self.running:
                try:
                    block = blocks.get(timeout=0.5)
                except queue.Empty:
                    continue
                utterance = seg.feed(block)
                if utterance:
                    self.on_utterance(*utterance)
        finally:
            self.active = False
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass


class Transcriber:
    """Speech to text with Google's free speech service (no key needed)."""

    def __init__(self):
        import speech_recognition as sr
        self.sr = sr
        self.recognizer = sr.Recognizer()

    def __call__(self, raw, lang="en-IN"):
        try:
            return self.recognizer.recognize_google(self.sr.AudioData(raw, SAMPLE_RATE, 2), language=lang).strip()
        except self.sr.UnknownValueError:
            return ""


class Speaker:
    """Jarvis's voice. Uses Windows' built-in voices (interruptible), or pyttsx3 elsewhere."""

    PREFERRED = ["George", "Ravi", "David", "Mark", "Daniel", "Alex"]

    def __init__(self, on_done=None, voice_name=""):
        self.q = queue.Queue()
        self.on_done = on_done
        self.voice_name = voice_name
        self.speaking = False
        self.available = False
        self.voice_label = ""
        self._stop = False
        self._cur_start = None
        self.intervals = collections.deque(maxlen=30)
        self._ready = threading.Event()

    def start(self):
        threading.Thread(target=self._loop, daemon=True).start()
        self._ready.wait(8)

    def say(self, text):
        if text:
            self.q.put(text)

    def stop(self):
        self._stop = True
        try:
            while True:
                self.q.get_nowait()
        except queue.Empty:
            pass

    def overlaps(self, start, end):
        """Did this stretch of audio happen while Jarvis was talking? (So it doesn't answer its own voice.)"""
        if self.speaking and self._cur_start and end > self._cur_start + 0.1:
            return True
        return any(start < b - 0.25 and end > a + 0.1 for a, b in list(self.intervals))

    def _loop(self):
        sapi = engine = None
        if OS == "Windows":
            try:
                import pythoncom
                import win32com.client
                pythoncom.CoInitialize()
                sapi = win32com.client.Dispatch("SAPI.SpVoice")
                tokens = sapi.GetVoices()
                voices = [tokens.Item(i) for i in range(tokens.Count)]
                names = ([self.voice_name] if self.voice_name else []) + self.PREFERRED
                chosen = next((v for n in names for v in voices if n.lower() in v.GetDescription().lower()), None)
                if chosen is not None:
                    sapi.Voice = chosen
                    self.voice_label = chosen.GetDescription()
                sapi.Rate = 1
            except Exception as e:
                print("Windows voice unavailable, trying pyttsx3:", e)
                sapi = None
        if sapi is None:
            try:
                import pyttsx3
                engine = pyttsx3.init()
                engine.setProperty("rate", 185)
                self.voice_label = "pyttsx3"
            except Exception as e:
                print("Voice output unavailable:", e)
        self.available = bool(sapi or engine)
        self._ready.set()
        while True:
            text = self.q.get()
            if not self.available:
                continue
            self._stop, self.speaking, self._cur_start = False, True, time.time()
            try:
                if sapi:
                    sapi.Speak(text, 1)  # asynchronous, so it can be interrupted
                    while not sapi.WaitUntilDone(100):
                        if self._stop:
                            sapi.Speak("", 3)  # purge
                            break
                else:
                    engine.say(text)
                    engine.runAndWait()
            except Exception as e:
                print("speak:", e)
            self.intervals.append((self._cur_start, time.time() + 0.4))
            self._cur_start = None
            if self.q.empty():
                self.speaking = False
                if self.on_done and not self._stop:
                    self.on_done()


class Camera:
    """Keeps the webcam open and always holds the latest frame (as JPEG)."""

    def __init__(self, index=0):
        self.index = index
        self.running = False
        self.error = ""
        self._frame = None
        self._lock = threading.Lock()

    def start(self):
        if not self.running:
            self.running = True
            threading.Thread(target=self._loop, daemon=True).start()

    def stop(self):
        self.running = False

    def jpeg(self):
        with self._lock:
            return self._frame

    def _loop(self):
        try:
            import cv2
        except Exception as e:
            self.error, self.running = f"Camera needs: pip install opencv-python ({e})", False
            return
        cap = cv2.VideoCapture(self.index, cv2.CAP_DSHOW) if OS == "Windows" else cv2.VideoCapture(self.index)
        if not cap.isOpened():
            self.error, self.running = "No camera found, or another app is using it.", False
            return
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        self.error = ""
        fails = 0
        try:
            while self.running:
                ok, frame = cap.read()
                if ok:
                    fails = 0
                    ok2, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
                    if ok2:
                        with self._lock:
                            self._frame = buf.tobytes()
                else:
                    fails += 1
                    if fails > 50:
                        self.error = "The camera stopped sending pictures."
                        break
                time.sleep(0.15)
        finally:
            cap.release()
            with self._lock:
                self._frame = None
            self.running = False
