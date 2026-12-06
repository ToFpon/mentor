"""« Mentor » dans une transcription LIBRE (sherpa-onnx), sans GTK, testé par `test_wakeword`.

Vu sur les enregistrements de Tof (voix cassée, soufflée, graves) : le modèle Kroko écrit « mentor », mais aussi
« montor », « lentor », « mon torse » ; et il ponctue (« mentor, », « l’entrée »). Règles :
- `words` : minuscules, apostrophe droite, sans ponctuation ;
- forme SÛRE : un mot de `ALIKES` (« mentor », « menteur »…) → réveil, même sans commande derrière (« Mentor… »
  puis la commande) ;
- forme PROCHE : un mot à une lettre de « mentor » (« montor », « lentor », pas « mentir » ni « menton »), un mot de
  `WEAK` (« monteur ») ou deux mots collés (« mon torse », « …ment tort ») → seulement si une commande comprise suit dans la même phrase ;
- précédé d'un déterminant (« un menteur », « le mentor de mon fils ») : un nom, pas un appel.
"""

from __future__ import annotations

import re
from typing import Optional

ALIKES = {"mentor", "mentors", "menteur", "menteurs", "mentore", "m'entends", "m'entend"}
# vrais mots, mais aussi ce que Kroko écrit pour la voix de Tof (« Monteur éteint l'ampoule C ») : réveil seulement
# avec une commande derrière
WEAK = {"mentard", "mentons", "monteur", "monteurs", "montor", "lentor", "mantor"}
NOT_WAKE = {"mentir", "menton", "mentons", "menthe", "moteur", "monter", "montre", "mentit", "menter"}
DETERMINERS = {"un", "une", "le", "la", "l'", "ce", "cet", "du", "au", "des", "les", "ces", "aux", "quel", "quelle",
               "notre", "votre", "leur", "sale", "vieux", "gros", "petit", "grand", "beau", "vrai"}
TOR_PARTS = {"tort", "torts", "tord", "tor", "thor", "tore", "torse"}
MEN_PARTS = ("mon", "men", "man", "ment", "mant", "sent", "sant")


def words(text: str) -> list[str]:
    t = (text or "").lower().replace("’", "'").replace("`", "'")
    t = re.sub(r"[.,;:!?«»\"()\[\]…]", " ", t)
    return [w for w in re.split(r"[\s\-]+", t) if w]


def _distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def find(ws: list[str]) -> Optional[tuple[int, int, bool]]:
    """Premier « Mentor » de la liste : (début, fin exclue, sûr ?), ou None."""
    for i, w in enumerate(ws):
        if i and ws[i - 1] in DETERMINERS:
            continue
        if w in ALIKES:
            return i, i + 1, True
        if w in NOT_WAKE or len(w) < 5:
            pass
        elif _distance(w, "mentor") <= 1 and w.endswith(("r", "rt", "rd")):
            return i, i + 1, False                       # « montor », « lentor »
        if w in WEAK:
            return i, i + 1, False
        if i + 1 < len(ws) and ws[i + 1] in TOR_PARTS and w.endswith(MEN_PARTS):
            return i, i + 2, False                       # « mon torse », « présent tort »
    return None
