"""Comprendre une commande (sans GTK, testé par `test_commands`).

Entrée : les mots reconnus par Vosk (en minuscules, avec leurs accents, ceux du vocabulaire seulement) et ce
qu'Euryclée décrit (`Describe` : appareils, aspirateurs et leurs pièces, scènes). Sortie : une `Command` à
envoyer à Euryclée, ou une raison en clair.

Règles (en français pour l'instant ; les mots de liaison « le », « la », « du »… sont ignorés) :
- « allume / éteins <appareil> » ; une touche d'un interrupteur multiple par son nom ;
- « <lampe> à cinquante (pour cent) », « mets <lampe> à vingt-cinq » → luminosité ;
- « allume / éteins les lumières », « éteins tout » → l'onglet Lumières seulement (jamais les prises : celle du
  portable de Tof gère sa charge) ; « les prises », « les interrupteurs » → ces onglets ;
- aspirateur (« aspirateur », son nom, ou un verbe qui n'appartient qu'à lui) : nettoyer telles pièces, lancer,
  pause, retour à la base, « où es-tu » ;
- « scène <nom> » ou « lance <nom de scène> » ;
- QUESTIONS (demande de Tof), reconnues à leurs mots (« quelle », « combien », « est-ce que », « est »…) et
  traitées AVANT tout le reste — une question ne commande jamais rien : « quelle température dans la salle de
  bain ? », « quelle humidité… », « est-ce que la porte d'entrée est fermée ? », « est-ce que le chevet est
  allumé ? », « quelles lumières sont allumées ? », « qu'est-ce qui est ouvert ? ». Seuls les CAPTEURS répondent
  aux questions de température et d'ouverture : « Salle de bain » (interrupteur) et « Salle de bain »
  (thermomètre) ne se gênent pas.
Un appareil se désigne par une partie de son nom (« salon » pour « Plafonnier salon ») si elle est sans ambiguïté.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

WAKE = "mentor"
LINKS = {"le", "la", "les", "l'", "du", "de", "des", "d'", "mon", "ma", "mes", "au", "aux", "à", "a",
         "et", "en", "sur", "dans", "pour", "cent", "s'il", "te", "plaît", "plait", "merci", "stp", "vous", "tu",
         "moi", "s'", "il", "lui", "pièce", "pièces"}
ON = {"allume", "allumer", "allumez", "active", "activer", "activez", "rallume", "rallumer", "démarre", "ouvre"}
OFF = {"éteins", "éteindre", "éteignez", "éteint", "coupe", "couper", "coupez", "désactive", "désactiver",
       "arrête", "arrêter", "ferme"}
SET = {"mets", "mettre", "mettez", "règle", "régler", "réglez", "passe", "baisse", "monte"}
VACUUM = {"aspirateur", "robot"}
VAC_START = {"lance", "lancer", "démarre", "démarrer", "nettoie", "nettoyer", "nettoyez", "aspire", "aspirer",
             "passe", "fais", "fait"}
VAC_STOP = {"pause", "arrête", "arrêter", "stop", "stoppe"}
VAC_DOCK = {"base", "rentre", "rentrer", "retour", "range", "recharge"}
VAC_LOCATE = {"où", "trouve", "cherche", "localise"}
VAC_ONLY = {"nettoie", "nettoyer", "nettoyez", "aspire", "aspirer", "rentre", "rentrer", "base"}
NOT = {"pas", "jamais", "sauf", "excepté"}               # jamais le contraire de ce qui est demandé
SCENE = {"scène", "scènes"}
SCENE_VERBS = {"lance", "lancer", "active", "activer", "démarre"}
# « toutes » n'y est pas : « éteins toutes les prises » éteignait les LUMIÈRES
TABS = {"lumières": "lights", "lumière": "lights", "lampes": "lights", "tout": "lights",
        "prises": "plugs", "interrupteurs": "switches"}
UNITS = {"zéro": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
         "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15,
         "seize": 16, "vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60,
         "cent": 100}
PERCENT = {"pour", "cent", "pourcent", "pourcents", "pourcentage", "%"}
QUESTION = {"quelle", "quel", "quelles", "quels", "combien", "est-ce", "est", "sont", "qu'est-ce", "est-il",
            "est-elle", "fait-il"}
Q_TEMP = {"température", "chaud", "froid", "degrés", "combien"}
Q_HUMID = {"humidité"}
Q_OPEN = {"ouvert", "ouverte", "ouverts", "ouvertes"}
Q_CLOSED = {"fermé", "fermée", "fermés", "fermées"}
Q_LIT = {"allumé", "allumée", "allumés", "allumées"}
Q_DARK = {"éteint", "éteinte", "éteints", "éteintes"}


def fold(text: str) -> str:
    """Accents et casse ignorés (pour comparer)."""
    text = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in text if not unicodedata.combining(c)).casefold()


def typed(text: str) -> str:
    """Commande tapée : sans ponctuation, apostrophe droite, « 45% » coupé (« allume le salon. » : incomprise)."""
    text = re.sub(r"(\d)\s*%", r"\1 %", text.lower().replace("’", "'"))
    return " ".join(re.sub(r"[.,;:!?…«»\"“”]", " ", text).split())


def words_of(name: str, lexicon: Optional[set] = None) -> list[str]:
    """Mots d'un nom tels que Vosk peut les rendre : minuscules, accents gardés ; « Entrée / porche » → entrée,
    porche ; un mot composé absent du vocabulaire est coupé (« l'entrée » → l', entrée)."""
    out = []
    toks = []
    for tok in re.findall(r"[^\W_]+(?:['’-][^\W_]+)*'?", (name or "").lower().replace("’", "'")):
        # chiffres dits en mots (vu chez Tof : « Lampe 2 », « SM1 », « CH3 » — Vosk ne connaît que des mots) :
        # « 2 » → deux, « ch3 » → ch + trois (la partie lettres reste signalée comme inaudible)
        for part in re.findall(r"\d+|[^\d]+", tok):
            toks.append(french_number(int(part)) if part.isdigit() and int(part) <= 100 else part)
    for tok in toks:
        if lexicon is None or tok in lexicon or not re.search(r"['-]", tok):
            out.append(tok)
            continue
        for part in re.split(r"(?<=')|-", tok):
            if part:
                out.append(part)
    return out


ELISION = re.compile(r"^(?:l|d|j|s|qu|n|t|m|c)'(?=\w)")


def base(word: str) -> str:
    """Le modèle range les élisions en UN mot (« l'aspirateur », « l'entrée ») : on compare sans elles."""
    return ELISION.sub("", word)


def elided(word: str) -> list[str]:
    """Formes avec élision d'un mot qui commence par une voyelle ou un h (à ajouter à la grammaire)."""
    if re.match(r"[aeiouyhéèêàâîôûœ]", word):
        return [f"l'{word}", f"d'{word}"]
    return []


def significant(words: list[str]) -> list[str]:
    return [base(w) for w in words if w not in LINKS and base(w) not in LINKS]


def french_number(n: int) -> str:
    """Écriture d'un nombre de 0 à 100 (rectifiée : traits d'union, « et » avant un / onze)."""
    small = ["zéro", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix", "onze", "douze",
             "treize", "quatorze", "quinze", "seize"]
    if n <= 16:
        return small[n]
    if n < 20:
        return "dix-" + small[n - 10]
    if n == 100:
        return "cent"
    tens = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante", 8: "quatre-vingt"}
    t, u = divmod(n, 10)
    if t in (7, 9):
        base, rest = tens[t - 1], 10 + u
        return base + ("-et-" if rest == 11 and t == 7 else "-") + french_number(rest)
    if u == 0:
        return tens[t] + ("s" if t == 8 else "")
    return tens[t] + ("-et-" if u == 1 and t != 8 else "-") + small[u]


def number_words() -> set[str]:
    """Mots des nombres de 0 à 100, tels qu'écrits (« vingt-cinq ») et coupés (« vingt », « cinq »)."""
    out = set()
    for n in range(0, 101):
        w = french_number(n)
        out.add(w)
        out.update(w.split("-"))
    out.discard("et")
    return out


def parse_number(words: list[str]) -> Optional[int]:
    """Premier nombre dit (0 à 100), ou None : « soixante-quinze », « quatre-vingt-dix », « vingt et un »."""
    parts: list[str] = []
    started = False
    for i, w in enumerate(words):
        if w == "cent" and i and words[i - 1] == "pour":
            if started:
                break
            continue                                     # « à [incompris] pour cent » : 100 %, sinon
        pieces = [p for p in w.split("-") if p]
        if pieces and all(p in UNITS or p == "et" for p in pieces) and not (pieces == ["et"] and not started):
            parts.extend(pieces)
            started = True
        elif w.isdigit():
            return min(100, int(w))
        elif started:
            break
    parts = [p for p in parts if p != "et"]
    if not parts or parts in (["un"], ["une"]) and not started:
        return None
    total, i = 0, 0
    while i < len(parts):
        p = parts[i]
        if p == "quatre" and i + 1 < len(parts) and parts[i + 1] in ("vingt", "vingts"):
            total += 80
            i += 2
            continue
        total += UNITS[p]
        i += 1
    return total if 0 <= total <= 100 else None


# ------------------------------------------------------------------ ce qu'Euryclée décrit

@dataclass
class Target:
    kind: str                       # device, outlet, room, vacuum, scene
    id: str
    name: str
    words: list
    tab: str = ""
    index: int = -1                 # touche d'un interrupteur multiple ; pièce : son numéro
    dimmable: bool = False
    vacuum: str = ""                # pièce : son aspirateur
    impulse: bool = False           # derrière un télérupteur (Euryclée) : pas d'état, « actionné »


@dataclass
class Catalog:
    devices: list = field(default_factory=list)      # Target device / outlet
    vacuums: list = field(default_factory=list)
    rooms: list = field(default_factory=list)
    scenes: list = field(default_factory=list)
    climates: list = field(default_factory=list)     # thermomètres (questions de température / d'humidité)
    contacts: list = field(default_factory=list)     # portes et fenêtres (questions « ouvert ? »)

    @classmethod
    def from_describe(cls, d: dict, lexicon: Optional[set] = None) -> "Catalog":
        c = cls()
        for dev in d.get("devices") or []:
            if dev.get("kind") in ("climate", "contact"):     # ne se commandent pas, répondent aux questions
                name = dev.get("name") or ""
                (c.climates if dev["kind"] == "climate" else c.contacts).append(
                    Target(dev["kind"], dev["id"], name, words_of(name, lexicon)))
                continue
            if dev.get("tab") not in ("lights", "switches", "plugs"):
                continue                          # sécurité, boutons : rien à commander
            name = dev.get("name") or ""
            c.devices.append(Target("device", dev["id"], name, words_of(name, lexicon), tab=dev["tab"],
                                    dimmable="brightness" in dev, impulse=bool(dev.get("impulse"))))
            pulses = set(dev.get("impulse_outlets") or [])
            for i, outlet in enumerate(dev.get("outlets") or []):
                c.devices.append(Target("outlet", dev["id"], outlet, words_of(outlet, lexicon), tab=dev["tab"],
                                        index=i, impulse=i in pulses))
        for v in d.get("vacuums") or []:
            c.vacuums.append(Target("vacuum", v["id"], v.get("name") or "", words_of(v.get("name"), lexicon)))
            for r in v.get("rooms") or []:
                c.rooms.append(Target("room", v["id"], r["name"], words_of(r["name"], lexicon), index=r.get("id", -1),
                                      vacuum=v["id"]))
        for s in d.get("scenes") or []:
            c.scenes.append(Target("scene", s["id"], s.get("name") or "", words_of(s.get("name"), lexicon)))
        return c

    def all_targets(self) -> list:
        return self.devices + self.vacuums + self.rooms + self.scenes + self.climates + self.contacts


GRAMMAR_NUMBERS = (5, 10, 15, 20, 25, 30, 40, 50, 60, 70, 75, 80, 90, 100)
VERB_FORMS = ("allume", "éteins", "mets", "coupe", "rallume", "active")


def _with_articles(words: list[str]) -> set[str]:
    """« chevet » → le chevet, la chevet, chevet ; « entrée » → l'entrée aussi (le modèle range l'élision en un
    mot). Le modèle sait mal deviner un article qu'on ne lui a pas donné : on les donne tous."""
    name = " ".join(words)
    from . import french
    known = french.articles_for(words)
    if known:                         # genre connu (« la cuisine », « l'entrée ») : le seul bon article, moins de choix
        return {name} | set(known)
    out = {name, f"le {name}", f"la {name}"}
    if name.endswith(("s", "x")):
        out.add(f"les {name}")
    if words and elided(words[0]):
        out.add(" ".join([f"l'{words[0]}"] + words[1:]))
    return out


def grammar(catalog: Catalog) -> list[str]:
    """Grammaire de Vosk : des MORCEAUX de phrases que Vosk enchaîne (« mentor » + « mets le salon » + « à
    cinquante pour cent »). Mesuré avec la voix d'espeak-ng : mots en vrac = des erreurs sur les nombres et les
    pièces ; morceaux de phrases = 10 sur 10, et une phrase sans « mentor » ne déclenche rien."""
    out = {WAKE, "s'il te plaît", "merci"}
    names = set()
    for t in catalog.devices:
        names |= _with_articles(t.words)
        sig = significant(t.words)
        if len(sig) > 1:                         # « le salon » pour « Plafonnier salon »
            for w in sig:
                names |= _with_articles([w])
    for tab in ("toutes les lumières", "les lumières", "tout", "les prises", "les interrupteurs",
                "toutes les prises", "tous les interrupteurs"):
        names.add(tab)
    for n in names:
        out.add(n)
        for v in VERB_FORMS:
            out.add(f"{v} {n}")
    for n in GRAMMAR_NUMBERS:
        w = french_number(n)
        out |= {f"à {w} pour cent", f"à {w}"}
    if catalog.vacuums:
        out |= {"aspirateur", "l'aspirateur", "le robot", "lance l'aspirateur", "passe l'aspirateur",
                "aspirateur pause", "pause", "arrête l'aspirateur", "aspirateur rentre à la base", "rentre à la base",
                "à la base", "aspirateur où es-tu", "où es-tu"}
        for v in catalog.vacuums:
            out |= _with_articles(v.words)
        for r in catalog.rooms:
            for n in _with_articles(r.words):
                out |= {f"aspirateur dans {n}", f"dans {n}", f"nettoie {n}", f"et {n}", n}
    for sc in catalog.scenes:
        n = " ".join(sc.words)
        out |= {f"scène {n}", f"lance {n}", f"active {n}", n}
    out |= _question_grammar(catalog, names)
    return sorted(out)


def _question_grammar(catalog: Catalog, device_names: set) -> set:
    """Morceaux des questions (Vosk les enchaîne comme ceux des commandes)."""
    out = {"est-ce que", "est-ce qu'il", "qu'est-ce qui est", "qu'est-ce qui est allumé", "qu'est-ce qui est ouvert",
           "est ouverte", "est ouvert", "est fermée", "est fermé", "est allumée", "est allumé", "est éteinte",
           "est éteint", "sont ouvertes", "sont fermées", "sont allumées", "sont éteintes", "tout est fermé",
           "tout est éteint"}
    if catalog.climates:
        out |= {"quelle température", "quelle est la température", "quelle température fait-il", "il fait combien",
                "combien fait-il", "quelle humidité", "quelle est l'humidité", "la température", "l'humidité"}
    if catalog.contacts:
        out |= {"quelles fenêtres sont ouvertes", "quelles portes sont ouvertes", "les fenêtres", "les portes",
                "quel accès est ouvert", "quels accès sont ouverts", "quelle porte est ouverte",
                "quelle fenêtre est ouverte", "est-ce qu'il y a quelque chose d'ouvert"}
    out |= {"quelles lumières sont allumées", "quelles lampes sont allumées"}
    for t in catalog.climates + catalog.contacts:
        for n in _with_articles(t.words):
            out.add(n)
            out.add(f"dans {n}")
            if n.startswith("le "):
                out.add("du " + n[3:])
            elif n.startswith("la ") or n.startswith("l'"):
                out.add("de " + n)
        sig = significant(t.words)
        if len(sig) > 1:
            for w in sig:
                out |= _with_articles([w])
    # PAS de phrases entières « le chevet est éteint » : essayé, elles faisaient concurrence aux commandes (« aspirateur
    # dans la cuisine » entendu « aspirateur dans la allumé »). Fin perdue → `_question` donne l'état quand même.
    return out | device_names


def vocabulary(catalog: Catalog) -> set[str]:
    """Tous les mots de la grammaire."""
    return {w for phrase in grammar(catalog) for w in phrase.split()}


def unhearable(catalog: Catalog, lexicon: set) -> list[tuple[str, list]]:
    """Noms dont des mots manquent au modèle : [(nom, mots manquants)] (à renommer dans Euryclée)."""
    if not lexicon:
        return []
    out = []
    seen = set()
    for t in catalog.all_targets():
        missing = [w for w in significant(t.words) if w not in lexicon]
        if missing and (t.name, t.kind) not in seen:
            seen.add((t.name, t.kind))
            out.append((t.name, missing))
    return out


# ------------------------------------------------------------------ analyse

@dataclass
class Command:
    action: str                     # power, outlet, brightness, tab, vacuum, rooms, scene, question
    target: str = ""                # identifiant (appareil, aspirateur, scène) ou onglet
    on: bool = True
    value: int = 0                  # luminosité, ou numéro de touche
    names: list = field(default_factory=list)      # pièces
    label: str = ""                 # ce qui a été compris, en clair (nom de l'appareil…)
    impulse: bool = False           # touche derrière un télérupteur : « actionné », pas d'état


class NotUnderstood(Exception):
    """Raison en clair : « unknown » (rien reconnu), « ambiguous » (plusieurs), « missing_verb »…"""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code, self.detail = code, detail


def _match(targets: list, said: list) -> list:
    """Cibles dont le nom est dit : tous ses mots importants d'abord (les plus longs gagnent), sinon une partie
    sans ambiguïté. Comparaison sans accents."""
    folded = [fold(base(w)) for w in said]
    numbers = {fold(w) for w in number_words()}
    scored = []
    for t in targets:
        sig = [fold(w) for w in significant(t.words)] or [fold(base(w)) for w in t.words]
        if not sig:
            continue
        hits = sum(1 for w in sig if w in folded)
        # un nombre seul ne désigne personne : « mets le salon à vingt » lançait le « Xiaomi X20+ »
        if hits and (hits == len(sig) or any(w in folded and w not in numbers for w in sig)):
            scored.append((hits == len(sig), hits, len(sig), t))
    if not scored:
        return []
    full = [s for s in scored if s[0]]
    if full:
        best = max(s[1] for s in full)
        return [s[3] for s in full if s[1] == best]
    best = max(s[1] for s in scored)
    return [s[3] for s in scored if s[1] == best]


def _one(found: list, what: str):
    ids = {(t.kind, t.id, t.index) for t in found}
    if len(ids) > 1:
        raise NotUnderstood("ambiguous", ", ".join(sorted({t.name for t in found})))
    return found[0] if found else None


def incomplete(text: str) -> bool:
    """Un verbe sans ce qu'il commande (« allume le », « mets la ») : la suite arrive après une pause."""
    said = [base(w) for w in text.lower().split() if w not in ("[unk]", WAKE)]
    verbs = ON | OFF | SET | VAC_START | SCENE_VERBS
    return bool(said) and any(w in verbs for w in said) and all(w in verbs or w in LINKS or w == "l'" for w in said)


def _last_verb(said: list) -> Optional[bool]:
    """Allumer (True), éteindre (False) : le dernier verbe dit gagne ; None sans verbe."""
    for w in reversed(said):
        if w in ON:
            return True
        if w in OFF:
            return False
    return None


def parse(text: str, catalog: Catalog) -> Command:
    said = [base(w) for w in text.lower().split() if w != "[unk]"]
    while said and said[0] == WAKE:
        said = said[1:]
    if not said:
        raise NotUnderstood("empty")
    s = set(said)
    if s & NOT and not any(s & NOT & set(t.words) for t in catalog.all_targets()):
        raise NotUnderstood("unknown")                   # « tout sauf la chambre » éteignait la chambre

    # --- questions : AVANT tout le reste, et jamais une commande (« est-ce que le chevet est éteint ? »)
    if s & QUESTION:
        return _question(said, s, catalog)

    # --- aspirateur
    vac_named = _match(catalog.vacuums, said) if catalog.vacuums else []
    rooms = _match(catalog.rooms, said) if catalog.rooms else []
    if catalog.vacuums and (s & VACUUM or vac_named or s & VAC_ONLY):
        vac = _one(vac_named, "vacuum") or catalog.vacuums[0]
        rooms = [r for r in rooms if r.vacuum == vac.id]
        if s & VAC_DOCK:
            return Command("vacuum", vac.id, value=0, names=["dock"], label=vac.name)
        if s & VAC_LOCATE:
            return Command("vacuum", vac.id, names=["locate"], label=vac.name)
        if s & (VAC_STOP | OFF):                         # « éteins l'aspirateur » le LANÇAIT
            return Command("vacuum", vac.id, names=["stop"], label=vac.name)
        if rooms:
            # TOUTES les pièces dites en entier, pas seulement celles au nom le plus long : « la cuisine et la
            # salle de bain » ne gardait que la salle de bain (2 mots contre 1)
            heard = {fold(base(x)) for x in said}
            full = [r for r in catalog.rooms if r.vacuum == vac.id
                    and all(fold(w) in heard for w in significant(r.words) or [base(w) for w in r.words])]
            chosen = full or rooms
            return Command("rooms", vac.id, names=[r.name for r in chosen], label=vac.name)
        if s & {"dans", "pièce", "pièces"}:
            # une pièce était demandée (« aspirateur dans la … ») mais pas comprise : surtout pas TOUT le ménage
            # (vu au banc avec une télé : « aspirateur dans la la tv » lançait l'aspirateur partout)
            raise NotUnderstood("unknown")
        return Command("vacuum", vac.id, names=["start"], label=vac.name)

    # --- scènes
    if s & SCENE:
        scene = _one(_match(catalog.scenes, said), "scene")
        if scene is None:
            raise NotUnderstood("unknown_scene")
        return Command("scene", scene.id, label=scene.name)

    verb_on, verb_off = bool(s & ON), bool(s & OFF)
    number = parse_number(said)
    devices = _match(catalog.devices, said)
    # une touche nommée l'emporte sur son appareil quand les deux sont dits en entier
    if any(t.kind == "outlet" for t in devices):
        devices = [t for t in devices if t.kind == "outlet"] or devices
    if devices:
        t = _one(devices, "device")
        on = _last_verb(said)
        # le nombre dit HORS du nom (« allume la lampe deux » n'est pas une luminosité de 2 %)
        name = [fold(base(w)) for w in t.words for w in w.split("-")]
        number = parse_number([w for w in said if not all(fold(base(p)) in name for p in w.split("-"))])
        if number is not None and t.dimmable and on is not False:
            if number == 0:
                return Command("power", t.id, on=False, label=t.name)
            return Command("brightness", t.id, value=max(1, min(100, number)), label=t.name)
        if on is None:
            raise NotUnderstood("not_dimmable" if number is not None else "missing_verb", t.name)
        if t.kind == "outlet":
            return Command("outlet", t.id, on=on, value=t.index, label=t.name, impulse=t.impulse)
        return Command("power", t.id, on=on, label=t.name, impulse=t.impulse)

    # --- un onglet entier (« éteins les lumières », « éteins tout » = les lumières seulement)
    tabs = [TABS[w] for w in said if w in TABS and w != "tout"] or [TABS[w] for w in said if w in TABS]
    if tabs and (verb_on or verb_off):
        return Command("tab", tabs[0], on=bool(_last_verb(said)), label=tabs[0])

    # --- une scène dite par son nom (« lance bonne nuit »)
    if s & SCENE_VERBS and catalog.scenes:
        scene = _one(_match(catalog.scenes, said), "scene")
        if scene is not None:
            return Command("scene", scene.id, label=scene.name)
    raise NotUnderstood("unknown")


def _question(said: list, s: set, catalog: Catalog) -> Command:
    """Command(action="question", target=sorte, names=[identifiants visés ou rien = tous], value=état demandé).
    Sortes : temperature, humidity, contact (value 1 = « ouvert ? », 0 = « fermé ? »), state (allumé ?), lights."""
    def pick(targets):
        found = _match(targets, said)
        return [t.id for t in found]
    if s & Q_HUMID and catalog.climates:
        return Command("question", "humidity", names=pick(catalog.climates))
    if s & (Q_TEMP - {"combien"}) or ("combien" in s and s & {"fait", "fait-il"}):
        if not catalog.climates:
            raise NotUnderstood("no_sensor")
        return Command("question", "temperature", names=pick(catalog.climates))
    if s & (Q_OPEN | Q_CLOSED) or s & {"porte", "portes", "fenêtre", "fenêtres", "accès", "ouverture",
                                          "ouvertures"}:
        if not catalog.contacts:
            raise NotUnderstood("no_sensor")
        return Command("question", "contact", names=pick(catalog.contacts), value=0 if s & Q_CLOSED else 1)
    devices = [t for t in _match(catalog.devices, said) if t.kind == "device"]
    if s & (Q_LIT | Q_DARK):
        if devices and not s & {"lumières", "lampes", "tout"}:
            t = _one(devices, "device")
            return Command("question", "state", names=[t.id], value=0 if s & Q_DARK else 1, label=t.name)
        return Command("question", "lights")
    if devices:                       # « est-ce que le chevet… » (la fin perdue) : son état, rien de commandé
        t = _one(devices, "device")
        return Command("question", "state", names=[t.id], label=t.name)
    raise NotUnderstood("unknown_question")


# ---------------------------------------------------------------- bruit de fond (télé) : jamais la mauvaise action
# Vu chez Tof : télé allumée, « Mentor, éteins la cuisine » a éteint une PRISE. Deux raisons, mesurées avec une
# fausse télé sous la voix : la télé ne se tait jamais, la phrase ne finit donc pas et ses mots s'ajoutent à la
# commande (« allume le chevet MET DANS À TRENTE ») ; et la grammaire fermée range ce qu'elle entend mal dans un nom
# d'appareil. D'où `parse_first` (la commande s'arrête à sa première forme complète) et `confirmed` (le verbe et
# l'appareil se retrouvent dans une relecture LIBRE du son).

NEW_CLAUSE = ON | OFF | SET | VAC_START | VAC_STOP | VAC_DOCK | SCENE_VERBS | QUESTION


def parse_first(text: str, catalog: "Catalog") -> Command:
    """Comme `parse`, mais sur le début de la phrase : la première forme complète, prolongée tant que les mots qui
    suivent la précisent (« … à cinquante pour cent », « … et la salle de bain », « lampe » → « lampe deux ») ;
    un nouveau verbe ou un mot de question ouvre une autre phrase (la télé) : ignorée. Rien de complet : `parse`."""
    tokens = [w for w in text.split() if w != "[unk]"]
    if NOT & set(tokens):
        return parse(text, catalog)
    best: Optional[Command] = None
    used: list = []
    verbs = ON | OFF | SET | VAC_START | VAC_STOP | VAC_DOCK | SCENE_VERBS
    for k in range(1, len(tokens) + 1):
        w = base(tokens[k - 1].lower())
        # un deuxième verbe ouvre une autre phrase, même si la première attendait encore sa fin (vu au banc : « mets
        # le salon à [télé :] allume le » allumait le salon)
        # (« aspirateur » suffit à le lancer, mais « aspirateur… pause », « … rentre à la base » le LANÇAIENT)
        stops = best is not None and best.names == ["start"] and w in VAC_STOP | VAC_DOCK
        if w in NEW_CLAUSE and not stops and (best is not None or any(u in verbs for u in used)):
            break
        used.append(w)
        try:
            cmd = parse(" ".join(tokens[:k]), catalog)
        except NotUnderstood as e:
            if e.code == "ambiguous" and best is not None and best.action == "tab":
                raise                                    # « les lumières du salon » (deux lampes) : pas toute la maison
            continue                                     # « aspirateur dans la » … « cuisine » : la suite précise
        if best is not None and cmd.action == "question" and best.action != "question":
            break
        if best is not None and cmd.target != best.target and not _refines(best, cmd) and not _narrows(best, cmd,
                                                                                                         catalog):
            break                                        # un AUTRE appareil (la télé : « … cent tv dans la cuisine »)
        best = cmd
    if best is None:
        return parse(" ".join(tokens[:len(used)]), catalog)       # rien de complet AVANT le deuxième verbe
    if best.action == "vacuum" and best.names == ["start"] and set(used) & {"dans", "pièce", "pièces"}:
        raise NotUnderstood("unknown")                   # une pièce demandée mais pas comprise : pas TOUT le ménage
    return best


def _narrows(old: Command, new: Command, catalog: Catalog) -> bool:
    """« éteins les lumières… de la cuisine » : la cuisine seule (toute la maison s'éteignait). Pas une prise."""
    return (old.action == "tab" and new.action in ("power", "outlet") and new.on == old.on
            and any(t.id == new.target and t.tab != "plugs" for t in catalog.devices))


def _refines(old: Command, new: Command) -> bool:
    """« lampe » → « lampe deux » : le nouveau nom contient l'ancien (même action)."""
    a = set(fold(old.label or "").split())
    b = set(fold(new.label or "").split())
    return old.action == new.action and bool(a) and a <= b


ON_STEMS = ("allum", "rallum", "activ", "demarr", "ouvr")
OFF_STEMS = ("etei", "eteign", "coup", "desactiv", "ferm")


def _distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _stem_match(word: str, name_word: str) -> bool:
    """Même mot, même début (4 lettres), ou presque le même (vu chez Tof : « cuisine » relu « usine »)."""
    if word == name_word:
        return True
    if len(word) >= 4 and len(name_word) >= 4 and word[:4] == name_word[:4]:
        return True
    # mots d'au moins 6 lettres seulement : « alle » ne doit pas passer pour « salle » (vu au banc, télé forte)
    return len(word) >= 4 and len(name_word) >= 6 and _distance(word, name_word) <= len(name_word) // 3


def _number_sounds(value: int, said: list[str]) -> bool:
    """« cinquante » relu « cinq ans », « soixante » relu « soixante-dix »… : le début du mot du nombre est là."""
    names = [w for w, v in UNITS.items() if v == value]
    return any(len(n) >= 4 and any(w[:4] == fold(n)[:4] for w in said) for n in names)


def confirmed(cmd: Command, heard: list[str], catalog: "Catalog") -> bool:
    """La commande comprise se retrouve-t-elle dans ce qu'a entendu le décodeur LIBRE (`heard`, mots relus sur le
    même son) ? Au moins un mot du nom de l'appareil (ou de la pièce, de la scène), le nombre d'une luminosité, et un
    verbe qui ne dit pas le contraire. Les questions ne commandent rien : toujours confirmées. Liste vide : pas de relecture → confirmé."""
    if not heard or cmd.action == "question":
        return True
    # « l'entrée » → « entrée » : seulement l'élision (vu chez Tof : un lstrip("ld'") rongeait « dégagement » en
    # « égagement », plus jamais confirmé, comme tout nom commençant par d ou l)
    said = [fold(w).split("'")[-1] or fold(w) for w in heard]
    if "sauf" in said:                                   # la grammaire ne le connaît pas : elle comprenait « tout »
        return False
    if cmd.action in ("power", "outlet", "tab") and not cmd.impulse:
        # verbe CONTREDIT seulement : « éteins » juste après « Mentor » est souvent relu « est », « et un »
        mine, other = (ON_STEMS, OFF_STEMS) if cmd.on else (OFF_STEMS, ON_STEMS)
        if any(w.startswith(other) for w in said) and not any(w.startswith(mine) for w in said):
            return False
    names: list[str] = []
    if cmd.action in ("power", "outlet", "brightness"):
        names = [cmd.label]
    elif cmd.action == "rooms":
        names = list(cmd.names)
    elif cmd.action == "scene":
        names = [cmd.label]
    elif cmd.action == "tab":
        names = ["lumières lumiere tout prises interrupteurs"]
    elif cmd.action == "vacuum":
        names = ["aspirateur " + cmd.label]
    if cmd.action == "brightness" and parse_number(said) != cmd.value and parse_number(heard) != cmd.value \
            and not _number_sounds(cmd.value, said):
        return False                                     # « à cinquante » : le nombre doit être entendu aussi
    words = [fold(w) for n in names for w in re.split(r"[\s/'\-]+", n or "") if len(fold(w)) >= 3]
    if not words:
        return True
    return any(_stem_match(h, w) for h in said for w in words)


def looks_like_command(tokens: list[str]) -> bool:
    """Une vraie commande ou question (un verbe, « scène », « aspirateur », un mot de question) et autre chose que des
    mots de liaison : pour une forme PROCHE de « Mentor » (« mon tort… »), qui ne réveille pas sans elle."""
    said = [base(w.lower()) for w in tokens]
    # questions : leurs vrais débuts seulement (« c'est », « est » viennent de n'importe quelle conversation)
    asks = {"quelle", "quel", "quelles", "quels", "combien", "est-ce", "qu'est-ce"}
    keys = ON | OFF | SET | VAC_START | VAC_STOP | VAC_DOCK | SCENE_VERBS | SCENE | VACUUM | asks
    return any(w in keys for w in said) and any(w not in LINKS and w not in keys for w in said)
