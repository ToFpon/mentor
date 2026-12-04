"""Préférences (Adw.PreferencesWindow : vraie fenêtre, le thème du système s'y applique). Reprises d'Euryclée."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk  # noqa: E402

from .. import autostart, features  # noqa: E402
from ..backend import vosk  # noqa: E402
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
        self.sensitivity_row = _choice(
            tr("Mot d'activation"), "sensitivity", [tr("Strict"), tr("Normal"), tr("Souple")],
            ["strict", "normal", "loose"],
            tr("Strict : moins de déclenchements par erreur (télévision) ; souple : « Mentor » entendu même de loin. "
               "La ligne « Entendu » de la fenêtre aide à choisir"))
        g.add(self.sensitivity_row)
        follow = Adw.SpinRow.new_with_range(3, 15, 1)
        follow.set_title(tr("Attente après « Mentor » seul"))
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
        eng = Adw.PreferencesGroup(title=tr("Moteur de reconnaissance"),
                                   description=tr("Vosk {v} et le petit modèle français : tout se passe sur cet "
                                                  "ordinateur, rien ne part sur Internet").format(v=vosk.VOSK_VERSION))
        row = Adw.ActionRow(title=tr("Dossier"), subtitle=shown(vosk.data_dir()), subtitle_selectable=True)
        row.set_use_markup(False)
        eng.add(row)
        page.add(eng)
        return page

    def _features(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title=tr("Fonctionnalités"), icon_name="application-x-addon-symbolic",
                                   name="features")
        group = Adw.PreferencesGroup(description=tr("Chaque fonctionnalité s'active ou se coupe tout de "
                                                    "suite, sans redémarrer Mentor"))
        self.feature_rows = {}
        for f in features.FEATURES:
            row = Adw.SwitchRow(title=f.title, subtitle=f.description, active=features.enabled(f.id))
            row.add_prefix(Gtk.Image(icon_name=f.icon))
            if features.blocked(f.id):
                row.set_active(False)
                row.set_subtitle(f.description + "\n⚠ " + f.missing)
                row.set_sensitive(False)
            row.connect("notify::active", lambda r, *_, fid=f.id: features.set_enabled(fid, r.get_active()))
            self.feature_rows[f.id] = row
            group.add(row)
        page.add(group)
        return page
