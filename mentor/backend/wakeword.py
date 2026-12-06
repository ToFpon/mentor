"""Le mot d'activation (« Mentor », « Athéna » ou « Lola », réglage `wake_word`) dans une transcription LIBRE
(sherpa-onnx), sans GTK, testé par `test_wakeword`.

Choix de Tof (décembre 2026) : « Mentor » a trop de voisins en français (« maintenant », « menteur », « mon tort »,
« monter »…) et il fallait parfois insister. Mesuré avec Kroko : « Athéna » et « Lola » sont transcrits proprement,
même sous la télé, et leurs pièges (« Athènes », « la tienne a », « atteint » ; « allô la », « le lot là », « holà »)
ne donnent jamais le mot. Limite connue de « Lola » : c'est un prénom (« Lola est partie… » réveille).

Règles, par profil (`PROFILES`) :
- `words` : minuscules, apostrophe droite, sans ponctuation (Kroko ponctue : « Mentor, », « l’entrée ») ;
- forme SÛRE (`sure`) → réveil, même sans commande derrière (« Athéna… » puis la commande) ;
- forme PROCHE — à une lettre du mot (`near`), un mot de `weak` (ce que Kroko a écrit pour la voix de Tof :
  « montor », « lentor », « monteur ») ou deux mots collés (`split`, « mon torse ») → seulement si une commande
  suit dans la même phrase ;
- jamais un mot de `never` (« mentir », « menton », « Athènes ») ;
- précédé d'un déterminant (« un menteur », « le mentor de mon fils ») : un nom, pas un appel.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class Profile:
    id: str
    name: str                       # affiché (« Athéna ») et dit dans les exemples
    grammar: str                    # le mot dans la grammaire de Vosk (son vocabulaire le connaît)
    sure: frozenset
    near: str                       # forme de référence pour « à une lettre » (sans accents)
    weak: frozenset = frozenset()
    never: frozenset = frozenset()
    split: tuple = ()               # (fins du 1er mot, 2e mots) : « mon torse », « présent tort »
    vosk_alikes: frozenset = field(default_factory=frozenset)   # écoute Vosk seule : relecture libre


PROFILES = {
    "mentor": Profile(
        "mentor", "Mentor", "mentor",
        sure=frozenset({"mentor", "mentors", "menteur", "menteurs", "mentore", "m'entends", "m'entend"}),
        near="mentor",
        weak=frozenset({"mentard", "mentons", "monteur", "monteurs", "montor", "lentor", "mantor"}),
        never=frozenset({"mentir", "menton", "menthe", "moteur", "monter", "montre", "mentit", "menter"}),
        split=(("mon", "men", "man", "ment", "mant", "sent", "sant"),
               frozenset({"tort", "torts", "tord", "tor", "thor", "tore", "torse"})),
        vosk_alikes=frozenset({"mentor", "mentors", "menteur", "menteurs", "mentore", "m'entends", "m'entend",
                               "mentorat"})),
    "athena": Profile(
        "athena", "Athéna", "athéna",
        sure=frozenset({"athéna", "athena", "athénas", "athénaïs"}),
        near="athena",
        # sous une télé forte, le « A » du début se perd : « … journée Téna, allume le porche » (mesuré)
        weak=frozenset({"atena", "athina", "athéné", "aténa", "athinna", "téna", "tena", "théna", "thena", "tenna"}),
        never=frozenset({"athènes", "athène", "athenes", "athene", "athénien", "athénienne", "antenne", "antennes",
                         "athée"}),
        vosk_alikes=frozenset({"athéna", "athena", "athénaïs"})),
    "lola": Profile(
        "lola", "Lola", "lola",
        sure=frozenset({"lola", "lolas"}),
        near="lola",
        weak=frozenset({"lolla", "lolah", "lolha"}),
        never=frozenset({"lolo", "lolos", "lol", "lolita", "loula", "ola", "holà", "hola", "voilà", "là"}),
        vosk_alikes=frozenset({"lola"})),
}
DETERMINERS = {"un", "une", "le", "la", "l'", "ce", "cet", "du", "au", "des", "les", "ces", "aux", "quel", "quelle",
               "notre", "votre", "leur", "sale", "vieux", "gros", "petit", "grand", "beau", "vrai"}

_current = PROFILES["mentor"]


def set_word(wid: str):
    """Change le mot d'activation (et celui de la grammaire de Vosk, `commands.WAKE`)."""
    global _current
    from . import commands
    _current = PROFILES.get(wid, PROFILES["mentor"])
    commands.WAKE = _current.grammar


def current() -> Profile:
    return _current


def name() -> str:
    return _current.name


def named(text: str) -> str:
    """Un texte de l'interface écrit avec « Mentor » (guillemets français, anglais ou allemands, ou en tête d'un
    exemple « Mentor, allume… ») → avec le mot choisi. Le nom de l'application, sans guillemets, ne change pas."""
    if _current.id == "mentor":
        return text
    n = _current.name
    text = re.sub(r"([«“„\"]\s?)Mentor(\s?[»”“\"])", lambda m: m.group(1) + n + m.group(2), text)
    return re.sub(r"^Mentor,", n + ",", text)


def words(text: str) -> list[str]:
    t = (text or "").lower().replace("’", "'").replace("`", "'")
    t = re.sub(r"[.,;:!?«»\"()\[\]…]", " ", t)
    return [w for w in re.split(r"[\s\-]+", t) if w]


def _fold(w: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", w) if not unicodedata.combining(c))


def _distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def find(ws: list[str], profile: Optional[Profile] = None) -> Optional[tuple[int, int, bool]]:
    """Premier mot d'activation de la liste : (début, fin exclue, sûr ?), ou None."""
    p = profile or _current
    for i, w in enumerate(ws):
        if i and ws[i - 1] in DETERMINERS:
            continue
        if w in p.never:
            continue
        if w in p.sure:
            return i, i + 1, True
        if w in p.weak:
            return i, i + 1, False
        f = _fold(w)
        if len(f) >= len(p.near) - 1 and _distance(f, p.near) <= 1 and (p.id != "mentor" or f.endswith(("r", "rt", "rd"))):
            return i, i + 1, False                       # « montor », « lentor », « atena »
        if p.split and i + 1 < len(ws) and ws[i + 1] in p.split[1] and w.endswith(p.split[0]):
            return i, i + 2, False                       # « mon torse », « présent tort »
    return None
