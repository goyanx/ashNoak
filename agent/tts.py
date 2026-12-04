"""Speech for lines the director and the cast say.

Desktop: pyttsx3 on a worker thread (Windows SAPI5, or whatever the local
engine is). The browser has no pyttsx3; it uses `speechSynthesis` when the
page allows it, and stays silent when it does not. Dialogue still prints
either way. Muting drops queued lines.
"""
import queue
import threading

from . import runtime

CHARACTER_STYLE = {
    # rate delta, preferred voice index (into the installed SAPI voice list)
    "knight":   {"rate": -25, "voice": 0},
    "princess": {"rate": +15, "voice": 1},
    "dragon":   {"rate": -55, "voice": 0},
    "narrator": {"rate": 0,   "voice": 1},
}


class Speaker:
    def __init__(self, cfg):
        self.enabled = bool(cfg.get("tts_enabled", True))
        self.base_rate = int(cfg.get("tts_rate_base", 170))
        self.muted = False
        self._browser = runtime.in_browser()
        self._q = queue.Queue()
        self._thread = None
        if not self._browser:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def say(self, speaker, text):
        if not (self.enabled and not self.muted and text):
            return
        if self._browser:
            self._web_say(speaker, text)
            return
        self._q.put((speaker, text))

    def _web_say(self, speaker, text):
        """Web Speech API. A failure disables voices; the line stays on screen."""
        try:
            import platform
            window = platform.window
            if not getattr(window, "__ashSpeak", None):
                window.eval(
                    "window.__ashSpeak = function(text, rate, pitch) {"
                    " if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) return 'missing';"
                    " var u = new SpeechSynthesisUtterance(text);"
                    " u.rate = rate; u.pitch = pitch;"
                    " window.speechSynthesis.speak(u); return 'ok'; };"
                )
            style = CHARACTER_STYLE.get(speaker, CHARACTER_STYLE["narrator"])
            rate = (self.base_rate + style["rate"]) / float(self.base_rate or 170)
            rate = max(0.5, min(1.6, rate))
            pitch = 0.7 if speaker == "dragon" else (1.15 if speaker == "princess" else 1.0)
            result = window.__ashSpeak(str(text)[:500], rate, pitch)
            if str(result) == "missing":
                self.enabled = False
        except Exception as exc:
            print("[tts] web speech unavailable:", exc)
            self.enabled = False

    def toggle_mute(self):
        self.muted = not self.muted
        if self.muted:
            while not self._q.empty():
                try:
                    self._q.get_nowait()
                except queue.Empty:
                    break
        return self.muted

    def _run(self):
        if not self.enabled:
            return
        try:
            import pyttsx3
            engine = pyttsx3.init()
            voices = engine.getProperty("voices") or []
        except Exception as e:
            print("[tts] unavailable:", e)
            self.enabled = False
            return
        while True:
            speaker, text = self._q.get()
            if self.muted:
                continue
            style = CHARACTER_STYLE.get(speaker, CHARACTER_STYLE["narrator"])
            try:
                engine.setProperty("rate", self.base_rate + style["rate"])
                if voices:
                    engine.setProperty("voice", voices[style["voice"] % len(voices)].id)
                engine.say(text)
                engine.runAndWait()
            except Exception as e:
                print("[tts] speak failed:", e)
