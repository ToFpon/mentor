"""Fenêtre de Mentor : état de l'écoute, niveau du micro, dernières commandes, exemples tirés de vos appareils,
noms que le modèle ne peut pas entendre, essai au clavier ; page d'installation du moteur (Vosk)."""

from __future__ import annotations

import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from .. import APP_ID, APP_NAME  # noqa: E402
from ..backend import commands, vosk, wakeword  # noqa: E402
from ..i18n import ntr, tr  # noqa: E402
from ..settings import settings  # noqa: E402
from .common import clear_box, shown  # noqa: E402


def examples(cat: commands.Catalog) -> list[str]:
    """Quelques phrases à dire, faites avec VOS appareils."""
    out = []
    lights = [t for t in cat.devices if t.kind == "device" and t.tab == "lights"]
    dimmable = [t for t in lights if t.dimmable]
    if lights:
        out.append(tr("Mentor, allume « {0} »").format(lights[0].name))
    if dimmable:
        out.append(tr("Mentor, mets « {0} » à cinquante pour cent").format(dimmable[-1].name))
    if lights:
        out.append(tr("Mentor, éteins toutes les lumières"))
    plugs = [t for t in cat.devices if t.kind == "device" and t.tab == "plugs"]
    if plugs:
        out.append(tr("Mentor, éteins « {0} »").format(plugs[0].name))
    if cat.rooms:
        out.append(tr("Mentor, aspirateur dans « {0} »").format(cat.rooms[0].name))
        out.append(tr("Mentor, aspirateur, rentre à la base"))
    if cat.scenes:
        out.append(tr("Mentor, scène « {0} »").format(cat.scenes[0].name))
    if cat.climates:
        out.append(tr("Mentor, quelle température dans « {0} » ?").format(cat.climates[0].name))
    if cat.contacts:
        out.append(tr("Mentor, est-ce que « {0} » est fermée ?").format(cat.contacts[0].name))
    if lights:
        out.append(tr("Mentor, quelles lumières sont allumées ?"))
    return [wakeword.named(x) for x in out]                  # « Athéna, allume… » si c'est le mot choisi


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=APP_NAME)
        self.app = app
        self.set_default_size(settings["window_width"], settings["window_height"])
        if settings["window_maximized"]:
            self.maximize()
        self.set_size_request(360, 480)

        view = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.mute_button = Gtk.ToggleButton(valign=Gtk.Align.CENTER)
        self.mute_button.connect("toggled", lambda b: None if self._quiet else app.set_muted(b.get_active()))
        header.pack_start(self.mute_button)
        menu = Gio.Menu()
        menu.append(tr("Préférences"), "app.preferences")
        menu.append(tr("À propos de Mentor"), "app.about")
        section = Gio.Menu()
        section.append(tr("Quitter"), "app.quit")
        menu.append_section(None, section)
        header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, primary=True,
                                       tooltip_text=tr("Menu principal")))
        view.add_top_bar(header)
        self.banner = Adw.Banner(button_label=tr("Lancer Euryclée"))
        self.banner.connect("button-clicked", lambda *_: self._launch_euryclee())
        view.add_top_bar(self.banner)

        self.toast_overlay = Adw.ToastOverlay()
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self._install_page(), "install")
        self.stack.add_named(self._main_page(), "main")
        self.toast_overlay.set_child(self.stack)
        view.set_content(self.toast_overlay)
        self.set_content(view)

        self._quiet = False
        self.connect("close-request", self._closing)
        app.ui_listeners.append(self._event)
        self._level_id = GLib.timeout_add(100, self._tick_level)
        self.sync()
        self.fill_catalog()
        self.fill_history()

    # ------------------------------------------------ pages
    def _install_page(self) -> Gtk.Widget:
        page = Adw.StatusPage(icon_name="audio-input-microphone-symbolic", title=tr("Installer la reconnaissance vocale"),
                              description=tr("Mentor comprend votre voix sur cet ordinateur, sans Internet, avec "
                                             "Vosk et son petit modèle français ({mb} Mo à télécharger une fois). "
                                             "Fichiers officiels, empreinte vérifiée.").format(
                                  mb=vosk.MODELS["fr"][2] + 7))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, halign=Gtk.Align.CENTER)
        self.install_button = Gtk.Button(label=tr("Télécharger et installer"), css_classes=["pill", "suggested-action"],
                                         halign=Gtk.Align.CENTER)
        self.install_button.connect("clicked", lambda *_: self.install())
        box.append(self.install_button)
        self.install_bar = Gtk.ProgressBar(visible=False, width_request=320)
        box.append(self.install_bar)
        self.install_log = Gtk.Label(xalign=0, wrap=True, selectable=True, visible=False, max_width_chars=60,
                                     css_classes=["monospace", "dim-label", "caption"])
        box.append(self.install_log)
        if not vosk.supported():
            self.install_button.set_sensitive(False)
            self.install_log.set_label(tr("Processeur non pris en charge par Vosk : {0}").format(vosk.arch()))
            self.install_log.set_visible(True)
        page.set_child(box)
        return page

    def _main_page(self) -> Gtk.Widget:
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24, margin_top=24, margin_bottom=24,
                       margin_start=12, margin_end=12)
        scroll.set_child(Adw.Clamp(maximum_size=600, child=body))

        head = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, halign=Gtk.Align.CENTER)
        self.big_icon = Gtk.Image(pixel_size=96, css_classes=["mentor-mic"])
        head.append(self.big_icon)
        self.state_label = Gtk.Label(css_classes=["title-2"], wrap=True, justify=Gtk.Justification.CENTER)
        head.append(self.state_label)
        self.hint_label = Gtk.Label(css_classes=["dim-label"], wrap=True, justify=Gtk.Justification.CENTER)
        head.append(self.hint_label)
        self.level_bar = Gtk.LevelBar(min_value=0, max_value=1, width_request=240, halign=Gtk.Align.CENTER,
                                      margin_top=6)
        self.level_bar.remove_offset_value(Gtk.LEVEL_BAR_OFFSET_LOW)
        self.level_bar.remove_offset_value(Gtk.LEVEL_BAR_OFFSET_HIGH)
        self.level_bar.remove_offset_value(Gtk.LEVEL_BAR_OFFSET_FULL)
        head.append(self.level_bar)
        # ce que Vosk a entendu, même quand rien ne se passe (vu chez Tof : « rien ne se passe », impossible de savoir
        # pourquoi) : la phrase, et la confiance de « mentor » quand elle était trop basse
        self.heard_label = Gtk.Label(css_classes=["dim-label", "caption"], wrap=True, justify=Gtk.Justification.CENTER,
                                     selectable=True, visible=False, max_width_chars=60)
        head.append(self.heard_label)
        body.append(head)

        try_group = Adw.PreferencesGroup(title=tr("Essayer au clavier"))
        self.try_group = try_group                       # texte avec le mot d'activation : refait par `sync`
        self.try_row = Adw.EntryRow(title=tr("Commande"), show_apply_button=True)
        self.try_row.connect("apply", lambda r: self._typed())
        self.try_row.connect("entry-activated", lambda r: self._typed())
        try_group.add(self.try_row)
        body.append(try_group)

        self.history_group = Adw.PreferencesGroup(title=tr("Dernières commandes"))
        self.history_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        self.history_group.add(self.history_box)
        body.append(self.history_group)

        self.examples_group = Adw.PreferencesGroup(title=tr("À dire"),
                                                   description=tr("Avec vos appareils (ceux d'Euryclée)"))
        self.examples_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        self.examples_group.add(self.examples_box)
        body.append(self.examples_group)

        self.hard_group = Adw.PreferencesGroup(
            title=tr("Noms que Mentor ne peut pas entendre"),
            description=tr("Ces mots manquent au modèle français : renommez ces appareils dans Euryclée "
                           "(un nom simple, en français) pour pouvoir les commander à la voix"))
        self.hard_box = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        self.hard_group.add(self.hard_box)
        body.append(self.hard_group)
        return scroll

    # ------------------------------------------------ état
    def _event(self, kind: str):
        if kind in ("state", "wake", "euryclee"):
            self.sync()
        if kind == "heard":
            self.sync_heard()
        if kind == "catalog":
            self.fill_catalog()
        if kind == "history":
            self.fill_history()

    def sync(self):
        app = self.app
        # textes qui citent le mot d'activation : il peut changer pendant que la fenêtre est ouverte (vu chez Tof :
        # « À l'écoute de « Athéna » » au-dessus de « tapez ce que vous diriez après « Lola » »)
        self.try_group.set_description(wakeword.named(tr("Sans micro : tapez ce que vous diriez après « Mentor »")))
        self.stack.set_visible_child_name("install" if app.state == "install" else "main")
        muted = settings["muted"]
        self._quiet = True
        self.mute_button.set_active(muted)
        self._quiet = False
        self.mute_button.set_icon_name("microphone-disabled-symbolic" if muted else "audio-input-microphone-symbolic")
        self.mute_button.set_tooltip_text(tr("Rouvrir le micro (Ctrl+M)") if muted else tr("Couper le micro (Ctrl+M)"))
        self.mute_button.set_sensitive(app.state == "listening" or muted)
        self.state_label.set_label(app.status_text())
        if app.state == "error":
            hint = shown(app.error)
        elif muted:
            hint = tr("Mentor n'écoute plus rien jusqu'à ce que vous rouvriez le micro")
        elif app.system_muted:
            hint = tr("Le micro est coupé dans les réglages du son : Mentor n'entend rien tant qu'il l'est")
        elif app.awake:
            hint = tr("Dites par exemple « allume le chevet »")
        elif app.state == "listening":
            hint = wakeword.named(tr("Dites « Mentor », puis votre commande"))
        else:
            hint = ""
        self.hint_label.set_label(hint)
        self.hint_label.set_visible(bool(hint))
        off = muted or app.system_muted
        icon = "microphone-disabled-symbolic" if off or app.state == "error" else "audio-input-microphone-symbolic"
        self.big_icon.set_from_icon_name(icon)
        for c in ("awake", "muted"):
            self.big_icon.remove_css_class(c)
        if app.awake:
            self.big_icon.add_css_class("awake")
        elif off:
            self.big_icon.add_css_class("muted")
        self.level_bar.set_visible(app.state == "listening" and not off)
        present = app.euryclee is not None and app.euryclee.present
        self.banner.set_title(tr("Euryclée n'est pas lancée : Mentor ne peut rien commander"))
        self.banner.set_revealed(not present and app.state != "install")

    def sync_heard(self):
        h = self.app.heard
        if not h:
            self.heard_label.set_visible(False)
            return
        text, conf = h
        line = tr("Entendu : « {0} »").format(text)
        threshold = self.app.listener.threshold if self.app.listener is not None else 0
        if conf is None:
            line += " — " + wakeword.named(tr("pas de « Mentor »"))
        elif conf < threshold:
            line += " — " + wakeword.named(tr("« Mentor » pas assez sûr ({0} %)")).format(round(conf * 100))
        self.heard_label.set_label(line)
        self.heard_label.set_visible(True)

    def _tick_level(self):
        if self.get_visible():
            self.level_bar.set_value(0 if settings["muted"] else min(1.0, self.app.level * 3))
        return True

    def fill_catalog(self):
        clear_box(self.examples_box)
        ex = examples(self.app.catalog)
        for text in ex:
            row = Adw.ActionRow(title=text)
            row.set_use_markup(False)
            row.set_title(text)
            row.add_prefix(Gtk.Image(icon_name="user-available-symbolic"))
            self.examples_box.append(row)
        self.examples_group.set_visible(bool(ex))
        clear_box(self.hard_box)
        hard = commands.unhearable(self.app.catalog, self.app.lexicon)
        for name, missing in hard:
            row = Adw.ActionRow()
            row.set_use_markup(False)
            row.set_title(name)
            row.set_subtitle(ntr("Mot inconnu : {0}", "Mots inconnus : {0}", len(missing)).format(", ".join(missing)))
            row.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic"))
            self.hard_box.append(row)
        self.hard_group.set_visible(bool(hard))

    def fill_history(self):
        clear_box(self.history_box)
        for e in self.app.history[:12]:
            row = Adw.ActionRow()
            row.set_use_markup(False)
            row.set_title(f"« {e.heard} »")
            row.set_subtitle(e.message)
            row.add_prefix(Gtk.Image(icon_name="emblem-ok-symbolic" if e.ok else "dialog-error-symbolic",
                                     css_classes=["success" if e.ok else "error"]))
            row.add_suffix(Gtk.Label(label=time.strftime("%H:%M", time.localtime(e.when)),
                                     css_classes=["dim-label", "caption", "numeric"]))
            self.history_box.append(row)
        if not self.app.history:                     # toujours visible : vu chez Tof, cachée tant qu'elle était vide,
            row = Adw.ActionRow()                    # personne ne savait où la chercher
            row.set_use_markup(False)
            row.set_title(tr("Aucune commande pour l'instant"))
            row.set_subtitle(wakeword.named(tr("Ce que vous dites après « Mentor » s'affichera ici, réussi ou non")))
            row.add_css_class("dim-label")
            self.history_box.append(row)

    # ------------------------------------------------ actions
    def _typed(self):
        text = self.try_row.get_text().strip()
        if not text:
            return
        self.try_row.set_text("")
        self.app.run_command(" ".join(text.lower().replace(",", " ").split()))

    def _launch_euryclee(self):
        if not self.app.launch_euryclee():
            from .common import toast
            toast(self, tr("Euryclée n'est pas installée"))

    def install(self):
        self.install_button.set_sensitive(False)
        self.install_bar.set_visible(True)
        self.install_log.set_visible(True)
        self.install_log.set_label("")
        lines = []

        def log(s):
            lines.append(s)
            self.install_log.set_label("\n".join(lines[-8:]))

        def done(err):
            self.install_button.set_sensitive(True)
            if err:
                log(tr("Échec : {0}").format(err))
                self.install_bar.set_visible(False)
        self.app.install(log, self.install_bar.set_fraction, done)

    def _closing(self, *_):
        w, h = self.get_default_size()
        maximized = self.is_maximized()
        if not maximized:
            settings["window_width"], settings["window_height"] = w, h
        settings["window_maximized"] = maximized
        if self.app.window_closing():
            return True
        if self._listener_registered():
            self.app.ui_listeners.remove(self._event)
        GLib.source_remove(self._level_id)
        return False

    def _listener_registered(self) -> bool:
        return self._event in self.app.ui_listeners


__all__ = ["MainWindow", "examples", "APP_ID"]
