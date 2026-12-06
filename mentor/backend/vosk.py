"""Reconnaissance vocale hors ligne : Vosk (alphacep, Apache-2.0) appelé par ctypes, sans le module Python `vosk`
(il tire requests, tqdm, srt, websockets… qu'apt n'a pas tous). Pas de Vosk dans apt : Mentor télécharge la
bibliothèque officielle et le petit modèle français, empreintes SHA-256 FIGÉES ici (`installer.py`), dans
~/.local/share/mentor — comme yt-dlp dans Phémios.

Toujours avec une GRAMMAIRE (liste fermée de mots, « [unk] » pour le reste) : le petit modèle comprend très mal le
français libre (« m'entends par une chimère »), très bien une liste de mots (« mentor allume chevet »). Mots passés
tels quels en UTF-8 (`ensure_ascii=False` : « \\u00e9teins » est ignoré par Vosk).
"""

from __future__ import annotations

import ctypes
import json
import locale
import re
import os
import platform
import struct
from typing import Optional

from gi.repository import GLib

VOSK_VERSION = "0.3.45"
# fichier de la publication officielle (github.com/alphacep/vosk-api/releases) → empreinte SHA-256
LIBS = {
    "x86_64": ("vosk-linux-x86_64-0.3.45.zip", "bbdc8ed85c43979f6443142889770ea95cbfbc56cffb5c5dcd73afa875c5fbb2"),
    "aarch64": ("vosk-linux-aarch64-0.3.45.zip", "45e95d37755deb07568e79497d7feba8c03aee5a9e071df29961aa023fd94541"),
}
LIB_URL = "https://github.com/alphacep/vosk-api/releases/download/v0.3.45/"
MODELS = {   # langue → (nom, empreinte du zip, taille en Mo)
    "fr": ("vosk-model-small-fr-0.22", "cabf6180e177eb9b3a9a9d43a437bd5e549f3a7d09525e5d69a3fed787be12ad", 41),
}
MODEL_URL = "https://alphacephei.com/vosk/models/"
RATE = 16000


def data_dir() -> str:
    return os.path.join(GLib.get_user_data_dir(), "mentor")


def arch() -> str:
    m = platform.machine()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(m.lower(), m)


def lib_path() -> str:
    return os.environ.get("MENTOR_VOSK_LIB") or os.path.join(data_dir(), "vosk", "libvosk.so")


def model_path(lang: str = "fr") -> str:
    return os.environ.get("MENTOR_VOSK_MODEL") or os.path.join(data_dir(), "models", MODELS[lang][0])


def installed(lang: str = "fr") -> bool:
    return os.path.isfile(lib_path()) and os.path.isfile(os.path.join(model_path(lang), "am", "final.mdl"))


def supported() -> bool:
    return arch() in LIBS


# ------------------------------------------------------------------ découpage des phrases

# Silence (en secondes) après lequel Vosk juge une phrase finie. Le petit modèle français dit 0,5 / 1,0 / 2,0 : vu chez
# Tof, « Mentor, allume le… (respiration) … chevet » était coupé avant la fin. Vosk 0.3.45 ne permet pas de le changer
# par son API (vosk_recognizer_set_endpointer_delays arrive en 0.3.47) : on règle conf/model.conf, lu au chargement.
ENDPOINTS = {"rule2": 1.0, "rule3": 1.5, "rule4": 2.5}


def tune_model(path: str) -> bool:
    """Règle le découpage des phrases du modèle (`ENDPOINTS`). True si le fichier a changé."""
    conf = os.path.join(path, "conf", "model.conf")
    try:
        with open(conf, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return False
    out, seen = [], set()
    for line in lines:
        key = line.split("=", 1)[0]
        rule = next((r for r in ENDPOINTS if key == f"--endpoint.{r}.min-trailing-silence"), None)
        if rule:
            seen.add(rule)
            line = f"{key}={ENDPOINTS[rule]}"
        out.append(line)
    for rule in ENDPOINTS:
        if rule not in seen:
            out.append(f"--endpoint.{rule}.min-trailing-silence={ENDPOINTS[rule]}")
    if out == lines:
        return False
    tmp = conf + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(out) + "\n")
        os.replace(tmp, conf)
    except OSError:
        return False
    return True


# ------------------------------------------------------------------ vocabulaire du modèle

def _read_string(f) -> str:
    n = struct.unpack("<i", f.read(4))[0]
    return f.read(n).decode("utf-8", "replace")


def model_words(path: str) -> set[str]:
    """Mots que le modèle connaît : table des symboles de sortie de graph/Gr.fst (format binaire d'OpenFst, lue
    sans OpenFst). Un mot absent est ignoré par Vosk (« Ignoring word missing in vocabulary ») : un appareil qui
    porte ce nom ne peut pas être entendu. Ensemble vide si le fichier ne se lit pas (on ne prévient de rien)."""
    fst = os.path.join(path, "graph", "Gr.fst")
    try:
        with open(fst, "rb") as f:
            if struct.unpack("<i", f.read(4))[0] != 2125659606:
                return set()
            _read_string(f)                      # type de FST
            _read_string(f)                      # type d'arc
            _version, flags = struct.unpack("<ii", f.read(8))
            f.read(8 + 8 + 8 + 8)                # propriétés, état de départ, nombres d'états et d'arcs
            out: set[str] = set()
            for bit in (1, 2):                   # 1 : symboles d'entrée, 2 : de sortie (les mots)
                if not flags & bit:
                    continue
                if struct.unpack("<i", f.read(4))[0] != 2125658996:
                    return set()
                _read_string(f)
                f.read(8)                        # prochaine clé libre
                size = struct.unpack("<q", f.read(8))[0]
                words = set()
                for _ in range(size):
                    words.add(_read_string(f))
                    f.read(8)
                out = words
            return out
    except (OSError, struct.error, MemoryError):
        return set()


# ------------------------------------------------------------------ bibliothèque

def numeric_c():
    """Nombres écrits avec un POINT dans tout le processus (Vosk / Kaldi : résultats JSON, lecture de model.conf).
    GTK active la langue du système (en français, la virgule) ; l'interface n'en dépend pas."""
    try:
        locale.setlocale(locale.LC_NUMERIC, "C")
    except locale.Error:
        pass


class VoskError(Exception):
    pass


class Vosk:
    """La bibliothèque chargée une fois ; `Model` (lourd : chargé une fois) et `Recognizer` (un par grammaire)."""

    def __init__(self, path: Optional[str] = None):
        numeric_c()
        try:
            lib = ctypes.CDLL(path or lib_path())
        except OSError as e:
            raise VoskError(str(e)) from None
        lib.vosk_set_log_level.argtypes = [ctypes.c_int]
        lib.vosk_model_new.restype = ctypes.c_void_p
        lib.vosk_model_new.argtypes = [ctypes.c_char_p]
        lib.vosk_model_free.argtypes = [ctypes.c_void_p]
        lib.vosk_recognizer_new.restype = ctypes.c_void_p
        lib.vosk_recognizer_new.argtypes = [ctypes.c_void_p, ctypes.c_float]
        lib.vosk_recognizer_new_grm.restype = ctypes.c_void_p
        lib.vosk_recognizer_new_grm.argtypes = [ctypes.c_void_p, ctypes.c_float, ctypes.c_char_p]
        lib.vosk_recognizer_set_words.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.vosk_recognizer_set_max_alternatives.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.vosk_recognizer_accept_waveform.restype = ctypes.c_int
        lib.vosk_recognizer_accept_waveform.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        for name in ("vosk_recognizer_result", "vosk_recognizer_partial_result", "vosk_recognizer_final_result"):
            getattr(lib, name).restype = ctypes.c_char_p
            getattr(lib, name).argtypes = [ctypes.c_void_p]
        lib.vosk_recognizer_reset.argtypes = [ctypes.c_void_p]
        lib.vosk_recognizer_free.argtypes = [ctypes.c_void_p]
        # -2 : erreurs seulement. Vu chez Tof : à -1, Kaldi écrivait un avertissement par morceau de grammaire contenant
        # un mot inconnu du modèle (« sm1 », « 2 »…), des centaines de lignes à chaque grammaire
        lib.vosk_set_log_level(-2)
        self.lib = lib

    def model(self, path: str) -> "Model":
        return Model(self, path)


class Model:
    def __init__(self, vosk: Vosk, path: str):
        self.vosk = vosk
        self.ptr = vosk.lib.vosk_model_new(path.encode())
        if not self.ptr:
            raise VoskError(f"model: {path}")

    def recognizer(self, words: Optional[list[str]], alternatives: int = 0) -> "Recognizer":
        return Recognizer(self, words, alternatives)

    def free(self):
        if self.ptr:
            self.vosk.lib.vosk_model_free(self.ptr)
            self.ptr = None


class Recognizer:
    """Grammaire = morceaux de phrases (« allume le chevet ») que Vosk enchaîne. Résultats : (texte,
    [(mot, confiance, début, fin)]) — temps en secondes depuis la création (ou le dernier `reset`)."""

    def __init__(self, model: Model, words: Optional[list[str]], alternatives: int = 0):
        """`words` None : sans grammaire (ce que Vosk entend librement). `alternatives` : les N meilleures hypothèses
        (`alternatives` après `result()` : leurs mots ; les résultats rendus restent ceux de la meilleure)."""
        self.alternatives: list = []
        self.lib = model.vosk.lib
        if words is None:
            self.ptr = self.lib.vosk_recognizer_new(model.ptr, float(RATE))
        else:
            phrases = sorted({" ".join(w.split()) for w in words} - {""})       # ni vide, ni espaces en trop
            grammar = json.dumps(phrases + ["[unk]"], ensure_ascii=False).encode()
            self.ptr = self.lib.vosk_recognizer_new_grm(model.ptr, float(RATE), grammar)
        if not self.ptr:
            raise VoskError("recognizer")
        self.lib.vosk_recognizer_set_words(self.ptr, 1)
        if alternatives:
            self.lib.vosk_recognizer_set_max_alternatives(self.ptr, alternatives)

    def accept(self, pcm: bytes) -> bool:
        """True : fin d'un énoncé (silence), `result()` le donne."""
        return self.lib.vosk_recognizer_accept_waveform(self.ptr, pcm, len(pcm)) == 1

    @staticmethod
    def _parse(raw: bytes) -> tuple[str, list]:
        """PIÈGE vu chez Tof (des jours à chercher) : Vosk écrit ses nombres selon LC_NUMERIC ; dans une application
        GTK en français, « "conf" : 1,000000 » — JSON illisible, chaque phrase lue VIDE (« mot d'activation : — »).
        L'application impose LC_NUMERIC=C (`numeric_c`) ; ici, une virgule entre deux chiffres est aussi relue."""
        text = raw.decode("utf-8", "replace")
        try:
            d = json.loads(text)
        except ValueError:
            try:
                d = json.loads(re.sub(r"(?<=\d),(?=\d)", ".", text))
            except ValueError:
                return "", []
        if not isinstance(d, dict):
            return "", []
        alts = d.get("alternatives")
        if isinstance(alts, list) and alts:           # N meilleures : la première fait foi (confiance non donnée)
            d = {"text": alts[0].get("text", ""), "result": [dict(w, conf=1.0) for w in alts[0].get("result", [])]}
        words = [(w.get("word", ""), float(w.get("conf", 0)), float(w.get("start", 0)), float(w.get("end", 0)))
                 for w in d.get("result", [])]
        return d.get("text", d.get("partial", "")), words

    @staticmethod
    def _alternatives(raw: bytes) -> list:
        try:
            d = json.loads(re.sub(r"(?<=\d),(?=\d)", ".", raw.decode("utf-8", "replace")))
        except ValueError:
            return []
        alts = d.get("alternatives") if isinstance(d, dict) else None
        return [[(w.get("word", ""), float(w.get("start", 0)), float(w.get("end", 0))) for w in a.get("result", [])]
                for a in alts or [] if isinstance(a, dict)]

    def result(self) -> tuple[str, list]:
        return self._keep(self.lib.vosk_recognizer_result(self.ptr))

    def _keep(self, raw: bytes) -> tuple[str, list]:
        text, words = self._parse(raw)
        self.alternatives = self._alternatives(raw)
        return text, words

    def partial(self) -> str:
        return self._parse(self.lib.vosk_recognizer_partial_result(self.ptr))[0]

    def final(self) -> tuple[str, list]:
        return self._keep(self.lib.vosk_recognizer_final_result(self.ptr))

    def reset(self):
        self.lib.vosk_recognizer_reset(self.ptr)

    def free(self):
        if self.ptr:
            self.lib.vosk_recognizer_free(self.ptr)
            self.ptr = None
