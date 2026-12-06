"""Phrases dites et écrites par Mentor : réponses aux questions (d'après un Describe d'Euryclée relu AU MOMENT de la
question) et compte rendu des commandes. Sans GTK.

En français (interface en français), phrases ACCORDÉES grâce au genre des noms (`backend/french.py`, idée de Tof :
« Cuisine allumé », c'est moche) : « La cuisine est allumée », « Il fait 21,4 degrés dans la salle de bain ». Nom
inconnu du dictionnaire : tournure neutre (« Inter E/C : c'est allumé »). Dans les autres langues : les phrases
neutres traduites d'avant (`tr`)."""

from __future__ import annotations

import random

from . import i18n
from .backend import french
from .backend.commands import Command
from .i18n import tr
from typing import Optional


def french_ui() -> bool:
    return i18n.LANGUAGE == "fr"


def number(v, digits: int = 1) -> str:
    """21.4 → « 21,4 », 19.0 → « 19 » (à la française, comme les tuiles d'Euryclée)."""
    if v is None:
        return ""
    v = round(float(v), digits)
    text = f"{v:.{digits}f}".rstrip("0").rstrip(".") if digits else str(int(round(v)))
    return text.replace(".", ",")


def _join(items: list[str]) -> str:
    return ", ".join(items)


def _and(items: list[str]) -> str:
    """« la cuisine », « la cuisine et le séjour », « la cuisine, le séjour et la chambre »."""
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " et " + items[-1]


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


# ------------------------------------------------------------------ questions

def answer(cmd: Command, describe: dict) -> tuple[bool, str]:
    devices = [d for d in (describe or {}).get("devices") or [] if isinstance(d, dict)]
    by_id = {d.get("id"): d for d in devices}
    kind = cmd.target
    fr = french_ui()

    def wanted(sensor_kind: str) -> list[dict]:
        if cmd.names:
            return [by_id[i] for i in cmd.names if i in by_id]
        return [d for d in devices if d.get("kind") == sensor_kind]

    if kind in ("temperature", "humidity"):
        sensors = wanted("climate")
        if not sensors:
            return False, tr("Aucun thermomètre")
        parts = []
        for d in sensors:
            name = d.get("name") or ""
            value = d.get("temperature") if kind == "temperature" else d.get("humidity")
            place = french.contracted("dans", name) if fr else None
            if d.get("online") is False:
                parts.append(tr("{name} ne répond pas").format(name=name))
            elif value is None:
                parts.append(tr("{name} : pas encore de mesure").format(name=name))
            elif kind == "temperature":
                parts.append(f"{number(value)} degrés {place}" if place
                             else tr("{name} : {t} degrés").format(name=name, t=number(value)))
            else:
                parts.append(f"{number(value, 0)} % d'humidité {place}" if place
                             else tr("{name} : {h} % d'humidité").format(name=name, h=number(value, 0)))
        text = _join(parts)
        if fr and kind == "temperature" and len(parts) == 1 and "degrés dans" in text:
            text = "Il fait " + text                     # « Il fait 21,4 degrés dans la salle de bain »
        return True, _cap(text)

    if kind == "contact":
        sensors = wanted("contact")
        if not sensors:
            return False, tr("Aucune porte ni fenêtre")
        if cmd.names and len(sensors) == 1:
            d = sensors[0]
            name = d.get("name") or ""
            if d.get("open") is None:
                return True, tr("{name} : je ne sais pas encore").format(name=name)
            if fr:
                return True, french.state(name, "ouvert" if d["open"] else "fermé")
            return True, (tr("{name} : c'est ouvert") if d["open"] else tr("{name} : c'est fermé")).format(name=name)
        opened = [d.get("name") or "" for d in sensors if d.get("open") is True]
        if not opened:
            return True, tr("Tout est fermé")
        if fr and len(opened) == 1:
            return True, french.state(opened[0], "ouvert")
        if fr and all(french.article(n) for n in opened):
            # « La porte d'entrée et la fenêtre chambre sont ouvertes » (demande de Tof : savoir QUELLE porte)
            fem = all(french.gender(n)[0] == "f" for n in opened)
            return True, _cap(_and([french.article(n) for n in opened])) + (" sont ouvertes" if fem else " sont ouverts")
        return True, tr("Ouvert : {names}").format(names=_join(opened))

    if kind == "state":
        d = by_id.get(cmd.names[0]) if cmd.names else None
        if d is None:
            return False, tr("Je ne connais pas cet appareil")
        name = d.get("name") or ""
        if d.get("online") is False:
            return True, tr("{name} ne répond pas").format(name=name)
        if d.get("impulse") or d.get("on") is None:
            return True, tr("{name} : je ne connais pas son état").format(name=name)
        if fr:
            return True, french.state(name, "allumé" if d["on"] else "éteint")
        return True, (tr("{name} : c'est allumé") if d["on"] else tr("{name} : c'est éteint")).format(name=name)

    if kind == "lights":
        lit = [d.get("name") or "" for d in devices
               if d.get("tab") == "lights" and d.get("kind") != "group" and d.get("on") is True]
        if not lit:
            return True, tr("Aucune lumière allumée")
        if fr and len(lit) == 1:
            return True, french.state(lit[0], "allumé")
        return True, tr("Allumé : {names}").format(names=_join(lit))

    return False, tr("Je n'ai pas compris")


# ------------------------------------------------------------------ commandes

def done_text(cmd: Command, message: str) -> str:
    """Compte rendu d'une commande RÉUSSIE. En français : phrase accordée faite par Mentor (avant, celle d'Euryclée
    était répétée : « « Cuisine » allumé ») ; ailleurs, ou action inconnue : le message d'Euryclée."""
    if not french_ui():
        return message
    a, label = cmd.action, cmd.label
    if a in ("power", "outlet"):
        if cmd.impulse:
            place = french.contracted("de", label)
            return f"J'ai actionné le télérupteur {place}" if place else f"{label} : télérupteur actionné"
        return french.state(label, "allumé" if cmd.on else "éteint")
    if a == "brightness":
        subject = french.article(label, capital=True)
        return f"{subject} {french.verb_be(label)} à {cmd.value} %" if subject else f"{label} : {cmd.value} %"
    if a == "scene":
        return f"Scène {label} lancée"
    if a == "rooms":
        rooms = [french.article(r) or r for r in cmd.names]
        return f"L'aspirateur part nettoyer {_and(rooms)}"
    if a == "vacuum":
        return {"start": "L'aspirateur est lancé", "stop": "L'aspirateur est en pause",
                "dock": "L'aspirateur rentre à la base", "locate": "L'aspirateur se signale"}.get(
            cmd.names[0] if cmd.names else "", message)
    return message


# ------------------------------------------------------------------ ce que dit la VOIX (demande de Tof : court)
# L'historique, l'orbe et les notifications gardent la phrase complète (« La cuisine est allumée ») ; la voix, elle,
# répond court, comme un assistant : « OK » / « D'accord » quand c'est fait, « Scène X activée », et quand ça rate
# « Je n'ai pas compris » / « Peux-tu répéter ? » / « Quelle lampe ? ».
DONE = ("OK", "D'accord")
AGAIN = ("Je n'ai pas compris", "Peux-tu répéter ?")


def spoken_done(cmd: Command, message: str) -> str:
    """Commande réussie : OK / D'accord (lumières, interrupteurs, télérupteurs, aspirateur…) ; une scène est nommée."""
    if not french_ui():
        return message
    if cmd.action == "scene":
        return f"Scène {cmd.label} activée"
    return random.choice(DONE)


def which(names: list[str]) -> Optional[str]:
    """« Lampe 1, Lampe 2 » → « Quelle lampe ? » ; « Plafonnier salon, Plafonnier cuisine » → « Quel plafonnier ? »."""
    firsts = {n.split()[0].casefold() for n in names if n.split()}
    if len(firsts) != 1:
        return None
    word = firsts.pop()
    g = french.gender(word)
    if g is None:
        return None
    if g[1]:
        return None
    return ("Quelle " if g[0] == "f" else "Quel ") + word + " ?"


def spoken_failure(code: str, detail: str, message: str) -> str:
    """Pas compris : phrase courte ; « Lequel ? Lampe 1, Lampe 2 » → « Quelle lampe ? » ; autres refus : le message."""
    if not french_ui():
        return message
    if code in ("empty", "unknown", "missing_verb", "unknown_question", "unconfirmed"):
        return random.choice(AGAIN)
    if code == "ambiguous":
        return which([n.strip() for n in detail.split(",") if n.strip()]) or "Lequel ?"
    return message
