"""Écoute (sans GTK) : le son du micro (`audio.Microphone`, morceaux de PCM 16 kHz) part dans une file ; un fil le
donne à Vosk, qui découpe les énoncés tout seul (silence).

Un énoncé contient « mentor » (confiance ≥ seuil) :
- suivi d'autre chose → « command » avec ce qui suit (« mentor allume le chevet ») ;
- seul → « wake » : Mentor attend la commande pendant `follow_s` secondes (« Mentor… » — bip — « allume… »).
Sans « mentor », rien (la télé, une conversation). Événements envoyés par `on_event(kind, data)` DEPUIS CE FIL :
l'application les repasse dans la boucle GLib.
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import traceback
import time
from typing import Callable, Optional

from . import commands
from .vosk import Vosk, VoskError

CHUNK_S = 0.1
DEBUG = bool(os.environ.get("MENTOR_DEBUG"))


def debug(*parts):
    if DEBUG:
        print("[mentor]", *parts, file=sys.stderr, flush=True)


class Listener:
    def __init__(self, model_path: str, on_event: Callable[[str, object], None], lib_path: Optional[str] = None,
                 threshold: float = 0.6, follow_s: float = 6.0):
        self.model_path, self.lib_path = model_path, lib_path
        self.on_event = on_event
        self.threshold = threshold
        self.follow_s = follow_s
        self.muted = False
        self._q: queue.Queue = queue.Queue(maxsize=300)        # 30 s de son au plus (un fil trop lent perd le reste)
        self._words: Optional[list] = None
        self._stop = threading.Event()
        self._awake_until = 0.0
        self._thread: Optional[threading.Thread] = None
        self._busy = False
        self.ready = False

    # --- depuis les autres fils
    def start(self):
        self._thread = threading.Thread(target=self._run, name="mentor-listener", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)

    def feed(self, pcm: bytes):
        if self.muted or self._stop.is_set():
            return
        try:
            self._q.put_nowait(pcm)
        except queue.Full:
            pass

    def set_grammar(self, phrases):
        """Nouvelle grammaire (appareils changés, `commands.grammar`) : appliquée par le fil à son prochain
        morceau."""
        self._words = sorted(set(phrases) | {commands.WAKE})

    @property
    def awake(self) -> bool:
        return time.monotonic() < self._awake_until

    # --- fil d'écoute
    def _run(self):
        try:
            model = Vosk(self.lib_path).model(self.model_path)
        except VoskError as e:
            self.on_event("error", str(e))
            return
        rec = None
        current = None
        self.ready = True
        self.on_event("ready", None)
        try:
            while not self._stop.is_set():
                if self._words is not None and self._words != current:
                    if rec is not None:
                        rec.free()
                    current = self._words
                    try:
                        rec = model.recognizer(current)
                        debug(f"grammaire : {len(current)} morceaux")
                    except VoskError as e:
                        rec = None
                        self.on_event("error", f"grammaire refusée par Vosk : {e}")
                try:
                    pcm = self._q.get(timeout=0.2)
                    self._busy = True
                except queue.Empty:
                    pcm = None
                if self._awake_until and time.monotonic() > self._awake_until:
                    self._awake_until = 0.0
                    self.on_event("sleep", None)
                if pcm is None or rec is None:
                    self._busy = False
                    continue
                try:
                    if rec.accept(pcm):
                        self._utterance(*rec.result())
                except Exception:                    # noqa: BLE001 — jamais un fil d'écoute mort en silence
                    debug(traceback.format_exc())
                    self.on_event("error", traceback.format_exc(limit=1).strip().splitlines()[-1])
                self._busy = not self._q.empty()
            if rec is not None:
                rec.free()
        finally:
            model.free()

    def flush(self, timeout: float = 10.0):
        """Tests : attendre que tout le son reçu soit traité."""
        end = time.monotonic() + timeout
        while (not self._q.empty() or self._busy) and time.monotonic() < end:
            time.sleep(0.05)

    def _utterance(self, text: str, words: list):
        tokens = [w for w in text.split() if w]
        debug("entendu :", " ".join(f"{w}({c:.2f})" for w, c in words) or text or "—")
        if not tokens or tokens == ["[unk]"]:
            return
        conf = max((c for w, c in words if w == commands.WAKE), default=0.0)
        self.on_event("heard", (text, conf if commands.WAKE in tokens else None))
        if commands.WAKE in tokens and conf >= self.threshold:
            last = len(tokens) - 1 - tokens[::-1].index(commands.WAKE)
            rest = [w for w in tokens[last + 1:] if w != "[unk]"]
            if rest:
                self._awake_until = 0.0
                self.on_event("command", " ".join(rest))
            else:
                self._awake_until = time.monotonic() + self.follow_s
                self.on_event("wake", None)
            return
        if self.awake:
            rest = [w for w in tokens if w not in ("[unk]", commands.WAKE)]
            if rest:
                self._awake_until = 0.0
                self.on_event("command", " ".join(rest))
            return
        if commands.WAKE in tokens:
            self.on_event("doubt", conf)                 # « mentor » peu sûr (télé, autre mot) : ignoré
