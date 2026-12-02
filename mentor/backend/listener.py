"""Écoute (sans GTK), en DEUX écouteurs Vosk comme les assistants vocaux :

1. l'écouteur du mot d'activation, qui ne connaît QUE « mentor » (grammaire ["mentor", "[unk]"]), écoute tout ;
2. l'écouteur des commandes, avec la grammaire tirée des appareils d'Euryclée, n'entend que le son qui SUIT
   « mentor ».

Vu chez Tof (`python3 -m mentor.probe`) : avec une seule grammaire, « mentor » était pris pour « l'inter » (un mot
de ses noms d'appareils) et rien ne se passait ; seul avec « [unk] », il est reconnu. Le son de la phrase en cours est
gardé : quand l'écouteur 1 termine une phrase contenant « mentor » (confiance ≥ seuil), le son qui suit la FIN du
mot (temps donnés par Vosk) est rejoué à l'écouteur 2 (plus vite que le temps réel) :
- il y avait une commande (« Mentor, éteins toutes les lumières ») → « command » ;
- « Mentor » seul → « wake » : l'écouteur 2 écoute en direct pendant `follow_s` secondes (« Mentor… » — son —
  « allume… »), sa première phrase non vide → « command ».
Sans « mentor », rien (la télé, une conversation). Chaque phrase → « heard » (texte, confiance de « mentor »).
Événements envoyés par `on_event(kind, data)` DEPUIS CE FIL : l'application les repasse dans la boucle GLib.
"""

from __future__ import annotations

import array
import os
import queue
import sys
import threading
import time
import traceback
from typing import Callable, Optional

from . import commands
from .vosk import RATE, Vosk, VoskError

CHUNK_S = 0.1
DEBUG = bool(os.environ.get("MENTOR_DEBUG"))
MAX_GAIN = 20.0
VOICE_PEAK = 0.02
SECOND_PEAK = 0.03                       # phrase où l'on a parlé : relue par des écouteurs neufs si rien trouvé                        # en dessous : souffle, jamais amplifié
# Gain automatique COUPÉ par défaut : ajouté quand on croyait à un micro trop faible (la vraie cause était la
# confusion « mentor » / « l'inter »), il amplifiait le souffle ×20 entre deux phrases et, chez Tof (crête 0,15),
# Vosk ne reconnaissait plus rien (« mot d'activation : — ») — reproduit avec une voix d'espeak + souffle. Vosk tient
# seul une voix à 0,017 de crête. MENTOR_GAIN=1 le réactive (voix seulement, jamais le souffle).
NO_GAIN = not os.environ.get("MENTOR_GAIN")
TARGET_PEAK = 0.4
BYTES_S = RATE * 2
KEEP_S = 15                              # son gardé de la phrase en cours


def save_wav(path: str, pcm: bytes):
    import wave
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)


def debug_wav() -> str:
    from gi.repository import GLib
    return os.path.join(GLib.get_user_cache_dir(), "mentor", "derniere-phrase.wav")


def debug(*parts):
    if DEBUG:
        print("[mentor]", *parts, file=sys.stderr, flush=True)


def _words_text(words) -> str:
    return " ".join(f"{w}({c:.2f})" for w, c, *_t in words)


class Listener:
    def __init__(self, model_path: str, on_event: Callable[[str, object], None], lib_path: Optional[str] = None,
                 threshold: float = 0.3, follow_s: float = 6.0):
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
        self._peaks: list = []                  # crêtes des derniers morceaux (gain automatique)
        self.gain = 1.0
        self._utt_peak = 0.0
        self._utt = bytearray()                 # diagnostic : son de la phrase en cours
        self._t = 0.0                           # secondes de son reçues (horloge commune)
        self._wake_t0 = 0.0                     # horloge à la création de chaque écouteur
        self._cmd_t0 = 0.0
        self._results: list = []                # dernières phrases de l'écouteur 2 : [(mot, conf, début, fin)]
        self._cmd_count = 0                     # phrases rendues par l'écouteur 2
        self._wake_count = 0
        self._wake_end: Optional[float] = None  # fin du dernier « mentor » sûr, en attente de l'écouteur 2
        self._wake_conf = 0.0
        self._utt_end = 0.0
        self._deadline = 0.0
        self._awake_from = 0.0
        self._cmd = None
        self._wake = None
        self._model = None
        self.dropped = 0
        self._grammar: Optional[list] = None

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
            self.dropped += 1                            # écoute en retard sur le micro : son perdu (diagnostic)

    def set_grammar(self, phrases):
        """Grammaire des commandes (appareils changés, `commands.grammar`) : appliquée par le fil à son prochain
        morceau. « mentor » n'y est pas : c'est l'affaire de l'écouteur 1."""
        self._words = sorted(set(phrases) - {commands.WAKE})

    @property
    def awake(self) -> bool:
        return time.monotonic() < self._awake_until

    def flush(self, timeout: float = 10.0):
        """Tests : attendre que tout le son reçu soit traité."""
        end = time.monotonic() + timeout
        while (not self._q.empty() or self._busy) and time.monotonic() < end:
            time.sleep(0.05)

    # --- fil d'écoute
    def _run(self):
        from .vosk import tune_model
        tune_model(self.model_path)                      # pause tolérée au milieu d'une phrase (lu au chargement)
        try:
            model = Vosk(self.lib_path).model(self.model_path)
            self._model = model
            self._wake = model.recognizer([commands.WAKE])
        except VoskError as e:
            self.on_event("error", str(e))
            return
        current = None
        self.ready = True
        self.on_event("ready", None)
        try:
            while not self._stop.is_set():
                if self._words is not None and self._words != current:
                    if self._cmd is not None:
                        self._cmd.free()
                    current = self._words
                    self._grammar = current
                    try:
                        self._cmd = model.recognizer(current)
                        self._cmd_t0 = self._t
                        self._results.clear()
                        debug(f"grammaire des commandes : {len(current)} morceaux")
                    except VoskError as e:
                        self._cmd = None
                        self.on_event("error", f"grammaire refusée par Vosk : {e}")
                try:
                    pcm = self._q.get(timeout=0.2)
                    self._busy = True
                except queue.Empty:
                    pcm = None
                if self._awake_until and time.monotonic() > self._awake_until:
                    self._sleep()
                if pcm is None or self._cmd is None:
                    if self._wake_end is not None and self._cmd is not None:
                        self._resolve(self._t, force=True)   # plus de son (micro coupé, fin d'un fichier)
                    self._busy = False
                    continue
                try:
                    self._chunk(self._amplify(pcm))
                except Exception:                    # noqa: BLE001 — jamais un fil d'écoute mort en silence
                    debug(traceback.format_exc())
                    self.on_event("error", traceback.format_exc(limit=1).strip().splitlines()[-1])
                self._busy = not self._q.empty()
            if self._cmd is not None:
                self._cmd.free()
            self._wake.free()
        finally:
            model.free()

    def _chunk(self, pcm: bytes):
        """Les DEUX écouteurs entendent tout, en continu (l'écouteur des commandes reste adapté à la voix : rejouer
        un bout de son à un écouteur remis à zéro donnait « allume le chambre » pour « chevet ») ; leurs mots sont
        datés sur la même horloge (`_t`, secondes de son reçues), décalée de leur création."""
        now = self._t
        self._t += len(pcm) / BYTES_S
        self._utt += pcm                                 # la phrase en cours (seconde lecture, diagnostic)
        del self._utt[:-KEEP_S * BYTES_S]
        if self._wake.accept(pcm):
            self._wake_result(*self._wake.result())
        if self._cmd.accept(pcm):
            text, words = self._cmd.result()
            self._results.append([(w, c, s + self._cmd_t0, e + self._cmd_t0) for w, c, s, e in words])
            del self._results[:-10]
            self._cmd_count += 1
        self._resolve(now)

    def _wake_result(self, text: str, words: list):
        hits = [(c, e + self._wake_t0) for w, c, _s, e in words if w == commands.WAKE]
        conf = max((c for c, _e in hits), default=0.0)
        utt, peak = bytes(self._utt), self._utt_peak
        if DEBUG:
            debug("mot d'activation :", _words_text(words) or "—",
                  f"| crête du micro {peak:.4f}, gain ×{self.gain:.1f}, "
                  f"retard {self._q.qsize() / 10:.1f} s, morceaux perdus {self.dropped}")
            if utt:
                save_wav(debug_wav(), utt)
        self._utt = bytearray()
        self._utt_peak = 0.0
        good = [e for c, e in hits if c >= self.threshold]
        if not good:
            if hits:
                self.on_event("heard", (text, conf))     # « mentor » pas assez sûr : montré, ignoré
            if not self.awake:
                self._fresh()
                if not hits and peak >= SECOND_PEAK and self._second_reading(utt):
                    return
            return
        self._wake_end = good[-1]                        # la commande = les mots de l'écouteur 2 APRÈS ce temps
        # fin de la PHRASE (dernier mot, « [unk] » compris) : l'écouteur 2 doit l'avoir rendue en entier. Vu chez
        # Tof : il rendait d'abord le seul son de « mentor » (« l'inter »), « allume le » était perdu
        self._utt_end = max(e for _w, _c, _s, e in words) + self._wake_t0
        self._wake_count = self._cmd_count
        self._wake_conf = conf
        # l'écouteur 2 finit sa phrase un peu après : attente comptée en SON traité (3 s), pas à l'horloge — un
        # processeur moins rapide que le temps réel faisait abandonner avant qu'il ait fini (« Mentor » seul supposé)
        self._deadline = self._t + 3.0
        self._awake_until = 0.0

    def _resolve(self, now: float, force: bool = False):
        """Mots de l'écouteur 2 dits après « mentor » : une commande, ou rien encore (« Mentor » seul → attente)."""
        if self._wake_end is None:
            if self.awake:
                for words in self._results:
                    tokens = [w for w, c, s, e in words if s >= self._awake_from and w not in ("[unk]", commands.WAKE)]
                    if tokens:
                        debug("commande :", " ".join(tokens))
                        self._results.clear()
                        self._awake_until = 0.0
                        self.on_event("heard", (" ".join(tokens), None))
                        self.on_event("command", " ".join(tokens))
                        return
            return
        after = [(w, c, s, e) for words in self._results for (w, c, s, e) in words if s >= self._wake_end - 0.05]
        finished = any(e >= self._utt_end - 0.3 for words in self._results for (_w, _c, _s, e) in words)
        if not finished and self._t < self._deadline and not force:
            return                                       # l'écouteur 2 n'a pas encore fini sa phrase
        tokens = [w for w, *_r in after if w not in ("[unk]", commands.WAKE)]
        debug("commande :", _words_text(after) or "—")
        self.on_event("heard", (" ".join([commands.WAKE] + tokens), self._wake_conf))
        wake_end = self._wake_end
        self._wake_end = None
        self._results.clear()
        if tokens:
            self.on_event("command", " ".join(tokens))
        else:                                            # « Mentor » seul : la commande arrive ensuite
            self._awake_from = max(wake_end, self._utt_end - 0.1)
            self._awake_until = time.monotonic() + self.follow_s
            self.on_event("wake", None)

    def _second_reading(self, utt: bytes) -> bool:
        """SECONDE LECTURE de la phrase finie, par des écouteurs neufs, comme `mentor.probe` (vu chez Tof : en direct,
        « mot d'activation : — » sur sa voix ; le même son relu par l'outil : « mentor allume le buffet »). Seulement
        pour une phrase où l'on a parlé (crête ≥ SECOND_PEAK). True si « mentor » y était (commande envoyée)."""
        silence = bytes(BYTES_S)
        wake = self._model.recognizer([commands.WAKE])
        found = []
        try:
            for i in range(0, len(utt), 3200):
                if wake.accept(utt[i:i + 3200]):
                    found += wake.result()[1]
            for i in range(0, len(silence), 3200):
                if wake.accept(silence[i:i + 3200]):
                    found += wake.result()[1]
            found += wake.final()[1]
        finally:
            wake.free()
        good = [(c, e) for w, c, _s, e in found if w == commands.WAKE and c >= self.threshold]
        debug("seconde lecture :", _words_text(found) or "—")
        if not good or self._grammar is None:
            return False
        conf, end = max(good, key=lambda x: x[1])
        rest = utt[int(end * BYTES_S) // 2 * 2:] + silence + silence
        cmd = self._model.recognizer(self._grammar)
        said = []
        try:
            for i in range(0, len(rest), 3200):
                if cmd.accept(rest[i:i + 3200]):
                    said += cmd.result()[1]
            said += cmd.final()[1]
        finally:
            cmd.free()
        tokens = [w for w, *_r in said if w not in ("[unk]", commands.WAKE)]
        debug("seconde lecture, commande :", _words_text(said) or "—")
        self.on_event("heard", (" ".join([commands.WAKE] + tokens), conf))
        if tokens:
            self.on_event("command", " ".join(tokens))
        else:
            self._awake_from = self._t
            self._awake_until = time.monotonic() + self.follow_s
            self.on_event("wake", None)
        return True

    def _fresh(self):
        """Écouteurs NEUFS à la fin de chaque phrase sans « mentor ». Vu chez Tof : en direct, l'écouteur tournant depuis
        longtemps ne reconnaissait RIEN (« mot d'activation : — »), alors que le même son, rejoué à un écouteur neuf
        (mentor.probe), donnait « mentor allume le buffet ». Vosk adapte en continu son écoute (voix, bruit) : on ne
        garde pas d'état d'une phrase à l'autre. Un centième de seconde."""
        try:
            wake = self._model.recognizer([commands.WAKE])
            cmd = self._model.recognizer(self._grammar) if self._grammar is not None else None
        except VoskError:
            return
        self._wake.free()
        self._wake, self._wake_t0 = wake, self._t
        if cmd is not None:
            if self._cmd is not None:
                self._cmd.free()
            self._cmd, self._cmd_t0 = cmd, self._t
        self._results.clear()

    def keep_awake(self):
        """Commande incomplète (« allume le », pause, « … chevet ») : l'application attend la suite."""
        self._awake_from = self._t
        self._awake_until = time.monotonic() + self.follow_s

    def _sleep(self):
        self._awake_until = 0.0
        self._results.clear()
        self.on_event("sleep", None)

    def _amplify(self, pcm: bytes) -> bytes:
        """Gain automatique (MENTOR_GAIN=1 seulement) : une voix trop faible remontée jusqu'à ×20, d'après la plus forte
        crête des 3 dernières secondes ; crête toujours mesurée (diagnostic)."""
        a = array.array("h")
        a.frombytes(pcm[: len(pcm) // 2 * 2])
        peak = max((abs(x) for x in a), default=0) / 32768
        self._peaks.append(peak)
        del self._peaks[:-30]
        loud = max(self._peaks)
        # seulement une vraie voix : amplifier le souffle entre deux phrases (×20) le rendait aussi fort qu'une voix,
        # Vosk ne distinguait plus rien (vu chez Tof : « mot d'activation : — » sur une phrase pourtant complète)
        self.gain = 1.0 if NO_GAIN or loud < VOICE_PEAK else max(1.0, min(MAX_GAIN, TARGET_PEAK / loud))
        if self.gain > 1.05:
            g = self.gain
            a = array.array("h", (max(-32768, min(32767, int(x * g))) for x in a))
            pcm = a.tobytes()
        self._utt_peak = max(self._utt_peak, peak)
        return pcm
