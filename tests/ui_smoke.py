"""Essai de l'interface de bout en bout : installation (faux serveur), puis — si Vosk, le modèle français et espeak-ng
sont là (MENTOR_VOSK_LIB / MENTOR_VOSK_MODEL ou ~/.local/share/mentor) — une VRAIE phrase dite par espeak-ng, lue
comme un micro (MENTOR_AUDIO_FILE), reconnue, comprise et envoyée au faux Euryclée ; commandes tapées, historique,
exemples, noms inaudibles, micro coupé, icône de la barre, fenêtre cachée, préférences.

    dbus-run-session -- xvfb-run -a python3.12 tests/ui_smoke.py      # doit finir par « Aucune erreur. »
"""

import os
import shutil
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import voices  # noqa: E402  (avant le changement de XDG_DATA_HOME)
REAL_DATA = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "mentor")
REAL_LIB = os.environ.pop("MENTOR_VOSK_LIB", None) or os.path.join(REAL_DATA, "vosk", "libvosk.so")
REAL_MODEL = os.environ.pop("MENTOR_VOSK_MODEL", None) or os.path.join(REAL_DATA, "models", "vosk-model-small-fr-0.22")
TMP = tempfile.mkdtemp(prefix="mentor-ui-")
for k, d in (("XDG_CONFIG_HOME", "cfg"), ("XDG_DATA_HOME", "data"), ("XDG_CACHE_HOME", "cache")):
    os.environ[k] = os.path.join(TMP, d)
    os.makedirs(os.environ[k])

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import GLib, Gtk  # noqa: E402

from mentor import features  # noqa: E402
from mentor.app import MentorApp  # noqa: E402
from mentor.backend import vosk  # noqa: E402
from mentor.settings import settings  # noqa: E402
from mentor.ui import window as uiw  # noqa: E402

# faux pactl (micro coupé dans le système) : « subscribe » suit le fichier events, « get-source-mute » lit mute
PACTL = os.path.join(TMP, "pactl")
os.makedirs(PACTL)
with open(os.path.join(PACTL, "mute"), "w") as _f:
    _f.write("Mute: no\n")
open(os.path.join(PACTL, "events"), "w").close()
with open(os.path.join(PACTL, "pactl"), "w") as _f:
    _f.write(f"""#!/bin/sh
case "$1" in
  subscribe) exec tail -n0 -F "{PACTL}/events" ;;
  get-source-mute) echo "$2" >> "{PACTL}/asked"; cat "{PACTL}/mute" ;;
esac
""")
os.chmod(os.path.join(PACTL, "pactl"), 0o755)
os.environ["PATH"] = PACTL + os.pathsep + os.environ["PATH"]

# faux Piper (réponse à voix haute) : une ligne → un .wav ; lu par un fakesink. Voix coupée jusqu'à l'étape « voix »
# (elle couperait l'écoute pendant qu'elle parle : les étapes de vraie reconnaissance n'en veulent pas).
SAID = os.path.join(TMP, "said.txt")
with open(os.path.join(TMP, "piper"), "w") as _f:
    _f.write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.join(HERE, "fake_piper.py")}" "$@"\n')
os.chmod(os.path.join(TMP, "piper"), 0o755)
open(os.path.join(TMP, "siwis.onnx"), "w").close()
os.environ.update(MENTOR_PIPER=os.path.join(TMP, "piper"), MENTOR_PIPER_VOICE=os.path.join(TMP, "siwis.onnx"),
                  FAKE_PIPER_LOG=SAID, MENTOR_VOICE_SINK="fakesink sync=true")
features.set_enabled("voice", False)


def uiw_rgb(w):
    c = w.get_color()
    return (round(c.red, 2), round(c.green, 2), round(c.blue, 2))


def system_mute(on: bool):
    with open(os.path.join(PACTL, "mute"), "w") as f:
        f.write("Mute: yes\n" if on else "Mute: no\n")
    with open(os.path.join(PACTL, "events"), "a") as f:
        f.write("Event 'change' on source #57\n")


app = MentorApp()
errors: list[str] = []
steps = []
REAL = os.path.isfile(REAL_LIB) and os.path.isdir(REAL_MODEL) and voices.available()


class Wait:
    def __init__(self, seconds=0.3, until=None):
        self.seconds, self.until = seconds, until


def step(fn):
    steps.append(fn)
    return fn


def check(cond, msg):
    print(("✓ " if cond else "✗ ") + msg)
    if not cond:
        errors.append("ÉCHEC : " + msg)


CRITICALS = []
_err_r, _err_w = os.pipe()
_err_orig = os.dup(2)
os.dup2(_err_w, 2)


def _tee():
    with os.fdopen(_err_r, "rb", 0) as f:
        for line in iter(f.readline, b""):
            os.write(_err_orig, line)
            if (b"-CRITICAL **" in line or b"-WARNING **" in line) and b"a11y" not in line:
                CRITICALS.append(line.decode("utf-8", "replace").strip())


import threading  # noqa: E402

threading.Thread(target=_tee, daemon=True).start()


@step
def installation(win):
    check(app.state == "install" and win.stack.get_visible_child_name() == "install",
          "sans moteur : page d'installation")
    # faux serveur : de faux fichiers, leur empreinte remplace la vraie le temps du test
    import test_engine as te
    t = te.InstallerTest("test_install_verified")
    t.setUp()
    try:
        win.install()
        yield Wait(10, until=lambda: vosk.installed() and win.install_button.get_sensitive())
        check(vosk.installed() and "SHA-256" in win.install_log.get_label(), "installé : empreinte vérifiée, journal")
        yield Wait(5, until=lambda: app.state == "error")
        check(app.state == "error", "faux moteur : erreur claire, pas de plantage")
    finally:
        t.tearDown()


@step
def historique_vide(win):
    check(win.history_group.get_visible() and len(list(win.history_box)) == 1, "historique vide : visible, avec un mot")
    yield Wait(0.05)


@step
def euryclee_absente(win):
    check(win.banner.get_revealed(), "Euryclée absente : bandeau « Lancer Euryclée »")
    os.environ["MENTOR_EURYCLEE_CMD"] = f"{sys.executable} {os.path.join(HERE, 'fake_euryclee.py')}"
    app.run_command("allume le chevet")
    app.run_command("éteins la cuisine")            # avant qu'elle soit là : la première était oubliée sans rien dire
    yield Wait(10, until=lambda: len(FAKE_CALLS()) > 1)
    calls = FAKE_CALLS()
    check(("SetPower", ("l3", False)) in calls, "deux commandes en attente d'Euryclée : les deux sont faites")
    check(("SetPower", ("l2", True)) in calls and app.history[0].ok,
          f"Euryclée lancée à la demande, la commande attendue puis faite ({calls})")
    check(not win.banner.get_revealed(), "Euryclée présente : bandeau retiré")
    yield Wait(0.2)


def FAKE_CALLS():
    """Appels reçus par le faux Euryclée lancé à part (il les écrit dans un fichier)."""
    path = os.path.join(TMP, "calls.txt")
    if not os.path.exists(path):
        return []
    import ast
    return [ast.literal_eval(line) for line in open(path, encoding="utf-8") if line.strip()]


@step
def commandes_tapees(win):
    win.try_row.set_text("Mets le salon à cinquante")
    win._typed()
    yield Wait(4, until=lambda: ("SetBrightness", ("l1", 50)) in FAKE_CALLS())
    check(("SetBrightness", ("l1", 50)) in FAKE_CALLS(), "commande tapée : luminosité envoyée")
    win.try_row.set_text("allume le grille-pain")
    win._typed()
    yield Wait(0.5)
    check(not app.history[0].ok and app.history[0].message == uiw.tr("Je n'ai pas compris"),
          "commande incomprise : dite telle quelle dans l'historique")
    check(len(list(win.history_box)) >= 3, "historique affiché")
    # questions (demande de Tof) : réponse d'après un Describe relu, et RIEN de commandé ; en français, accordée
    from mentor import answers
    from mentor.backend import commands as cmds
    from samples import DESCRIBE
    before = len(FAKE_CALLS())
    for text in ("quelle température dans la salle de bain", "est-ce que la porte d'entrée est fermée",
                 "est-ce que le chevet est éteint"):
        win.try_row.set_text(text)
        win._typed()
        yield Wait(4, until=lambda: app.history and app.history[0].heard == text)
        h = app.history[0]
        want = answers.answer(cmds.parse(text, app.catalog), DESCRIBE)[1]
        check(h.heard == text and h.ok and h.message == want, f"question : {h.message}")
    if answers.french_ui():
        check(app.history[0].message == "Le chevet est éteint", "en français : réponse accordée")
    check(len(FAKE_CALLS()) == before, "une question ne commande rien (aucun appel à Euryclée hors Describe)")
    ex = uiw.examples(app.catalog)
    check(any("Plafonnier salon" in e for e in ex) and any("Séjour" in e for e in ex),
          f"exemples faits avec les appareils d'Euryclée ({len(ex)})")


@step
def aspirateur_dans_eole(win):
    """L'aspirateur est passé d'Euryclée à Éole : Éole lancée à la demande, la commande lui est envoyée."""
    os.environ["MENTOR_EOLE_CMD"] = f"{sys.executable} {os.path.join(HERE, 'fake_euryclee.py')} --eole"
    app.run_command("aspirateur dans la cuisine")
    yield Wait(10, until=lambda: ("Eole.VacuumRooms", ("v1", ["Cuisine"])) in FAKE_CALLS())
    calls = FAKE_CALLS()
    check(("Eole.VacuumRooms", ("v1", ["Cuisine"])) in calls and app.history[0].ok,
          f"Éole lancée à la demande, l'aspirateur commandé par elle ({calls[-1:]})")
    check(not any(c[0] in ("Vacuum", "VacuumRooms") for c in calls), "rien envoyé à Euryclée pour l'aspirateur")
    app.run_command("aspirateur rentre")
    yield Wait(4, until=lambda: ("Eole.Vacuum", ("v1", "dock")) in FAKE_CALLS())
    check(("Eole.Vacuum", ("v1", "dock")) in FAKE_CALLS(), "Éole déjà là : commande envoyée tout de suite")


@step
def vraie_voix(win):
    if not REAL:
        print("(Vosk, le modèle ou la voix Piper absents : vraie reconnaissance sautée)")
        return
    wav = os.path.join(TMP, "dit.wav")
    voices.say_wav("Mentor, éteins le chevet", wav)
    os.environ["MENTOR_VOSK_LIB"], os.environ["MENTOR_VOSK_MODEL"] = REAL_LIB, REAL_MODEL
    os.environ["MENTOR_AUDIO_FILE"] = wav
    app.start_engine()
    yield Wait(20, until=lambda: ("SetPower", ("l2", False)) in FAKE_CALLS())
    check(("SetPower", ("l2", False)) in FAKE_CALLS(),
          f"vraie phrase (Piper) → Vosk → « éteins le chevet » → Euryclée ({app.history[0].heard})")
    check(app.state == "listening" and len(app.lexicon) > 100000, "à l'écoute, vocabulaire du modèle lu")
    check(win.heard_label.get_visible() and "éteins le chevet" in win.heard_label.get_label(),
          f"ce que Vosk a entendu est montré ({win.heard_label.get_label()})")
    from mentor.backend import commands
    hard = [r.get_title() for r in win.hard_box]
    want = [n for n, _m in commands.unhearable(app.catalog, app.lexicon)]
    check(hard == want and "Xiaomi X20+" not in hard,
          f"noms inaudibles = ceux du modèle (« X20 » se dit « x vingt ») : {hard}")


@step
def jamais_rien(win):
    """Vu chez Tof : rien ne se passait, rien dans l'historique. « Mentor » seul puis rien, ou une commande
    incomplète puis rien : l'historique le dit."""
    n = len(app.history)
    app._listener_event("wake", None)
    app._listener_event("sleep", None)
    check(len(app.history) == n + 1 and not app.history[0].ok and app.history[0].heard == "mentor",
          f"« Mentor » seul : noté ({app.history[0].message})")
    if app.listener is not None:
        app.run_command("allume le")
        check(app._prefix is not None and len(app.history) == n + 1, "« allume le » : la suite est attendue")
        app._listener_event("sleep", None)
        check(len(app.history) == n + 2 and app.history[0].heard == "allume le", "commande incomplète : notée")
    yield Wait(0.1)


@step
def ecoute_redemarree(win):
    """Moteur redémarré deux fois de suite, micro choisi après une panne, pactl arrêté avec le serveur de son."""
    import threading
    if REAL:
        app.start_engine()
        app.start_engine()
        yield Wait(20, until=lambda: app.listener is not None and app.listener.ready)
        yield Wait(3)
        n = sum(t.name == "mentor-listener" for t in threading.enumerate())
        check(n == 1, f"moteur redémarré deux fois de suite : un seul écouteur ({n})")
        app._mic_error("débranché")
        check(app.state == "error", "micro en panne")
        app._start_mic()                                # autre micro choisi dans les Préférences
        check(app.state == "listening", "autre micro choisi : l'écoute est annoncée")
    w = app._mute_watch
    from mentor.backend import sysmute
    sysmute.RETRY_S = 1
    w._proc.force_exit()
    yield Wait(2.5)
    system_mute(True)
    yield Wait(3, until=lambda: app.system_muted)
    check(app.system_muted, "serveur de son relancé : micro coupé dans le système toujours suivi")
    system_mute(False)
    yield Wait(3, until=lambda: not app.system_muted)


@step
def micro_coupe(win):
    win.mute_button.set_active(True)
    yield Wait(0.2)
    check(settings["muted"] and (app.listener is None or app.listener.muted), "micro coupé (bouton)")
    items = dict(app.tray_items())
    check(items[app.TRAY_MUTE]["label"].unpack() == uiw.tr("Rouvrir le micro")
          and app.tray_icon() == "microphone-disabled-symbolic", "icône de la barre : micro barré, « Rouvrir »")
    app.tray_activate(app.TRAY_MUTE)
    yield Wait(0.2)
    check(not settings["muted"] and not win.mute_button.get_active(), "« Rouvrir le micro » depuis l'icône")


@step
def arriere_plan(win):
    from mentor import tray
    old = tray.bar_present
    tray.bar_present = lambda: True
    try:
        win.close()
        yield Wait(0.3)
        check(app.window is win and not win.get_visible(), "fermer = cacher, Mentor continue d'écouter")
        app.show_window()
        yield Wait(0.2)
        check(win.get_visible(), "« Afficher Mentor » : la fenêtre revient")
    finally:
        tray.bar_present = old
    features.set_enabled("tray", False)
    yield Wait(0.1)
    check(app.tray is None and not app.window_closing(), "sans icône : fermer = quitter")
    features.set_enabled("tray", True)


@step
def bulle(win):
    """Bulle d'écoute : montrée quand la fenêtre est cachée, suit « Mentor », la commande, le résultat."""
    from mentor import tray
    old = tray.bar_present
    tray.bar_present = lambda: True
    settings["listen_display"] = "bubble"           # l'orbe (par défaut) : étape suivante
    try:
        win.close()
        yield Wait(0.4)
        b = app.bubble
        check(b is not None and b.kind == "bubble" and b.get_visible(), "fenêtre cachée : la bulle apparaît")
        if b is None:
            return
        app._listener_event("mentor", 0.8)
        check(b.status.get_text() == uiw.tr("À l'écoute…"), "« Mentor » entendu : « À l'écoute… »")
        app._listener_event("heard", ("mentor allume le chevet", 0.8))
        check(b.status.get_text() == "« allume le chevet »", "commande reçue sous la ligne")
        app._result("allume le chevet", True, "Chevet allumé")
        check(b.status.get_text() == "✓ Chevet allumé" and b.detail.get_text() == "« allume le chevet »",
              "résultat dans la bulle")
        h = b.get_height()
        yield Wait(0.2)
        check(b.get_height() == h, "hauteur fixe (la bulle reste dans le coin)")
        b._back()
        check(b.status.get_text() in (uiw.tr("Dites « Mentor »…"), uiw.tr("Micro coupé"), app.status_text()),
              f"puis retour au repos ({b.status.get_text()})")
        from mentor.ui import x11
        pos = x11.position(b)
        if pos is not None:
            area = x11.workarea(b)
            check(abs(pos[0] + b.get_width() - (area[0] + area[2] - 18)) <= 2, f"bulle en bas à droite {pos}")
        features.set_enabled("bubble", False)
        yield Wait(0.1)
        check(app.bubble is None, "fonctionnalité coupée : plus de bulle")
        features.set_enabled("bubble", True)
        yield Wait(0.2)
        check(app.bubble is not None, "réactivée : la bulle revient")
        # micro coupé dans le système (demande de Tof) : la bulle disparaît, puis revient
        system_mute(True)
        yield Wait(3, until=lambda: app.system_muted)
        check(app.system_muted and app.bubble is None, "micro coupé dans le système : plus de bulle")
        check(app.status_text() == uiw.tr("Micro coupé dans le système")
              and app.tray_icon() == "microphone-disabled-symbolic", "état et icône de la barre : micro coupé")
        system_mute(False)
        yield Wait(3, until=lambda: not app.system_muted and app.bubble is not None)
        check(not app.system_muted and app.bubble is not None, "micro rouvert : la bulle revient")
        settings["microphone"] = "alsa_input.usb-micro"
        yield Wait(2, until=lambda: "alsa_input.usb-micro" in open(os.path.join(PACTL, "asked")).read())
        check("alsa_input.usb-micro" in open(os.path.join(PACTL, "asked")).read(),
              "micro choisi dans les Préférences : c'est lui qu'on suit")
        settings["microphone"] = ""
        app.show_window()
        yield Wait(0.2)
        check(app.bubble is None and win.get_visible(), "fenêtre affichée : la bulle s'en va")
    finally:
        tray.bar_present = old


@step
def orbe(win):
    """Orbe d'écoute (par défaut, demande de Tof) : permanente micro ouvert, s'anime à « Mentor », VERT si la commande
    est faite, ROUGE sinon, puis couleurs du thème ; disparaît micro coupé ; Orbe ↔ Bulle dans les Préférences."""
    from mentor import tray
    old = tray.bar_present
    tray.bar_present = lambda: True
    settings["listen_display"] = "orb"
    app.stop_engine()                   # plus de vraie écoute : un résultat en retard repeindrait l'orbe
    try:
        win.close()
        yield Wait(0.5)
        o = app.bubble
        check(o is not None and o.kind == "orb" and o.get_visible(), "fenêtre cachée : l'orbe est là, en permanence")
        if o is None or o.kind != "orb":
            return
        check(o.view.target_energy == 0 and o.view.tint is None, "au repos : calme, couleurs du thème")
        app._listener_event("mentor", 0.8)
        yield Wait(0.4)
        check(o.view.target_energy == 1 and o.view.energy > 0.5, "« Mentor » : elle s'anime")
        app._result("allume le chevet", True, "Chevet allumé")
        yield Wait(0.6)
        ok = o.view.colors()[0]
        check(o.view.tint == "ok" and o.view.tint_mix > 0.8 and ok[1] > ok[0],
              f"commande faite : VERT ({tuple(round(x, 2) for x in ok)})")
        check("Chevet allumé" in (o.view.get_tooltip_text() or ""), "au survol : la commande et son résultat")
        app._result("allume le grille-pain", False, "Je n'ai pas compris")
        bad = o.view.colors()[0]            # tout de suite : une vraie commande des étapes d'avant peut arriver
        check(o.view.tint == "fail" and bad[0] > bad[1], f"pas compris : ROUGE ({tuple(round(x, 2) for x in bad)}, tint={o.view.tint}, erreur={uiw_rgb(o._fail)}, ok={uiw_rgb(o._ok)})")
        o._back()
        yield Wait(0.8)
        check(o.view.tint is None and o.view.tint_mix < 0.1, "puis retour aux couleurs du thème")
        from mentor.ui import x11
        pos = x11.position(o)
        if pos is not None:
            area = x11.workarea(o)
            check(abs(pos[0] + o.get_width() - (area[0] + area[2] - 18)) <= 2, f"orbe en bas à droite {pos}")
        app.set_muted(True)
        yield Wait(0.2)
        check(app.bubble is None, "micro coupé dans Mentor : plus d'orbe")
        app.set_muted(False)
        yield Wait(0.3)
        check(app.bubble is not None and app.bubble.kind == "orb", "micro rouvert : l'orbe revient")
        settings["listen_display"] = "bubble"
        yield Wait(0.3)
        check(app.bubble is not None and app.bubble.kind == "bubble", "Préférences → Bulle : la bulle remplace l'orbe")
        settings["listen_display"] = "orb"
        yield Wait(0.3)
        app.show_window()
        yield Wait(0.2)
        check(app.bubble is None, "fenêtre affichée : l'orbe s'en va")
    finally:
        tray.bar_present = old


@step
def voix(win):
    """Réponse à voix haute (demande de Tof, voix « siwis » de Piper) : le résultat est dit, l'écoute coupée pendant
    qu'il parle puis rouverte ; jamais « Mentor » dit ; « seulement quand ça rate » ; Préférences → Voix."""
    from mentor.ui.preferences import PreferencesWindow

    def said():
        try:
            with open(SAID, encoding="utf-8") as f:
                return f.read().splitlines()
        except OSError:
            return []
    if app.listener is None:
        app.start_engine()
        yield Wait(20, until=lambda: app.listener is not None and app.listener.ready)
    features.set_enabled("voice", True)
    settings["voice_mode"] = "always"
    paused = []
    app.ui_listeners.append(lambda k: paused.append(app.listener.paused) if k == "speaking" and app.listener else None)
    app._result("allume le chevet", True, "« Chevet » allumé")
    yield Wait(5, until=lambda: said() == ["Chevet allumé."])
    check(said() == ["Chevet allumé."], f"résultat dit à voix haute ({said()})")
    yield Wait(5, until=lambda: paused[-1:] == [False])
    check(paused[:1] == [True] and paused[-1:] == [False] and not app.listener.paused,
          f"écoute coupée pendant qu'il parle, puis rouverte ({paused})")
    check(app.speaker.engine == "piper", "voix de Piper")
    app._result("mentor", False, "Je n'ai entendu que « Mentor »")
    yield Wait(5, until=lambda: len(said()) == 2)
    check(said()[-1:] == [uiw.tr("Je n'ai pas entendu la commande") + "."] and "mentor" not in " ".join(said()).lower(),
          f"jamais son propre nom ({said()[-1:]})")
    settings["voice_mode"] = "errors"
    app._result("éteins le chevet", True, "« Chevet » éteint")
    app._result("allume le grille-pain", False, "Je n'ai pas compris")
    yield Wait(5, until=lambda: len(said()) == 3)
    yield Wait(0.5)
    check(said()[2:] == ["Je n'ai pas compris."], f"« seulement quand ça rate » ({said()[2:]})")
    p = PreferencesWindow(win)
    p.present()
    yield Wait(0.4)
    check(p.voice_switch.get_active() and p.voice_mode_row.get_selected() == 1 and p.voice_test.get_sensitive()
          and not p.voice_install.get_visible(), "Préférences → Voix : interrupteur, « quand », voix installée")
    p.voice_volume.set_value(45)
    yield Wait(0.1)
    check(settings["voice_volume"] == 45 and app.speaker.volume == 0.45, "volume de la voix")
    p.voice_test.emit("clicked")
    yield Wait(5, until=lambda: len(said()) == 4)
    check(said()[3:] == [uiw.tr("La lampe du salon est allumée") + "."], "« Écouter » : une phrase d'essai")
    p.voice_switch.set_active(False)
    yield Wait(0.1)
    app._result("allume le grille-pain", False, "Je n'ai pas compris")
    yield Wait(1)
    check(len(said()) == 4 and not features.enabled("voice"), "voix coupée : rien n'est dit")
    p.close()
    settings["voice_mode"] = "always"
    settings["voice_volume"] = 80
    yield Wait(0.5, until=lambda: not app.listener.paused)


@step
def preferences(win):
    from mentor.ui.preferences import PreferencesWindow
    p = PreferencesWindow(win)
    p.present()
    yield Wait(0.4)
    p.sensitivity_row.set_selected(0)
    yield Wait(0.1)
    check(settings["sensitivity"] == "strict" and (app.listener is None or app.listener.threshold == 0.55),
          "sensibilité « Strict » appliquée tout de suite")
    # mot d'activation « Athéna » (choix de Tof) : appliqué tout de suite, textes et exemples suivent
    p.wake_row.set_selected(list(__import__("mentor.backend.wakeword", fromlist=["x"]).PROFILES).index("athena"))
    yield Wait(0.5)
    from mentor.backend import commands as cmds_mod
    check(settings["wake_word"] == "athena" and cmds_mod.WAKE == "athéna", "mot d'activation « Athéna » choisi")
    ex = uiw.examples(app.catalog) if app.catalog is not None else []
    check(not ex or all(e.startswith("Athéna,") for e in ex), f"exemples avec « Athéna » ({ex[:1]})")
    # vu chez Tof : « Essayer au clavier » gardait l'ancien mot (« … après « Lola » ») sous « À l'écoute de « Athéna » »
    check("Athéna" in (win.try_group.get_description() or "") and "Athéna" in p.follow_row.get_title()
          and "Athéna" in (p.sensitivity_row.get_subtitle() or ""),
          f"textes de la fenêtre et des Préférences avec « Athéna » ({win.try_group.get_description()})")
    p.wake_row.set_selected(0)
    yield Wait(0.5)
    check(settings["wake_word"] == "mentor" and cmds_mod.WAKE == "mentor", "retour à « Mentor »")
    # écoute améliorée : pas installée dans cette session jetable → Vosk seul, bouton « Installer » ; ses deux
    # interrupteurs (Écoute, Fonctionnalités) restent d'accord
    check(p.sherpa_install.get_visible() and "Vosk" in (p.sherpa_row.get_subtitle() or ""),
          f"écoute améliorée proposée à l'installation ({p.sherpa_row.get_subtitle()})")
    check(app.listener is None or app.listener.engine == "vosk", "sans elle : Vosk seul")
    p.sherpa_switch.set_active(False)
    yield Wait(0.2)
    check(not p.feature_rows["sherpa"].get_active() and not features.enabled("sherpa"),
          "interrupteur coupé : celui des Fonctionnalités suit")
    p.feature_rows["sherpa"].set_active(True)
    yield Wait(0.2)
    check(p.sherpa_switch.get_active() and features.enabled("sherpa"), "et dans l'autre sens")
    p.close()
    app.activate_action("about", None)
    yield Wait(0.4)
    for w in Gtk.Window.list_toplevels():
        if w is not win and w.get_visible():
            w.close()
    yield Wait(0.2)


def run_all(win):
    def driver():
        for fn in steps:
            gen = fn(win)
            if gen is not None and hasattr(gen, "__next__"):
                yield from gen
            yield Wait(0.1)
    it = driver()

    def tick():
        try:
            w = next(it)
        except StopIteration:
            app._quit()
            return False
        except Exception:
            errors.append(traceback.format_exc())
            app._quit()
            return False
        end = time.time() + w.seconds

        def waiting():
            if (w.until is None or not w.until()) and time.time() < end:
                return True
            GLib.idle_add(tick)
            return False
        GLib.timeout_add(20, waiting)
        return False
    GLib.idle_add(tick)
    return False


started = []


def on_window(_a, w):
    if not started and isinstance(w, uiw.MainWindow):
        started.append(w)
        GLib.timeout_add(300, run_all, w)


if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
    print("Lancer sous dbus-run-session (faux Euryclée sur le bus).")
    sys.exit(2)
os.environ["MENTOR_FAKE_CALLS"] = os.path.join(TMP, "calls.txt")
app.connect("window-added", on_window)
app.run([sys.argv[0]])
if app.eole is not None and app.eole.launched_pid:
    try:
        os.kill(app.eole.launched_pid, 15)
    except OSError:
        pass
if app.euryclee is not None and app.euryclee.launched_pid:
    try:
        os.kill(app.euryclee.launched_pid, 15)
    except OSError:
        pass
sys.stderr.flush()
time.sleep(0.2)
shutil.rmtree(TMP, ignore_errors=True)
for line in CRITICALS:
    errors.append("ÉCHEC : avertissement critique de GTK / GLib : " + line)
if not started:
    errors.append("ÉCHEC : la fenêtre ne s'est jamais ouverte")
print("\n".join(errors) if errors else "\nAucune erreur.")
sys.exit(1 if errors else 0)
