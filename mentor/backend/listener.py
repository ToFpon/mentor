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

FAUSSES ALERTES (vu chez Tof : une lumière allumée en pleine conversation) : avec deux choix seulement (« mentor »
ou « [unk] »), Vosk range tout son en « m…t… » dans « mentor », confiance 1,00 comprise (« maintenant », « mon tort »,
« monte », « moteur », mesuré). Deux vérifications (`_confirmed`) :
- le son du mot, relu par un décodeur LIBRE (tout le vocabulaire du modèle, gardé prêt : 0,1 s), doit donner
  « mentor » ou un mot qui s'y confond (`WAKE_ALIKES` : la voix de Tof y donne « menteur ») — une conversation
  donne « maintenant », « mon », « monte »… Mesuré sur 18 phrases de conversation (voix Piper) : plus aucune
  fausse alerte, « Mentor, … » toujours reconnu, et la phrase enregistrée de Tof aussi ;
- précédé d'un déterminant (« c'est UN menteur », « LE mentor de mon fils ») : un nom, pas un appel ;
- en « Strict » seulement : « mentor » doit OUVRIR la phrase (aucun mot relu dans les 0,35 s d'avant ; d'après la
  relecture libre, pas d'après les phrases de Vosk, qui coupent aussi aux pauses). Pas ailleurs : la télé juste
  avant l'empêcherait.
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

from . import commands, wakeword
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
# Ce que le décodeur libre peut écrire pour « Mentor » (le petit modèle préfère souvent « menteur »)
WAKE_ALIKES = {"mentor", "mentors", "menteur", "menteurs", "mentore", "m'entends", "m'entend", "mentorat"}
PAUSE_BEFORE_S = 0.35
SH_COMMAND_S = 5.0                       # « Mentor » sans fin de phrase (télé) : phrase close 5 s après
TOR_PARTS = {"tort", "torts", "tord", "tor", "thor", "tore"}
MEN_ENDS = ("ment", "mant", "men", "man", "sent", "sant", "rent")
ALTERNATIVES = int(os.environ.get("MENTOR_ALTERNATIVES", "5"))     # hypothèses relues pour confirmer « mentor »
# « c'est UN menteur », « LE mentor de mon fils » : précédé d'un déterminant, c'est un nom, pas un appel
# (pas « mon », « ton », « son » : sous une télé, son « mon » juste avant « Mentor » le faisait rejeter)
DETERMINERS = {"un", "une", "le", "la", "l'", "ce", "cet", "notre", "votre", "leur", "du", "au",
               "des", "les", "ces", "mes", "tes", "ses", "nos", "vos", "leurs", "aux", "quel", "quelle", "sale",
               "vieux", "gros", "petit", "grand", "beau", "vrai", "sacré", "ce", "aucun"}
GRACE_S = 8                              # phrase commencée avant la fin de l'attente : on la laisse finir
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
                 threshold: float = 0.3, follow_s: float = 6.0, first_word: bool = False, sherpa: bool = False):
        self.model_path, self.lib_path = model_path, lib_path
        self.on_event = on_event
        self.threshold = threshold
        self.first_word = first_word            # « mentor » doit ouvrir la phrase (Strict seulement : un bruit
        #                                         ou la télé juste avant l'empêcheraient sinon)
        self.follow_s = follow_s
        self.muted = False
        self.paused = False                     # Mentor parle (backend/voice.py) : il ne doit pas s'entendre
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
        # le son des KEEP_S dernières secondes, SANS tenir compte des fins de phrase (vu en test : une pause juste
        # avant « Mentor » coupait la phrase au milieu du mot ; relire la seule phrase donnait « ment » puis « …tor »)
        self._hist = bytearray()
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
        self._free = None                       # décodeur libre (vérification de « mentor »)
        # ÉCOUTE AMÉLIORÉE (sherpa-onnx, `backend/sherpa.py`) : remplace l'écouteur « mentor » de Vosk et sa relecture
        self.use_sherpa = sherpa
        self.engine = "vosk"                    # « sherpa » une fois chargé (diagnostic, fenêtre)
        self._sh = None
        self._sh_wake: Optional[float] = None   # fin de « Mentor » vu dans la phrase en cours (horloge commune)
        self._sh_peek = 0.0
        self._alt_alike = None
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
        if self.muted or self.paused or self._stop.is_set():
            return
        try:
            self._q.put_nowait(pcm)
        except queue.Full:
            self.dropped += 1                            # écoute en retard sur le micro : son perdu (diagnostic)

    def set_grammar(self, phrases):
        """Grammaire des commandes (appareils changés, `commands.grammar`) : appliquée par le fil à son prochain
        morceau. « mentor » n'y est pas : c'est l'affaire de l'écouteur 1."""
        self._words = sorted(set(phrases) | {commands.WAKE})

    @property
    def awake(self) -> bool:
        return self._awake_until > 0                     # remis à 0 par `_sleep` et par la commande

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
            if self.use_sherpa:
                try:
                    from . import sherpa
                    self._sh = sherpa.Stream(sherpa.recognizer(), self._t)
                    self.engine = "sherpa"
                    debug("écoute améliorée : sherpa-onnx (Kroko) + grammaire de Vosk")
                except Exception as e:                   # noqa: BLE001 — repli sur Vosk seul, jamais muet
                    debug(f"sherpa-onnx indisponible ({e!r}) : Vosk seul")
                    self._sh = None
            if self._sh is None:
                self._wake = model.recognizer([commands.WAKE])
                self._free = model.recognizer(None, ALTERNATIVES)
                self._free.accept(bytes(BYTES_S))        # premier décodage lent (0,4 s) : fait d'avance
                self._free.final()
                self._free.reset()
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
                if self._awake_until and time.monotonic() > self._awake_until and not self._saying():
                    self._sleep()
                if pcm is None or self._cmd is None:
                    if self._sh is not None and self._sh_wake is not None and self._cmd is not None and pcm is None:
                        self._sh_force()                     # plus de son : la phrase en cours est finie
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
            if self._wake is not None:
                self._wake.free()
            if self._free is not None:
                self._free.free()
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
        self._hist += pcm
        del self._hist[:-KEEP_S * BYTES_S]
        if self._sh is None and self._wake.accept(pcm):
            self._wake_result(*self._wake.result())
        if self._cmd.accept(pcm):
            text, words = self._cmd.result()
            self._results.append([(w, c, s + self._cmd_t0, e + self._cmd_t0) for w, c, s, e in words])
            del self._results[:-10]
            self._cmd_count += 1
        if self._sh is not None:
            self._sherpa_chunk(pcm)
            return
        self._resolve(now)

    # ------------------------------------------------ écoute améliorée (sherpa-onnx + grammaire de Vosk)
    def _sherpa_chunk(self, pcm: bytes):
        """sherpa transcrit tout, librement ; une phrase finie (silence, ou 12 s) qui contient « Mentor » →
        la commande = les mots de la GRAMMAIRE de Vosk dits après « Mentor », contrôlés sur la transcription de
        sherpa (`verify`). « Mentor » vu dans la phrase en cours : bulle tout de suite, et la phrase est close 5 s
        plus tard si elle ne finit pas (une télé ne laisse jamais de silence)."""
        from . import wakeword
        for text, words in self._sh.feed(pcm):
            self._sh_utterance(text, words)
        if self._t - self._sh_peek >= 0.3:
            self._sh_peek = self._t
            text, words = self._sh.result()
            hit = wakeword.find([w for w, *_r in words]) if words else None
            if hit is not None and self._sh_wake is None:
                self._sh_wake = words[hit[1] - 1][2]
                if hit[2]:
                    self.on_event("mentor", 1.0)         # bulle : « Mentor » entendu, la commande suit
            if self._sh_wake is not None and self._t - self._sh_wake > SH_COMMAND_S:
                self._sh_force()

    def _sh_force(self):
        text, words = self._sh.result()
        self._sh.rec.reset(self._sh.s)
        self._sh_utterance(text, words)

    def _sh_utterance(self, text: str, words: list):
        from . import wakeword
        self._sh_wake = None
        ws = [w for w, *_r in words]
        hit = wakeword.find(ws)
        if DEBUG:
            debug("sherpa :", text or "—", f"| crête du micro {self._utt_peak:.4f}")
            if self._utt:
                save_wav(debug_wav(), bytes(self._utt))
        self._utt = bytearray()
        self._utt_peak = 0.0
        if hit is None:
            if self.awake and words:                     # « Mentor… » (pause) « allume la cuisine »
                self._sh_command(self._awake_from - 0.1, words, sure=True, alone=False)
            return
        start, end, sure = hit
        if end == len(words):
            # « Mentor » puis une pause (vu chez Tof : « Mentor… quelle température… ») : sherpa a fini sa phrase sur
            # « Mentor », la grammaire de Vosk est encore au milieu de la suite — on attend la phrase suivante
            if sure:
                self.on_event("heard", (commands.WAKE, 1.0))
                self._awake_from = words[end - 1][2]
                self._awake_until = time.monotonic() + self.follow_s
                self.on_event("wake", None)
            return
        self._sh_command(words[start][1], words[end:], sure, wake_at=True)

    def _sh_command(self, t_from: float, sh_words: list, sure: bool, alone: bool = True, wake_at: bool = False):
        """Mots de la grammaire de Vosk dits après « Mentor » (sa phrase en cours est close de force). `wake_at` :
        `t_from` est le DÉBUT de « Mentor » selon sherpa, qui date ses mots un peu en retard — la commande commence
        après le « mentor » de Vosk le plus proche (il est dans sa grammaire) ; sinon 0,5 s après."""
        text, last = self._cmd.final()
        if last:
            self._results.append([(w, c, s + self._cmd_t0, e + self._cmd_t0) for w, c, s, e in last])
        flat = [x for words in self._results for x in words]
        if wake_at:
            near = [x for x in flat if x[0] == commands.WAKE and abs(x[2] - t_from) < 1.2]
            t_from = min(near, key=lambda x: abs(x[2] - t_from))[3] if near else t_from + 0.5
        after = [x for x in flat if x[2] >= t_from - 0.05]
        tokens = [w for w, *_r in after if w not in ("[unk]", commands.WAKE)]
        if tokens and not sure and not commands.looks_like_command(tokens):
            debug("forme proche de « Mentor » sans commande derrière : ignorée —", " ".join(tokens))
            self._results.clear()
            return
        heard = [w for w, *_r in sh_words]
        debug("commande :", _words_text(after) or "—", "| sherpa :", " ".join(heard) or "—")
        self._results.clear()
        if tokens:
            self._awake_until = 0.0
            self.on_event("heard", (" ".join([commands.WAKE] + tokens), 1.0))
            self.on_event("verify", heard)
            self.on_event("command", " ".join(tokens))
        elif sure and alone:                             # « Mentor » seul : la commande arrive ensuite
            self.on_event("heard", (commands.WAKE, 1.0))
            self._awake_from = self._t
            self._awake_until = time.monotonic() + self.follow_s
            self.on_event("wake", None)
        elif sure:
            debug("rien de la grammaire après « Mentor »")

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
        utt_t0 = self._t - len(utt) / BYTES_S
        good = [e for c, e in self._confirmed(words, self._wake_t0) if c >= self.threshold]
        if hits and not good:
            debug("« mentor » écarté (pas en début de phrase, ou pas confirmé par la relecture libre)")
        if not good:
            if hits:
                self.on_event("heard", (text, conf))     # « mentor » pas assez sûr : montré, ignoré
            if not self.awake and not hits and peak >= SECOND_PEAK and self._second_reading(utt, utt_t0):
                return
            return
        self.on_event("mentor", conf)                    # bulle : « Mentor » entendu, la commande suit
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
                        spoken = [x for x in words if x[2] >= self._awake_from and x[0] not in ("[unk]", commands.WAKE)]
                        self._verify(min(x[2] for x in spoken), max(x[3] for x in spoken))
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
        if tokens:
            spoken = [x for x in after if x[0] not in ("[unk]", commands.WAKE)]
            self._verify(min(x[2] for x in spoken), max(x[3] for x in spoken))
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

    def _second_reading(self, utt: bytes, utt_t0: float) -> bool:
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
        good = [(c, e - utt_t0) for c, e in self._confirmed(found, utt_t0) if c >= self.threshold]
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
            self.on_event("verify", self._free_pcm(rest))
            self.on_event("command", " ".join(tokens))
        else:
            self._awake_from = self._t
            self._awake_until = time.monotonic() + self.follow_s
            self.on_event("wake", None)
        return True

    def _confirmed(self, words: list, t0: float) -> list:
        """Les « mentor » de `words` (temps + t0 sur l'horloge commune) qui passent les vérifications :
        [(confiance, fin sur l'horloge commune)]. Le son relu vient de l'historique (`_hist`)."""
        hist = bytes(self._hist)
        hist_t0 = self._t - len(hist) / BYTES_S
        out = []
        for w, c, s, e in words:
            if w != commands.WAKE:
                continue
            heard = self._free_words(hist, s + t0 - hist_t0, e + t0 - hist_t0, before=0.8 if self.first_word else 0.3)
            if heard is None:
                out.append((c, e + t0))
                continue
            if not heard and self._hist and (e + t0 - hist_t0 + 0.3) * BYTES_S > len(hist):
                debug(f"« mentor » ({c:.2f}) pas encore entier dans le son reçu : la phrase suivante le dira")
                continue
            prof = wakeword.current()
            alikes = prof.vosk_alikes | {commands.WAKE}
            idx = [k for k, (fw, *_r) in enumerate(heard) if fw in alikes]
            if not idx and prof.id == "mentor":
                # sous une télé, « Men|tor » relu en deux mots : « présent tort », « mobilisant tort »
                idx = [k for k in range(1, len(heard)) if heard[k][0] in TOR_PARTS
                       and heard[k - 1][0].endswith(MEN_ENDS) and heard[k][1] - heard[k - 1][2] < 0.1]
            alike = [heard[k][2] for k in idx]
            if idx and idx[0] > 0 and heard[idx[0] - 1][0] in DETERMINERS and \
                    heard[idx[0]][1] - heard[idx[0] - 1][2] < 0.2:
                debug(f"« {heard[idx[0] - 1][0]} {heard[idx[0]][0]} » : un nom, pas un appel — ignoré")
                continue
            if idx and idx[0] > 0 and self.first_word and heard[idx[0]][1] - heard[idx[0] - 1][2] < PAUSE_BEFORE_S:
                debug(f"« … {heard[idx[0] - 1][0]} {heard[idx[0]][0]} » : pas en début de phrase (Strict) — ignoré")
                continue
            if not alike and self._alt_alike is not None and not (self.first_word and heard and
                                                                 heard[0][1] < s + t0 - hist_t0 - PAUSE_BEFORE_S):
                debug(f"« mentor » ({c:.2f}) confirmé par une hypothèse suivante (meilleure : "
                      f"« {' '.join(w for w, *_r in heard)} »)")
                alike = [self._alt_alike]
            if not alike:
                debug(f"« mentor » ({c:.2f}) relu librement « {' '.join(w for w, *_r in heard) or '—'} » : ignoré")
                continue
            debug(f"« mentor » ({c:.2f}) confirmé : relu « {' '.join(f"{w}({fc:.2f})" for w, _s, _e, fc in heard)} »")
            # fin du mot d'après le décodeur libre : l'écouteur 1 étire souvent « mentor » sur le mot suivant
            # (« Mentor, allume le chevet » → « le chevet », vu avec la voix Piper)
            out.append((c, min(e + t0, alike[0] + hist_t0 + 0.05)))
        return out

    def _free_words(self, utt: bytes, s: float, e: float, before: float = 0.3) -> Optional[list]:
        """Le son de [s - before ; e + 0,3] (secondes dans `utt`), relu par le décodeur libre : [(mot, début, fin,
        confiance)], temps dans `utt`. None si le son manque (rien à relire : pas de refus pour autant)."""
        if self._free is None:
            return None
        a = max(0, int((s - before) * RATE)) * 2
        b = max(a, int((e + 0.3) * RATE) * 2)
        if b > len(utt):
            return []                                    # le mot n'est pas encore entier : la phrase suivante l'aura
        seg = utt[a:b]
        if len(seg) < BYTES_S // 5:
            return None
        self._free.reset()
        found, alts = [], []
        data = bytes(BYTES_S // 2) + seg + bytes(BYTES_S)
        for i in range(0, len(data), 3200):
            if self._free.accept(data[i:i + 3200]):
                found += self._free.result()[1]
                alts += self._free.alternatives[1:]
        found += self._free.final()[1]
        alts += self._free.alternatives[1:]
        self._free.reset()
        shift = a / BYTES_S - 0.5                        # temps du segment (avec son demi-silence) → temps dans utt
        # sous une télé, la meilleure hypothèse est souvent brouillée (« nos manta ») : « menteur » dans l'une des
        # suivantes compte aussi, pour le MOT seulement (le reste de la vérification lit la meilleure)
        self._alt_alike = next((fe + shift for alt in alts for fw, fs, fe in alt
                                if fw in (wakeword.current().vosk_alikes | {commands.WAKE})
                                and s - 0.15 < fs + shift < e + 0.1), None)
        return [(w, fs + shift, fe + shift, fc) for w, fc, fs, fe in found]

    def _verify(self, s: float, e: float):
        """Ce que le décodeur LIBRE entend sur le son de la commande ([s ; e], horloge commune) → événement « verify »
        juste avant « command » : l'application vérifie que la commande comprise s'y retrouve (`commands.confirmed`)."""
        hist = bytes(self._hist)
        hist_t0 = self._t - len(hist) / BYTES_S
        a = max(0, int((s - 0.2 - hist_t0) * RATE)) * 2
        b = min(len(hist), max(a, int((e + 0.3 - hist_t0) * RATE) * 2))
        self.on_event("verify", self._free_pcm(hist[a:b]))

    def _free_pcm(self, pcm: bytes) -> list:
        if self._free is None or len(pcm) < BYTES_S // 5:
            return []
        self._free.reset()
        found = []
        data = bytes(BYTES_S // 2) + pcm + bytes(BYTES_S)
        for i in range(0, len(data), 3200):
            if self._free.accept(data[i:i + 3200]):
                found += self._free.result()[1]
        found += self._free.final()[1]
        self._free.reset()
        words = [w for w, *_r in found]
        debug("relecture libre de la commande :", " ".join(words) or "—")
        return words

    def keep_awake(self):
        """Commande incomplète (« allume le », pause, « … chevet ») : l'application attend la suite."""
        self._awake_from = self._t
        self._awake_until = time.monotonic() + self.follow_s

    def _saying(self) -> bool:
        """Une phrase commencée à temps n'est pas coupée : « Mentor » … hésitation … « allume la cui|sine » finissait
        après les 6 s et partait à la poubelle (« pas de commande ensuite »). GRACE_S de plus au pire (une télé)."""
        if self.paused or self.muted or time.monotonic() > self._awake_until + GRACE_S:
            return False
        if self._sh is not None:
            return bool(self._sh.result()[1])
        return self._cmd is not None and any(w not in ("[unk]", commands.WAKE) for w in self._cmd.partial().split())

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
