"""Préférences (Adw.PreferencesWindow : vraie fenêtre, le thème du système s'y applique). Reprises d'Euryclée."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from .. import autostart, features  # noqa: E402
from ..backend import vosk, wakeword  # noqa: E402
from ..i18n import LANGUAGE_NAMES, tr  # noqa: E402
from ..settings import settings  # noqa: E402
from .common import combo_row, shown  # noqa: E402


def apply_theme():
    Adw.StyleManager.get_default().set_color_scheme({
        "light": Adw.ColorScheme.FORCE_LIGHT,
        "dark": Adw.ColorScheme.FORCE_DARK,
    }.get(settings["theme"], Adw.ColorScheme.DEFAULT))


def _choice(title: str, key: str, labels: list[str], values: list, subtitle: str = "") -> Adw.ComboRow:
    cur = settings[key]
    row = combo_row(title, labels, values.index(cur) if cur in values else 0, subtitle)
    row.connect("notify::selected", lambda r, *_: settings.__setitem__(key, values[r.get_selected()]))
    return row


class PreferencesWindow(Adw.PreferencesWindow):
    def __init__(self, parent=None):
        super().__init__(title=tr("Préférences"), search_enabled=False, default_width=620, default_height=620,
                         transient_for=parent)
        self.add(self._general())
        self.add(self._listening())
        self.add(self._features())

    def _general(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=tr("Général"), icon_name="preferences-system-symbolic", name="general")
        look = Adw.PreferencesGroup(title=tr("Apparence"))
        theme = _choice(tr("Style"), "theme", [tr("Comme le système"), tr("Clair"), tr("Sombre")],
                        ["system", "light", "dark"])
        theme.connect("notify::selected", lambda *_: apply_theme())
        look.add(theme)
        codes = list(LANGUAGE_NAMES)
        look.add(_choice(tr("Langue"), "language", [tr("Comme le système")] + [LANGUAGE_NAMES[c] for c in codes[1:]],
                         codes, tr("De la fenêtre ; les commandes se disent en français pour l'instant")))
        page.add(look)
        start = Adw.PreferencesGroup(title=tr("Démarrage"))
        auto = Adw.SwitchRow(title=tr("Lancer à l'ouverture de session"), active=autostart.enabled(),
                             subtitle=tr("Sans fenêtre, avec son icône dans la barre du haut"))
        auto.connect("notify::active", lambda r, *_: autostart.set_enabled(r.get_active()))
        start.add(auto)
        page.add(start)
        return page

    def _listening(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=tr("Écoute"), icon_name="audio-input-microphone-symbolic", name="listening")
        g = Adw.PreferencesGroup(title=tr("Micro"))
        try:
            from ..backend import audio
            mics = audio.sources()
        except (ValueError, ImportError):
            mics = []
        values = [""] + [m[0] for m in mics]
        labels = [tr("Celui du système")] + [shown(m[1]) for m in mics]
        if settings["microphone"] and settings["microphone"] not in values:
            values.append(settings["microphone"])
            labels.append(shown(settings["microphone"]))
        self.mic_row = _choice(tr("Micro"), "microphone", labels, values)
        g.add(self.mic_row)
        ids = list(wakeword.PROFILES)
        self.wake_row = _choice(
            tr("Mot d'activation"), "wake_word", [wakeword.PROFILES[i].name for i in ids], ids,
            tr("Le mot à dire avant chaque commande. « Athéna » et « Lola » ont moins de voisins en français que "
               "« Mentor » (« maintenant », « menteur »…) ; « Lola » est aussi un prénom"))
        g.add(self.wake_row)
        self.wake_row.connect("notify::selected", lambda *_: GLib.idle_add(self._sync_wake_texts))
        self.sensitivity_row = _choice(
            tr("Exigence"), "sensitivity", [tr("Strict"), tr("Normal"), tr("Souple")],
            ["strict", "normal", "loose"],
            wakeword.named(tr("Strict : « Mentor » seulement en début de phrase, après un silence ; souple : « Mentor » "
                              "entendu même de loin. La ligne « Entendu » de la fenêtre aide à choisir")))
        g.add(self.sensitivity_row)
        follow = Adw.SpinRow.new_with_range(3, 15, 1)
        self.follow_row = follow
        follow.set_title(wakeword.named(tr("Attente après « Mentor » seul")))
        follow.set_subtitle(tr("En secondes : le temps de dire la commande"))
        follow.set_value(settings["follow_s"])
        follow.connect("notify::value", lambda r, *_: settings.__setitem__("follow_s", int(r.get_value())))
        g.add(follow)
        self.display_row = _choice(
            tr("En arrière-plan"), "listen_display", [tr("Orbe"), tr("Bulle")], ["orb", "bubble"],
            tr("Orbe : s'anime avec votre voix, vert si c'est fait, rouge sinon ; bulle : la commande reçue en toutes "
               "lettres (fonctionnalité « Orbe ou bulle d'écoute »)"))
        g.add(self.display_row)
        page.add(g)
        page.add(self._sherpa())
        page.add(self._voice())
        eng = Adw.PreferencesGroup(title=tr("Moteur de reconnaissance"),
                                   description=tr("Vosk {v} et le petit modèle français : tout se passe sur cet "
                                                  "ordinateur, rien ne part sur Internet").format(v=vosk.VOSK_VERSION))
        row = Adw.ActionRow(title=tr("Dossier"), subtitle=shown(vosk.data_dir()), subtitle_selectable=True)
        row.set_use_markup(False)
        eng.add(row)
        page.add(eng)
        return page

    def _sherpa(self) -> Adw.PreferencesGroup:
        """Écoute améliorée (Tof, décembre 2026) : sherpa-onnx + Kroko, installés ici à la demande."""
        from ..backend import sherpa
        g = self.sherpa_group = Adw.PreferencesGroup(title=tr("Écoute améliorée"),
                                 description=wakeword.named(tr("Mesuré sur une vraie voix et avec une télé : « Mentor » et "
                                                               "vos commandes bien mieux compris, jamais une autre action")))
        self.sherpa_switch = Adw.SwitchRow(title=tr("Utiliser l'écoute améliorée"), active=features.enabled("sherpa"))
        self.sherpa_switch.connect("notify::active", lambda r, *_: self._feature("sherpa", r.get_active()))
        g.add(self.sherpa_switch)
        self.sherpa_row = Adw.ActionRow(title=tr("sherpa-onnx et le modèle français Kroko"))
        self.sherpa_row.set_use_markup(False)
        self.sherpa_install = Gtk.Button(label=tr("Installer"), valign=Gtk.Align.CENTER,
                                         css_classes=["suggested-action"])
        self.sherpa_install.connect("clicked", self._install_sherpa)
        self.sherpa_row.add_suffix(self.sherpa_install)
        g.add(self.sherpa_row)
        self._sync_sherpa()
        if not sherpa.supported():
            self.sherpa_install.set_sensitive(False)
        return g

    def _sync_sherpa(self, status: str = ""):
        from ..backend import sherpa
        done = sherpa.installed()
        if status:
            sub = status
        elif done:
            sub = tr("Installée (sherpa-onnx {v}) : tout se passe sur cet ordinateur").format(v=sherpa.VERSION)
        else:
            sub = tr("Pas installée ({mb} Mo) : Mentor écoute avec Vosk seul").format(mb=sherpa.SIZE_MB)
        self.sherpa_row.set_subtitle(sub)
        self.sherpa_install.set_visible(not done)

    def _install_sherpa(self, _b):
        self.sherpa_install.set_sensitive(False)

        def progress(f):
            self._sync_sherpa(tr("Téléchargement… {pct} %").format(pct=int(f * 100)))

        def done(err):
            self.sherpa_install.set_sensitive(True)
            self._sync_sherpa(tr("Échec : {0}").format(err) if err else "")
        self._app().install_sherpa(lambda s: None, progress, done)

    def _voice(self) -> Adw.PreferencesGroup:
        """Réponse à voix haute (demande de Tof) : Piper + la voix « siwis », installés ici à la demande."""
        from ..backend import voice
        g = Adw.PreferencesGroup(title=tr("Voix"))
        self.voice_switch = Adw.SwitchRow(title=tr("Répondre à voix haute"), active=features.enabled("voice"))
        self.voice_switch.connect("notify::active", lambda r, *_: self._feature("voice", r.get_active()))
        g.add(self.voice_switch)
        self.voice_mode_row = _choice(tr("Quand"), "voice_mode", [tr("Toujours"), tr("Seulement quand ça rate")],
                                      ["always", "errors"])
        g.add(self.voice_mode_row)
        vol = Adw.ActionRow(title=tr("Volume de la voix"))
        self.voice_volume = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 10, 100, 5)
        self.voice_volume.set_value(settings["voice_volume"])
        self.voice_volume.set_size_request(180, -1)
        self.voice_volume.set_valign(Gtk.Align.CENTER)
        self.voice_volume.connect("value-changed",
                                  lambda s: settings.__setitem__("voice_volume", int(round(s.get_value()))))
        vol.add_suffix(self.voice_volume)
        g.add(vol)
        self.voice_row = Adw.ActionRow(title=tr("Voix française « siwis »"))
        self.voice_row.set_use_markup(False)
        self.voice_install = Gtk.Button(label=tr("Installer"), valign=Gtk.Align.CENTER,
                                        css_classes=["suggested-action"])
        self.voice_install.connect("clicked", self._install_voice)
        self.voice_row.add_suffix(self.voice_install)
        self.voice_test = Gtk.Button(icon_name="media-playback-start-symbolic", valign=Gtk.Align.CENTER,
                                     tooltip_text=tr("Écouter"), css_classes=["flat"])
        self.voice_test.connect("clicked", lambda _b: self._app().say(tr("La lampe du salon est allumée"),
                                                                       force=True))
        self.voice_row.add_suffix(self.voice_test)
        g.add(self.voice_row)
        self._sync_voice()
        if not voice.supported():
            self.voice_install.set_sensitive(False)
        return g

    def _sync_wake_texts(self):
        """Mot d'activation changé (réglage appliqué avant cet appel) : les textes qui le citent suivent."""
        self.sensitivity_row.set_subtitle(wakeword.named(tr(
            "Strict : « Mentor » seulement en début de phrase, après un silence ; souple : « Mentor » "
            "entendu même de loin. La ligne « Entendu » de la fenêtre aide à choisir")))
        self.follow_row.set_title(wakeword.named(tr("Attente après « Mentor » seul")))
        self.sherpa_group.set_description(wakeword.named(tr(
            "Mesuré sur une vraie voix et avec une télé : « Mentor » et vos commandes bien mieux compris, jamais une "
            "autre action")))
        for fid, row in getattr(self, "feature_rows", {}).items():
            f = features.BY_ID[fid]
            if not features.blocked(fid):
                row.set_subtitle(wakeword.named(f.description))
        return False

    def _feature(self, fid: str, on: bool):
        """Une fonctionnalité qui a deux interrupteurs (Écoute et Fonctionnalités) : les deux restent d'accord."""
        if features.enabled(fid) != on:
            features.set_enabled(fid, on)
        for row in (getattr(self, f"{fid}_switch", None), getattr(self, "feature_rows", {}).get(fid)):
            if row is not None and row.get_active() != on:
                row.set_active(on)

    @staticmethod
    def _app():
        from gi.repository import Gio
        return Gio.Application.get_default()

    def _sync_voice(self, status: str = ""):
        from ..backend import voice
        done = voice.installed()
        if status:
            sub = status
        elif done:
            sub = tr("Installée (Piper {v}) : tout se passe sur cet ordinateur").format(v=voice.PIPER_VERSION)
        elif voice.espeak():
            sub = tr("Pas installée ({mb} Mo) : la voix robotique d'espeak-ng en attendant").format(mb=voice.VOICE_MB)
        else:
            sub = tr("Pas installée ({mb} Mo)").format(mb=voice.VOICE_MB)
        self.voice_row.set_subtitle(sub)
        self.voice_install.set_visible(not done)
        self.voice_test.set_sensitive(voice.available())

    def _install_voice(self, _b):
        self.voice_install.set_sensitive(False)

        def progress(f):
            self._sync_voice(tr("Téléchargement… {pct} %").format(pct=int(f * 100)))

        def done(err):
            self.voice_install.set_sensitive(True)
            self._sync_voice(tr("Échec : {0}").format(err) if err else "")
        self._app().install_voice(lambda s: None, progress, done)

    def _features(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=tr("Fonctionnalités"), icon_name="application-x-addon-symbolic",
                                   name="features")
        group = Adw.PreferencesGroup(description=tr("Chaque fonctionnalité s'active ou se coupe tout de "
                                                    "suite, sans redémarrer Mentor"))
        self.feature_rows = {}
        for f in features.FEATURES:
            row = Adw.SwitchRow(title=f.title, subtitle=wakeword.named(f.description), active=features.enabled(f.id))
            row.add_prefix(Gtk.Image(icon_name=f.icon))
            if features.blocked(f.id):
                row.set_active(False)
                row.set_subtitle(f.description + "\n⚠ " + f.missing)
                row.set_sensitive(False)
            row.connect("notify::active", lambda r, *_, fid=f.id: self._feature(fid, r.get_active()))
            self.feature_rows[f.id] = row
            group.add(row)
        page.add(group)
        return page
