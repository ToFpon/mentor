"""Le genre des noms de la maison (idée de Tof : « Cuisine allumé », c'est moche). Sans GTK, testé par `test_french`.

Un petit dictionnaire des pièces et des objets avec leur genre ; le genre d'un nom choisi par l'utilisateur est celui
de son PREMIER mot connu, comme à l'oreille : « Lampe salon » → la lampe (féminin), « Plafonnier salon » → le
plafonnier, « Salle de bain » → féminin, « Porte d'entrée » → féminin. Nom inconnu (« Inter E/C », « SM1 ») : None,
l'appelant garde une tournure neutre (« Inter E/C : c'est allumé »).

Sert aux réponses dites et écrites (« La cuisine est allumée », « Il fait 21 degrés dans la salle de bain ») et à la
grammaire de Vosk (le seul bon article quand le genre est connu : moins de choix, moins de confusions).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Optional

# mot → genre (« m » / « f ») ; « mp » / « fp » : toujours au pluriel (« toilettes »)
WORDS = {
    # pièces et lieux
    "cuisine": "f", "salon": "m", "séjour": "m", "chambre": "f", "salle": "f", "entrée": "f", "couloir": "m",
    "bureau": "m", "garage": "m", "cellier": "m", "buanderie": "f", "cave": "f", "grenier": "m", "terrasse": "f",
    "jardin": "m", "véranda": "f", "veranda": "f", "wc": "m", "toilettes": "fp", "toilette": "f", "escalier": "m",
    "escaliers": "mp", "dressing": "m", "mezzanine": "f", "palier": "m", "hall": "m", "atelier": "m", "abri": "m",
    "cabanon": "m", "balcon": "m", "piscine": "f", "pergola": "f", "patio": "m", "cour": "f", "allée": "f",
    "portail": "m", "porche": "m", "salle-de-bain": "f", "sdb": "f", "maison": "f", "étage": "m", "rez-de-chaussée": "m",
    "sous-sol": "m", "combles": "mp", "bibliothèque": "f", "lingerie": "f", "chaufferie": "f", "débarras": "m",
    "placard": "m", "nurserie": "f", "studio": "m", "appartement": "m", "pièce": "f", "extérieur": "m",
    "intérieur": "m", "façade": "f", "barbecue": "m", "cuisinette": "f", "kitchenette": "f", "loggia": "f",
    # éclairage et appareils
    "lampe": "f", "lampes": "fp", "lustre": "m", "plafonnier": "m", "applique": "f", "appliques": "fp",
    "chevet": "m", "bandeau": "m", "ruban": "m", "spot": "m", "spots": "mp", "guirlande": "f", "lumière": "f",
    "lumières": "fp", "ampoule": "f", "lampadaire": "m", "veilleuse": "f", "suspension": "f", "réglette": "f",
    "néon": "m", "projecteur": "m", "led": "f", "leds": "fp", "éclairage": "m", "luminaire": "m", "liseuse": "f",
    "prise": "f", "prises": "fp", "interrupteur": "m", "inter": "m", "multiprise": "f", "porte": "f",
    "portes": "fp", "fenêtre": "f", "fenêtres": "fp", "volet": "m", "volets": "mp", "store": "m", "rideau": "m",
    "baie": "f", "radiateur": "m", "chauffage": "m", "climatisation": "f", "clim": "f", "ventilateur": "m",
    "télé": "f", "télévision": "f", "tv": "f", "box": "f", "ordinateur": "m", "portable": "m", "imprimante": "f",
    "chauffe-eau": "m", "ballon": "m", "cafetière": "f", "bouilloire": "f", "machine": "f", "lave-linge": "m",
    "sèche-linge": "m", "lave-vaisselle": "m", "four": "m", "frigo": "m", "réfrigérateur": "m", "congélateur": "m",
    "hotte": "f", "aquarium": "m", "fontaine": "f", "arrosage": "m", "pompe": "f", "sirène": "f", "alarme": "f",
    "caméra": "f", "sonnette": "f", "capteur": "m", "thermomètre": "m", "détecteur": "m", "bouton": "m",
    "aspirateur": "m", "robot": "m", "enceinte": "f", "chargeur": "m", "sapin": "m", "déshumidificateur": "m",
    "humidificateur": "m", "purificateur": "m", "bureau-lampe": "f", "tête": "f", "lit": "m", "miroir": "m",
}
# h aspiré : « le hall », pas « l'hall »
H_ASPIRE = {"hall", "hotte", "haut-parleur", "hangar", "hublot"}
VOWEL = re.compile(r"^[aeiouyhàâäéèêëîïôöûüœæ]", re.I)


def _fold(word: str) -> str:
    return unicodedata.normalize("NFC", word or "").casefold().strip(" '’")


def _tokens(name: str) -> list[str]:
    toks = re.findall(r"[^\W_]+(?:['’-][^\W_]+)*", (name or "").replace("’", "'"))
    out = []
    for t in toks:
        t = _fold(t)
        t = re.sub(r"^(?:l|d|qu|j)'", "", t)              # « l'entrée » → entrée
        out.append(t)
    return out


def gender(name: str) -> Optional[tuple[str, bool]]:
    """(« m » / « f », pluriel ?) d'après le premier mot connu du nom, ou None."""
    for t in _tokens(name):
        g = WORDS.get(t)
        if g is None and "-" in t:                      # « salle-de-bain », mots composés inconnus : la tête
            g = WORDS.get(t.split("-")[0])
        if g is not None:
            return g[0], g.endswith("p")
    return None


def _lower_first(name: str) -> str:
    """« Cuisine » → « cuisine » ; un sigle (« WC », « TV », « SM1 ») garde ses majuscules."""
    if len(name) > 1 and name[1].isupper():
        return name
    return name[:1].lower() + name[1:]


def article(name: str, capital: bool = False) -> Optional[str]:
    """« la cuisine », « l'entrée », « le hall », « les toilettes » ; None si le genre est inconnu."""
    g = gender(name)
    if g is None:
        return None
    word = _lower_first(name.strip())
    first = _tokens(name)[0] if _tokens(name) else ""
    if g[1]:
        art = "les "
    elif VOWEL.match(word) and first not in H_ASPIRE:
        art = "l'"
    else:
        art = "le " if g[0] == "m" else "la "
    text = art + word
    return text[:1].upper() + text[1:] if capital else text


def contracted(prep: str, name: str) -> Optional[str]:
    """« dans la cuisine », « de la chambre » / « du salon » / « des toilettes » ; None si le genre est inconnu."""
    art = article(name)
    if art is None:
        return None
    if prep == "de":
        if art.startswith("le "):
            return "du " + art[3:]
        if art.startswith("les "):
            return "des " + art[4:]
        return "de " + art
    if prep == "à":
        if art.startswith("le "):
            return "au " + art[3:]
        if art.startswith("les "):
            return "aux " + art[4:]
        return "à " + art
    return f"{prep} {art}"


def agree(adjective: str, name: str) -> str:
    """« allumé » accordé au nom : allumée, allumés, allumées (masculin si le genre est inconnu)."""
    g = gender(name)
    if g is None:
        return adjective
    fem, plural = g[0] == "f", g[1]
    if fem and not adjective.endswith("e"):
        adjective += "e"
    if plural and not adjective.endswith("s"):
        adjective += "s"
    return adjective


def verb_be(name: str) -> str:
    g = gender(name)
    return "sont" if g and g[1] else "est"


def state(name: str, adjective: str) -> str:
    """« La cuisine est allumée » ; genre inconnu : « Inter E/C : c'est allumé »."""
    subject = article(name, capital=True)
    if subject is None:
        return f"{name} : c'est {adjective}"
    return f"{subject} {verb_be(name)} {agree(adjective, name)}"


def articles_for(words: list[str]) -> Optional[list[str]]:
    """Pour la grammaire de Vosk : le seul bon article (« la cuisine », « l'entrée ») si le genre est connu."""
    name = " ".join(words)
    art = article(name)
    return [art] if art else None
