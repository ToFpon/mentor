"""Fonctionnalités facultatives de Mentor, toutes désactivables sans redémarrage (reprises d'Euryclée).

Chaque fonctionnalité se consulte au moment de l'usage (enabled(id)), jamais à l'import."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Optional

from .i18n import tr
from .settings import settings


@dataclass(frozen=True)
class Feature:
    id: str
    title: str
    description: str
    icon: str
    default: bool = True
    available: Optional[Callable[[], bool]] = None
    missing: str = ""


def _sounds_present() -> bool:
    return os.path.isdir("/usr/share/sounds/freedesktop/stereo")


FEATURES = [
    Feature("sounds", tr("Sons"),
            tr("Un son quand Mentor vous entend dire « Mentor », puis quand la commande est faite (ou ratée)"),
            "audio-volume-high-symbolic", available=_sounds_present, missing="sound-theme-freedesktop"),
    Feature("sherpa", tr("Écoute améliorée"),
            tr("sherpa-onnx et le modèle français Kroko repèrent « Mentor » et contrôlent chaque commande : bien "
               "meilleurs avec une voix grave, cassée ou soufflée, et avec la télé (à installer dans Écoute)"),
            "audio-input-microphone-symbolic"),
    Feature("voice", tr("Réponse à voix haute"),
            tr("Mentor dit ce qu'il a fait, ou pourquoi ça n'a pas marché, avec la voix française « siwis » "
               "(Piper, à installer dans Écoute) ; espeak-ng en attendant"),
            "audio-speakers-symbolic"),
    Feature("notify", tr("Notifications"),
            tr("Une notification avec ce que Mentor a compris et fait"),
            "preferences-system-notifications-symbolic"),
    Feature("bubble", tr("Orbe ou bulle d'écoute"),
            tr("En bas à droite de l'écran quand Mentor est en arrière-plan : une orbe lumineuse qui s'anime avec "
               "votre voix et passe au vert ou au rouge selon le résultat, ou une bulle avec la commande reçue "
               "(choix dans Écoute)"),
            "audio-input-microphone-symbolic"),
    Feature("tray", tr("Icône dans la barre du haut"),
            tr("Couper ou rouvrir le micro, afficher Mentor, quitter ; fermer la fenêtre la cache seulement : "
               "Mentor continue d'écouter"),
            "audio-input-microphone-symbolic"),
]

BY_ID = {f.id: f for f in FEATURES}


def enabled(fid: str) -> bool:
    f = BY_ID.get(fid)
    if f is None:
        return False
    value = settings["features"].get(fid, f.default)
    return (value if isinstance(value, bool) else f.default) and not blocked(fid)


def blocked(fid: str) -> bool:
    f = BY_ID.get(fid)
    return f is not None and f.available is not None and not f.available()


def set_enabled(fid: str, value: bool):
    feats = dict(settings["features"])
    feats[fid] = bool(value)
    settings["features"] = feats
