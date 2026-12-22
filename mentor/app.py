"""Mentor : une instance, une fenêtre, et surtout l'écoute en arrière-plan.

Chaîne : micro (GStreamer, `backend/audio.py`) → Vosk avec la grammaire tirée des appareils d'Euryclée
(`backend/listener.py`, `commands.grammar`) → commande comprise (`commands.parse`) → envoyée à Euryclée par D-Bus
(`backend/euryclee.py`). Euryclée absente : lancée en arrière-plan, la commande attend son arrivée (15 s au plus).
L'aspirateur est passé dans Éole (décembre 2026) : ses commandes vont à Éole (mêmes méthodes, même attente), à
Euryclée seulement si Éole n'est pas installée (ancienne Euryclée).

Arrière-plan (fonctionnalité « tray », comme Sirène) : fermer la fenêtre la cache, `--background` démarre sans
fenêtre (lancement à l'ouverture de session, coché d'office au premier lancement de Mentor INSTALLÉ).
"""

from __future__ import annotations

import os
import signal
import sys
import threading
import time
from dataclasses import dataclass
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from . import APP_ID, APP_NAME, VERSION, features  # noqa: E402
from .backend import commands, vosk, wakeword  # noqa: E402
from .backend.euryclee import VACUUM_ACTIONS  # noqa: E402
from .i18n import tr  # noqa: E402
from .settings import settings  # noqa: E402

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
# confiance demandée pour « mentor ». Vu chez Tof : à 0,6, une vraie voix n'était JAMAIS prise (rien ne se passait) ;
# « Menthe or » dit par espeak : « mentor rallume chevet », mentor à 0,34. La grammaire fermée filtre déjà le reste
# (la télé donne surtout « [unk] »).
THRESHOLDS = {"strict": 0.55, "normal": 0.3, "loose": 0.15}
DESCRIBE_EVERY_S = 300
WAIT_EURYCLEE_S = 15
HISTORY = 30
MIC_RETRY_S = 5


@dataclass
class Entry:
    when: float
    heard: str
    ok: bool
    message: str


def reason_text(e: commands.NotUnderstood) -> str:
    return {
        "empty": wakeword.named(tr("Je n'ai entendu que « Mentor »")),
        "unknown": tr("Je n'ai pas compris"),
        "ambiguous": tr("Lequel ? {0}").format(e.detail),
        "missing_verb": tr("Allumer ou éteindre « {0} » ?").format(e.detail),
        "not_dimmable": tr("« {0} » ne règle pas sa luminosité").format(e.detail),
        "unknown_scene": tr("Je ne connais pas cette scène"),
        "unknown_question": tr("Je n'ai pas compris la question"),
        "no_sensor": tr("Euryclée ne connaît aucun capteur pour ça"),
        "unconfirmed": tr("Pas bien entendu « {0} » : rien fait").format(e.detail),
    }.get(e.code, tr("Je n'ai pas compris"))


class MentorApp(Adw.Application):
    TRAY_STATE, TRAY_MUTE, TRAY_SHOW, TRAY_QUIT = 1, 2, 3, 4

    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        GLib.set_application_name(APP_NAME)
        wakeword.set_word(settings["wake_word"])      # « Mentor », « Athéna » ou « Lola » (Préférences → Écoute)
        self.add_main_option("background", ord("b"), GLib.OptionFlags.NONE, GLib.OptionArg.NONE,
                             tr("Démarrer sans fenêtre, dans la barre du haut"), None)
        self.window = None
        self.tray = None
        self._held = False
        self._quitting = False
        self.state = "install"              # install, loading, listening, error
        self.error = ""
        self.listener = None
        self.mic = None
        self._load_gen = 0                  # chargements du moteur : seul le dernier compte
        self.lexicon: set = set()
        self.catalog = commands.Catalog()
        self.described = False
        self.history: list[Entry] = []
        self.level = 0.0
        self.awake = False
        self.heard = None                   # (texte, confiance de « mentor » ou None) : dernière phrase entendue
        self.euryclee = None
        self.eole = None
        self._described: dict = {}          # dernière description d'Euryclée et d'Éole (« euryclee », « eole »)
        self._pending: list = []            # (texte entendu, échéance, pour Éole ?) en attente d'Euryclée / Éole
        self._prefix = None                 # (début de commande incomplet, échéance) : « allume le » … « chevet »
        self._verify_words = None           # relecture libre de la dernière commande dite (bruit de fond)
        self._verified: list = []           # celles des morceaux d'une commande en deux temps
        self._woke_alone = False            # « Mentor » seul entendu, commande attendue
        self._notifier = None
        self.bubble = None                  # bulle d'écoute (fonctionnalité « bubble »)
        self.system_muted = False           # micro coupé dans le système (backend/sysmute.py)
        self._mute_watch = None
        self.speaker = None                 # réponse à voix haute (backend/voice.py), créée au premier usage
        self.ui_listeners: list = []        # fenêtre : fn(kind)

    # ------------------------------------------------ démarrage
    def do_startup(self):
        Adw.Application.do_startup(self)
        vosk.numeric_c()                    # GTK vient d'activer la langue du système : nombres de Vosk avec un point
        display = Gdk.Display.get_default()
        if display is not None:
            css = Gtk.CssProvider()
            css.load_from_path(os.path.join(DATA_DIR, "base.css"))
            Gtk.StyleContext.add_provider_for_display(display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            Gtk.IconTheme.get_for_display(display).add_search_path(os.path.join(DATA_DIR, "icons"))
            Gtk.Window.set_default_icon_name(APP_ID)
        from .ui.preferences import apply_theme
        apply_theme()
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda: (self._quit(), False)[1])
        for name, cb, accels in (("preferences", self._prefs, ["<Control>comma"]),
                                 ("about", self._about, []),
                                 ("mute", self.toggle_mute, ["<Control>m"]),
                                 ("quit", self._quit, ["<Control>q"])):
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda _a, _p, cb=cb: cb())
            self.add_action(a)
            if accels:
                self.set_accels_for_action(f"app.{name}", accels)
        settings.connect(self._on_setting)
        self._first_run_autostart()
        self._sync_tray()
        conn = self.get_dbus_connection()
        if conn is not None:
            from .backend.euryclee import Euryclee
            self.euryclee = Euryclee(conn, self._euryclee_presence)
            from .backend.euryclee import Eole
            self.eole = Eole(conn, self._eole_presence)
        from .backend.sysmute import MuteWatcher
        self._mute_watch = MuteWatcher(self._system_mute, lambda: settings["microphone"])
        self._mute_watch.start()
        GLib.idle_add(lambda: (self.sync_bubble(), False)[1])
        GLib.timeout_add_seconds(DESCRIBE_EVERY_S, lambda: (self.refresh_describe(), True)[1])
        self.start_engine()

    def _first_run_autostart(self):
        """Comme Sirène : Mentor est fait pour tourner en fond — coché d'office au premier lancement de Mentor
        INSTALLÉ, une seule fois (décoché ensuite, il le reste)."""
        from . import autostart
        from .ui import notify
        if settings["autostart_offered"] or not notify.installed():
            return
        settings["autostart_offered"] = True
        if not autostart.enabled():
            autostart.set_enabled(True)
            self._autostart_news = True

    def do_command_line(self, cmd):
        if cmd.get_options_dict().contains("background") and self.window is None and features.enabled("tray"):
            self._hold()
        else:
            self.activate()
        return 0

    def do_activate(self):
        self.show_window()

    def show_window(self):
        if self.window is None:
            from .ui.window import MainWindow
            self.window = MainWindow(self)
            self.window.connect("destroy", lambda *_: setattr(self, "window", None))
        self.window.present()
        self._release()
        self.sync_bubble()
        if getattr(self, "_autostart_news", False):
            self._autostart_news = False
            from .ui.common import toast
            toast(self.window, tr("Mentor se lancera à l'ouverture de session (Préférences pour changer)"), timeout=8)

    def window_closing(self) -> bool:
        """True : fenêtre cachée, Mentor continue d'écouter (s'il y a une barre pour son icône)."""
        from .tray import bar_present
        if self._quitting or not features.enabled("tray"):
            return False
        if not (self.tray is not None and self.tray.registered or bar_present()):
            return False
        self.window.set_visible(False)
        self._hold()
        self.sync_bubble()
        return True

    def _hold(self):
        if not self._held:
            self.hold()
            self._held = True

    def _release(self):
        if self._held:
            self.release()
            self._held = False

    def _quit(self):
        self._quitting = True
        if self.window is not None:
            self.window.close()
        self._release()
        self.quit()

    def do_shutdown(self):
        if self.speaker is not None:
            self.speaker.stop()
        if self._mute_watch is not None:
            self._mute_watch.stop()
        self._hide_bubble()
        self.stop_engine()
        if self.tray is not None:
            self.tray.hide()
        for client in (self.euryclee, self.eole):
            if client is not None:
                client.close()
        Adw.Application.do_shutdown(self)

    def emit(self, kind: str):
        for cb in list(self.ui_listeners):
            cb(kind)
        if kind == "state":
            self.sync_bubble()
            if self.bubble is not None:
                self.bubble.idle()
        if self.tray is not None:
            self.tray.update()

    # ------------------------------------------------ moteur
    def start_engine(self):
        self.stop_engine()
        if not vosk.installed():
            self.state = "install"
            self.emit("state")
            return
        self.state = "loading"
        self.emit("state")
        path = vosk.model_path()
        gen = self._load_gen

        def load():
            try:
                words = vosk.model_words(path)
            except Exception:                            # noqa: BLE001 — jamais « Préparation… » pour toujours
                words = set()
            GLib.idle_add(lambda: (self._loaded(path, words, gen), False)[1])
        threading.Thread(target=load, daemon=True).start()

    def _loaded(self, path: str, words: set, gen: int):
        if gen != self._load_gen:
            return                          # redémarré deux fois de suite : le premier écouteur restait en mémoire
        from .backend.listener import Listener
        self.lexicon = words
        self._listener_gen = getattr(self, "_listener_gen", 0) + 1
        gen = self._listener_gen
        self.listener = Listener(path, lambda k, d: self._post(k, d, gen),
                                 threshold=THRESHOLDS.get(settings["sensitivity"], 0.3),
                                 follow_s=float(settings["follow_s"]),
                                 first_word=settings["sensitivity"] == "strict", sherpa=self.sherpa_wanted())
        self.listener.muted = settings["muted"]
        self._apply_grammar()
        self.listener.start()
        self.refresh_describe()

    @staticmethod
    def sherpa_wanted() -> bool:
        """Écoute améliorée : fonctionnalité active ET sherpa-onnx installé."""
        from .backend import sherpa
        return features.enabled("sherpa") and sherpa.installed()

    def install_sherpa(self, log, progress, done):
        """sherpa-onnx + Kroko, dans un fil (comme `install_voice`) ; l'écoute redémarre avec eux."""
        from .backend import installer, sherpa
        cancel = threading.Event()

        def work():
            err = None
            try:
                sherpa.install(lambda s: GLib.idle_add(lambda: (log(s), False)[1]),
                               lambda f: GLib.idle_add(lambda: (progress(f), False)[1]), cancel)
            except installer.InstallError as e:
                err = str(e)
            except Exception as e:                       # noqa: BLE001
                err = repr(e)

            def finish():
                done(err)
                if err is None and self.listener is not None:
                    self.start_engine()
                return False
            GLib.idle_add(finish)
        threading.Thread(target=work, daemon=True).start()
        return cancel

    def _start_mic(self):
        from .backend.audio import Microphone
        if self.mic is not None:
            self.mic.stop()
        try:
            mic = Microphone(self.listener.feed, self._on_level, settings["microphone"],
                             lambda msg: self._mic_error(msg) if self.mic is mic else None)
            self.mic = mic
            ok = mic.start()
        except GLib.Error as e:
            ok, self.error = False, e.message
        if not ok:
            self.mic = None
            self._mic_error(self.error or tr("Micro introuvable"))
            return
        self.error = ""
        if self.state == "error":           # autre micro choisi après une panne : il restait « indisponible »
            self.state = "listening"
            self.emit("state")

    def stop_engine(self):
        self._load_gen += 1
        if getattr(self, "_retry_id", 0):
            GLib.source_remove(self._retry_id)
            self._retry_id = 0
        if self.mic is not None:
            self.mic.stop()
            self.mic = None
        if self.listener is not None:
            self.listener.stop()
            self.listener = None

    def _mic_error(self, message: str):
        """Micro absent ou PipeWire pas encore là (lancement à l'ouverture de session : Mentor peut démarrer AVANT
        le serveur de son) : nouvel essai toutes les 5 s."""
        self.state, self.error = "error", message
        self.emit("state")
        if self.mic is not None:
            self.mic.stop()
            self.mic = None
        if not getattr(self, "_retry_id", 0):
            self._retry_id = GLib.timeout_add_seconds(MIC_RETRY_S, self._retry_mic)

    def _retry_mic(self):
        self._retry_id = 0
        if self.listener is not None and self.listener.ready and self.mic is None:
            self.state = "listening"
            self._start_mic()
            if self.mic is not None:
                self.emit("state")
        return False

    def _on_level(self, value: float):
        self.level = value                  # fil de GStreamer : lu par la fenêtre (minuteur)

    def _post(self, kind, data, gen=None):
        def run():
            # un écouteur remplacé (mot d'activation changé deux fois de suite, écoute redémarrée) : ses derniers
            # événements arrivent après coup — ignorés (« ready » démarrait le micro sur un écouteur disparu)
            if gen is None or (self.listener is not None and gen == getattr(self, "_listener_gen", gen)):
                self._listener_event(kind, data)
            return False
        GLib.idle_add(run)

    def _listener_event(self, kind, data):
        if kind == "ready":
            self.state = "listening"
            self.emit("state")
            self._start_mic()
        elif kind == "error":
            self.state, self.error = "error", str(data)
            self.emit("state")
        elif kind == "mentor":
            if self.bubble is not None:
                self.bubble.listening()
        elif kind == "wake":
            if self.bubble is not None:
                self.bubble.listening()
            self._woke_alone = True
            self.awake = True
            self._sound("wake")
            self.emit("wake")
            self.refresh_describe()
        elif kind == "sleep":
            self.awake = False
            self.emit("wake")
            # jamais un « rien » silencieux (vu chez Tof : rien ne se passait, rien dans l'historique)
            if self._prefix is not None:
                text = self._prefix[0]
                self._prefix = None
                self._result(text, False, tr("Commande incomplète : la suite n'est pas venue"))
            elif self._woke_alone:
                self._result(commands.WAKE, False, wakeword.named(tr("« Mentor » entendu, mais pas de commande ensuite")))
            elif self.bubble is not None:
                self.bubble.idle()
            self._woke_alone = False
        elif kind == "verify":
            self._verify_words = data                    # relecture libre du son de la commande qui suit
        elif kind == "command":
            self._woke_alone = False
            heard, self._verify_words = self._verify_words, None
            self.run_command(data, heard=heard)
        elif kind == "heard":
            self.heard = data
            self.emit("heard")
            text, conf = data
            said = " ".join(w for w in text.split() if w != commands.WAKE)
            if self.bubble is not None and said and (conf is None or self.listener is None or conf >= self.listener.threshold):
                self.bubble.heard(said)

    def _apply_grammar(self):
        if self.listener is not None:
            self.listener.set_grammar(commands.grammar(self.catalog))

    def toggle_mute(self):
        self.set_muted(not settings["muted"])

    def set_muted(self, muted: bool):
        settings["muted"] = muted
        if self.listener is not None:
            self.listener.muted = muted
        self.level = 0.0
        self.emit("state")

    def _system_mute(self, muted: bool):
        self.system_muted = muted
        self.emit("state")                  # bulle, état de la fenêtre, icône de la barre

    # ------------------------------------------------ bulle d'écoute
    def sync_bubble(self):
        """Bulle ou orbe (réglage `listen_display`) montrée tant que Mentor tourne en arrière-plan (fenêtre principale
        cachée), fonctionnalité active. L'orbe disparaît aussi micro coupé dans Mentor (demande de Tof)."""
        # micro coupé dans le système : bulle retirée, elle revient quand on le rouvre (demande de Tof)
        want = (features.enabled("bubble") and not self._quitting and self.state != "install"
                and not self.system_muted and not (settings["muted"] and settings["listen_display"] == "orb")
                and (self.window is None or not self.window.get_visible()))
        if want and self.bubble is not None and self.bubble.kind != settings["listen_display"]:
            self._hide_bubble()                 # orbe ↔ bulle changé dans les Préférences
        if want and self.bubble is None:
            if settings["listen_display"] == "orb":
                from .ui.orb import Orb as Display
            else:
                from .ui.bubble import Bubble as Display
            self.bubble = Display(self)
            self.bubble.present()
        elif not want:
            self._hide_bubble()

    def _hide_bubble(self):
        if self.bubble is not None:
            b, self.bubble = self.bubble, None
            b.destroy()

    # ------------------------------------------------ Euryclée
    def _euryclee_presence(self, present: bool):
        self.emit("euryclee")
        if present:
            self.refresh_describe()

    def _eole_presence(self, present: bool):
        if present:
            self.refresh_describe()
        else:
            self._described.pop("eole", None)

    def refresh_describe(self):
        """Euryclée (appareils, scènes) et Éole (aspirateurs) décrits chacun de leur côté, réunis dans un catalogue."""
        for key, client in (("euryclee", self.euryclee), ("eole", self.eole)):
            if client is not None and client.present:
                client.describe(lambda data, err, key=key: self._described_by(key, data))

    def _described_by(self, key: str, data):
        if data is None:
            return
        self._described[key] = data
        cat = commands.Catalog.from_describe(self.merged_describe(), self.lexicon or None)
        changed = commands.grammar(cat) != commands.grammar(self.catalog)
        self.catalog = cat
        if key == "euryclee":
            self.described = True
        if changed:
            self._apply_grammar()
        self.emit("catalog")
        self._flush_pending()

    def merged_describe(self) -> dict:
        """Appareils et scènes d'Euryclée, aspirateurs d'Éole (ceux d'une ancienne Euryclée si Éole n'en a pas)."""
        eur = dict(self._described.get("euryclee") or {})
        vacuums = (self._described.get("eole") or {}).get("vacuums")
        if vacuums:
            eur["vacuums"] = vacuums
        return eur

    def _vacuum_client(self):
        """Éole si elle est là ou installée, sinon Euryclée (avant sa 1.0.0, l'aspirateur y était)."""
        if self.eole is not None and (self.eole.present or self.eole.can_launch()):
            return self.eole
        return self.euryclee

    def launch_euryclee(self) -> bool:
        return self.euryclee is not None and self.euryclee.launch()

    # ------------------------------------------------ commandes
    def run_command(self, text: str, heard: Optional[list] = None):
        """Commande entendue (ou tapée) : comprise d'après les appareils connus, envoyée à Euryclée. `heard` : ce que
        le décodeur libre a relu sur le même son (commande dite) ; None pour une commande tapée."""
        if self._prefix is not None and time.monotonic() < self._prefix[1]:
            text = f"{self._prefix[0]} {text}"           # « allume le » … « chevet »
            if heard is not None:
                heard = self._verified + heard
        self._prefix = None
        self._verified = []
        if commands.incomplete(text) and self.listener is not None:
            self._verified = list(heard or [])
            from .backend.listener import GRACE_S
            self._prefix = (text, time.monotonic() + float(settings["follow_s"]) + GRACE_S)
            self.listener.keep_awake()
            if self.bubble is not None:
                self.bubble.listening(text + " …")
            self.awake = True
            self._sound("wake")
            self.emit("wake")
            return
        self.awake = False
        self.emit("wake")
        try:
            # la première forme complète : les mots d'une télé qui parle encore ne s'y ajoutent pas
            cmd = commands.parse_first(text, self.catalog) if heard is not None else commands.parse(text, self.catalog)
            if heard is not None and not commands.confirmed(cmd, heard, self.catalog):
                if os.environ.get("MENTOR_DEBUG"):
                    print(f"[mentor] « {text} » pas confirmé par la relecture libre (« {' '.join(heard) or '—'} ») :"
                          " rien fait", file=sys.stderr, flush=True)
                raise commands.NotUnderstood("unconfirmed", text)
        except commands.NotUnderstood as e:
            if not self.described and self.euryclee is not None and not self.euryclee.present:
                self._wait_euryclee(None, text)          # appareils pas encore connus : Euryclée d'abord
                return
            if (e.code != "unconfirmed" and "eole" not in self._described and self.eole is not None
                    and not self.eole.present and self.eole.can_launch()):
                self._wait_euryclee(None, text, self.eole)   # aspirateurs pas encore connus : Éole d'abord
                return
            from . import answers
            self._result(text, False, reason_text(e), spoken=answers.spoken_failure(e.code, e.detail, reason_text(e)))
            return
        if self.euryclee is None:
            self._result(text, False, tr("Pas de bus de session"))
            return
        if cmd.action in VACUUM_ACTIONS:
            client = self._vacuum_client()
            if not client.present:
                self._wait_euryclee(cmd, text, client)
                return
            client.execute(cmd, lambda ok, msg: self._done(text, cmd, ok, msg))
            return
        if not self.euryclee.present:
            self._wait_euryclee(cmd, text)
            return
        if cmd.action == "question":                     # valeurs relues MAINTENANT : jamais celles d'il y a 5 min
            self.euryclee.describe(lambda data, err: self._answered(text, cmd, data, err))
            return
        self.euryclee.execute(cmd, lambda ok, msg: self._done(text, cmd, ok, msg))

    def _message(self, cmd: commands.Command, ok: bool, msg: str) -> str:
        if cmd.action == "tab":
            from .i18n import ntr
            n = int(msg) if msg.isdigit() else 0
            if not n:
                return tr("Aucun appareil à commander")
            return (ntr("{n} appareil allumé", "{n} appareils allumés", n) if cmd.on
                    else ntr("{n} appareil éteint", "{n} appareils éteints", n)).format(n=n)
        if ok:
            from . import answers
            return answers.done_text(cmd, msg)          # en français : phrase accordée (« La cuisine est allumée »)
        return msg

    def _wait_euryclee(self, cmd, text, client=None):
        """Lance Euryclée (ou Éole : `client`) et garde la commande jusqu'à son arrivée sur le bus."""
        client = client or self.euryclee
        eole = client is not None and client is self.eole
        waiting = any(p[2] == eole for p in self._pending)
        if client is None or not (waiting or client.launch()):
            self._result(text, False, tr("Éole n'est pas lancée") if eole else tr("Euryclée n'est pas lancée"))
            return
        self._pending.append((text, time.monotonic() + WAIT_EURYCLEE_S, eole))
        GLib.timeout_add_seconds(WAIT_EURYCLEE_S + 1, self._pending_timeout)

    def _pending_timeout(self):
        late = [p for p in self._pending if time.monotonic() >= p[1]]
        self._pending = [p for p in self._pending if p not in late]
        for text, _end, eole in late:
            self._result(text, False, tr("Éole ne répond pas") if eole else tr("Euryclée ne répond pas"))
        return False

    def _flush_pending(self):
        """Toutes les commandes qui attendaient ce service (une deuxième effaçait la première, sans rien dire)."""
        ready = [p for p in self._pending if ("eole" if p[2] else "euryclee") in self._described
                 and (self.eole if p[2] else self.euryclee).present]
        self._pending = [p for p in self._pending if p not in ready]
        for text, _end, _eole in ready:
            self.run_command(text)                       # comprise de nouveau, avec les appareils connus

    def _answered(self, heard: str, cmd, data, err):
        from . import answers
        if err is not None or data is None:
            self._result(heard, False, tr("Euryclée ne répond pas"), question=True)
            return
        ok, msg = answers.answer(cmd, data)
        self._result(heard, ok, msg, question=True)

    def _done(self, heard: str, cmd, ok: bool, msg: str):
        from . import answers
        message = self._message(cmd, ok, msg)
        self._result(heard, ok, message, spoken=answers.spoken_done(cmd, message) if ok else None)

    def _result(self, heard: str, ok: bool, message: str, question: bool = False, spoken: Optional[str] = None):
        """`message` : historique, orbe, notification (phrase complète) ; `spoken` : ce que dit la voix (court)."""
        self.history.insert(0, Entry(time.time(), heard, ok, message))
        del self.history[HISTORY:]
        if not self.say(spoken or message, ok, question=question):                    # la voix remplace le son de fin
            self._sound("ok" if ok else "fail")
        if self.bubble is not None:
            self.bubble.result(heard, ok, message)
        if features.enabled("notify") and (self.window is None or not self.window.is_active()):
            from .ui.notify import Notifier
            if self._notifier is None:
                self._notifier = Notifier(self)
            self._notifier.send("result", f"« {heard} »", message, APP_ID + "-symbolic", transient=True)
        self.emit("history")

    # ------------------------------------------------ voix (demande de Tof)
    def say(self, message: str, ok: bool = True, force: bool = False, question: bool = False) -> bool:
        """Dit le résultat (fonctionnalité « voice », réglage `voice_mode`). Vrai si une voix va le dire. La réponse à
        une question est toujours dite (« seulement quand ça rate » ne vaut que pour les commandes)."""
        from .backend import voice
        if not force and (not features.enabled("voice")
                          or (ok and settings["voice_mode"] == "errors" and not question)):
            return False
        if not voice.available():
            return False
        if wakeword.find(wakeword.words(message)) or "mentor" in message.lower():   # jamais son mot : il se réveillerait
            message = tr("Je n'ai pas entendu la commande")
        if self.speaker is None:
            self.speaker = voice.Speaker(self._speaking)
        self.speaker.volume = settings["voice_volume"] / 100
        self.speaker.say(message)
        return True

    def _speaking(self, on: bool):
        if self.listener is not None:
            self.listener.paused = on
        self.emit("speaking")

    def install_voice(self, log, progress, done):
        """Piper + siwis, dans un fil ; rappels repassés dans la boucle GLib (comme `install`)."""
        from .backend import installer, voice
        cancel = threading.Event()

        def work():
            err = None
            try:
                voice.install(lambda s: GLib.idle_add(lambda: (log(s), False)[1]),
                              lambda f: GLib.idle_add(lambda: (progress(f), False)[1]), cancel)
            except installer.InstallError as e:
                err = str(e)
            except Exception as e:                       # noqa: BLE001
                err = repr(e)
            GLib.idle_add(lambda: (done(err), False)[1])
        threading.Thread(target=work, daemon=True).start()
        return cancel

    def _sound(self, kind: str):
        if features.enabled("sounds"):
            from .backend import sounds
            sounds.play(kind)

    # ------------------------------------------------ installation
    def install(self, log, progress, done):
        """Dans un fil ; `log` / `progress` / `done(err)` repassés dans la boucle GLib."""
        from .backend import installer
        cancel = threading.Event()
        self._install_cancel = cancel

        def work():
            err = None
            try:
                installer.install("fr", lambda s: GLib.idle_add(lambda: (log(s), False)[1]),
                                  lambda f: GLib.idle_add(lambda: (progress(f), False)[1]), cancel)
            except installer.InstallError as e:
                err = str(e)
            except Exception as e:                       # noqa: BLE001 — jamais un fil muet
                err = repr(e)
            GLib.idle_add(lambda: (done(err), self.start_engine() if err is None else None, False)[2])
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------ réglages, icône de la barre
    def _on_setting(self, key, _value):
        if key == "voice_volume" and self.speaker is not None:
            self.speaker.volume = settings["voice_volume"] / 100
        if key == "listen_display":
            self.sync_bubble()
        if key == "wake_word":
            wakeword.set_word(settings["wake_word"])
            if self.listener is not None:
                self.start_engine()                      # grammaires refaites avec le nouveau mot
            self.emit("catalog")                         # exemples de la fenêtre
            self.emit("history")                         # sa ligne d'aide cite le mot
            self.emit("state")
        if key == "features":
            self._sync_tray()
            self.sync_bubble()
            if self.listener is not None and self.listener.use_sherpa != self.sherpa_wanted():
                self.start_engine()                      # écoute améliorée allumée / coupée : écouteur refait
        elif key == "microphone" and self.listener is not None and self.listener.ready:
            self._start_mic()
        if key == "microphone" and self._mute_watch is not None:
            self._mute_watch.refresh()      # l'autre micro est peut-être coupé, lui
        elif key in ("sensitivity", "follow_s") and self.listener is not None:
            self.listener.threshold = THRESHOLDS.get(settings["sensitivity"], 0.3)
            self.listener.follow_s = float(settings["follow_s"])
            self.listener.first_word = settings["sensitivity"] == "strict"

    def _sync_tray(self):
        if features.enabled("tray"):
            if self.tray is None:
                from .tray import Tray
                self.tray = Tray(self)
            self.tray.show()
        elif self.tray is not None:
            self.tray.hide()
            self.tray = None
            if self.window is None or not self.window.get_visible():
                self._release()

    def status_text(self) -> str:
        if self.state == "install":
            return tr("Moteur de reconnaissance à installer")
        if self.state == "loading":
            return tr("Préparation…")
        if self.state == "error":
            return tr("Micro indisponible")
        if settings["muted"]:
            return tr("Micro coupé")
        if self.system_muted:
            return tr("Micro coupé dans le système")
        if self.awake:
            return tr("J'écoute votre commande…")
        return wakeword.named(tr("À l'écoute de « Mentor »"))

    def tray_text(self) -> str:
        return self.status_text()

    def tray_icon(self) -> str:
        off = settings["muted"] or self.system_muted or self.state != "listening"
        return "microphone-disabled-symbolic" if off else APP_ID

    def tray_items(self):
        from .tray import SEPARATOR, item
        return [(self.TRAY_STATE, item(self.tray_text(), enabled=False)), (10, SEPARATOR),
                (self.TRAY_MUTE, item(tr("Rouvrir le micro") if settings["muted"] else tr("Couper le micro"))),
                (self.TRAY_SHOW, item(tr("Afficher Mentor"))), (11, SEPARATOR),
                (self.TRAY_QUIT, item(tr("Quitter")))]

    def tray_activate(self, i):
        if i == self.TRAY_MUTE:
            self.toggle_mute()
        elif i == self.TRAY_SHOW:
            self.show_window()
        elif i == self.TRAY_QUIT:
            self._quit()

    # ------------------------------------------------ fenêtres
    def _prefs(self):
        from .ui.preferences import PreferencesWindow
        PreferencesWindow(self.window).present()

    def _about(self):
        about = Adw.AboutWindow(
            transient_for=self.window, application_name=APP_NAME, application_icon=APP_ID, version=VERSION,
            developer_name="Tof", license_type=Gtk.License.GPL_3_0,
            comments=tr("Votre maison à la voix, sans Internet"),
            website="https://github.com/ToFpon/mentor", issue_url="https://github.com/ToFpon/mentor/issues")
        about.add_credit_section(tr("Reconnaissance vocale"), [
            "Vosk (Alpha Cephei, Apache-2.0) https://alphacephei.com/vosk/",
            "sherpa-onnx (k2-fsa, Apache-2.0) https://github.com/k2-fsa/sherpa-onnx",
            "Kroko ASR (Banafo, CC-BY-SA) https://huggingface.co/Banafo/Kroko-ASR"])
        about.add_legal_section("Vosk", "Copyright 2019-2022 Alpha Cephei Inc.", Gtk.License.APACHE_2_0, None)
        about.add_legal_section("sherpa-onnx", "Copyright 2022-2026 Xiaomi Corporation (k2-fsa)",
                                Gtk.License.APACHE_2_0, None)
        about.add_legal_section("Kroko ASR", "Banafo — modèle communautaire français",
                                Gtk.License.CUSTOM, "CC-BY-SA https://huggingface.co/Banafo/Kroko-ASR")
        about.add_credit_section(tr("Voix"), [
            "Piper (Michael Hansen, MIT) https://github.com/rhasspy/piper",
            "siwis — SIWIS French Speech Synthesis Database (University of Edinburgh, CC-BY 4.0) "
            "https://datashare.is.ed.ac.uk/handle/10283/2353"])
        about.add_legal_section("Piper", "Copyright 2022 Michael Hansen", Gtk.License.MIT_X11, None)
        about.add_credit_section(tr("Remerciements"), ["Ponce De Leon https://forum.zorin.com/u/Ponce-De-Leon"])
        about.present()


def _process_name(name: str):
    """« mentor » dans le Moniteur système, ps, killall (le lanceur est `python3 -c …`). Repris d'Odysseus."""
    try:
        import ctypes
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl(15, ctypes.c_char_p(name.encode()[:15]), 0, 0, 0)     # 15 = PR_SET_NAME
    except (OSError, AttributeError):
        pass


def main(argv=None) -> int:
    if "--version" in (argv or sys.argv[1:]):
        print(f"{APP_NAME} {VERSION}")
        return 0
    _process_name("mentor")
    GLib.set_prgname(APP_ID)
    return MentorApp().run(argv if argv is not None else sys.argv)
