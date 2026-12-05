"""Réponses aux questions (demande de Tof) : texte dit par la voix et montré dans l'historique, d'après un Describe
d'Euryclée relu AU MOMENT de la question (valeurs fraîches). Sans GTK ; `answer(cmd, describe) → (ok, texte)`.

Phrases neutres (« c'est ouvert », « Salle de bain : 21,4 degrés ») : le genre des noms choisis par l'utilisateur
n'est pas connu (« la porte » / « le cellier »)."""

from __future__ import annotations

from .backend.commands import Command
from .i18n import tr


def number(v, digits: int = 1) -> str:
    """21.4 → « 21,4 », 19.0 → « 19 » (à la française, comme les tuiles d'Euryclée)."""
    if v is None:
        return ""
    v = round(float(v), digits)
    text = f"{v:.{digits}f}".rstrip("0").rstrip(".") if digits else str(int(round(v)))
    return text.replace(".", ",")


def _join(items: list[str]) -> str:
    return ", ".join(items)


def answer(cmd: Command, describe: dict) -> tuple[bool, str]:
    devices = [d for d in (describe or {}).get("devices") or [] if isinstance(d, dict)]
    by_id = {d.get("id"): d for d in devices}
    kind = cmd.target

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
            if d.get("online") is False:
                parts.append(tr("{name} ne répond pas").format(name=name))
            elif value is None:
                parts.append(tr("{name} : pas encore de mesure").format(name=name))
            elif kind == "temperature":
                parts.append(tr("{name} : {t} degrés").format(name=name, t=number(value)))
            else:
                parts.append(tr("{name} : {h} % d'humidité").format(name=name, h=number(value, 0)))
        return True, _join(parts)

    if kind == "contact":
        sensors = wanted("contact")
        if not sensors:
            return False, tr("Aucune porte ni fenêtre")
        if cmd.names and len(sensors) == 1:
            d = sensors[0]
            name = d.get("name") or ""
            if d.get("open") is None:
                return True, tr("{name} : je ne sais pas encore").format(name=name)
            return True, (tr("{name} : c'est ouvert") if d["open"] else tr("{name} : c'est fermé")).format(name=name)
        opened = [d.get("name") or "" for d in sensors if d.get("open") is True]
        if not opened:
            return True, tr("Tout est fermé")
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
        return True, (tr("{name} : c'est allumé") if d["on"] else tr("{name} : c'est éteint")).format(name=name)

    if kind == "lights":
        lit = [d.get("name") or "" for d in devices
               if d.get("tab") == "lights" and d.get("kind") != "group" and d.get("on") is True]
        if not lit:
            return True, tr("Aucune lumière allumée")
        return True, tr("Allumé : {names}").format(names=_join(lit))

    return False, tr("Je n'ai pas compris")
