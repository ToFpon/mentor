"""Essai chez Tof : Vosk (Mentor actuel) contre l'hybride sherpa-onnx + Vosk, sur SA voix, avec SON micro.

    python3 -m mentor.compare            # enregistre une dizaine de phrases, puis compare
    python3 -m mentor.compare --rejouer  # compare de nouveau les phrases déjà enregistrées

Outil de diagnostic seulement (rien n'est changé dans Mentor, aucun appareil n'est commandé) : sherpa-onnx
(k2-fsa, Apache-2.0) et son modèle français en écoute continue sont téléchargés UNE fois dans
~/.cache/mentor/essai-sherpa (empreintes SHA-256 vérifiées, comme Vosk). Les enregistrements restent chez vous,
dans ~/.cache/mentor/essai.

Mentor actuel : la phrase rejouée exactement comme Mentor l'écoute (écouteur « mentor », écouteur des commandes,
relecture de contrôle). Hybride : sherpa-onnx transcrit librement et repère « Mentor » ; la commande est lue par la
grammaire de Vosk (vos appareils) puis contrôlée sur la transcription de sherpa.
"""

from __future__ import annotations

import array
import hashlib
import os
import sys
import tarfile
import time
import urllib.request
import wave
import zipfile

import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib  # noqa: E402

from .backend import commands, vosk  # noqa: E402

VERSION = "2.0.3"
WHEELS = {
    "x86_64": [
        ("https://files.pythonhosted.org/packages/a7/7b/38944c6f90b39e72975617a81155622791357e0721f1d82affe8b59e0f02/"
         "sherpa_onnx-2.0.3-cp312-cp312-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
         "e45a7d3b1e664b8ef684f86d85ef36e33bda75f3649428151d6fb896a75117d7"),
        ("https://files.pythonhosted.org/packages/44/a8/339ae6e5edd700c0e3a5a5dbfa64136d186bf1c1c795295fab0df2b57bf7/"
         "sherpa_onnx_core-2.0.3-py3-none-manylinux2014_x86_64.whl",
         "3c4e54ed9ac03ef8cc9b7340dc18a1203017bdd0e4ecc9923562560006d881e0"),
    ],
    "aarch64": [
        ("https://files.pythonhosted.org/packages/3c/42/1043dc208f5bf1dd1783d92947da8ae455fd41174748483532b259bc27a7/"
         "sherpa_onnx-2.0.3-cp312-cp312-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
         "f0e84872b49ad8c8b6d85ccc38e0f6e8f2fcc1a204f7c6def1879c7da9018a1a"),
        ("https://files.pythonhosted.org/packages/c0/20/cff1fd963b27df73e7ebb7c40a5640d6932361b9223df6de72dffa637f44/"
         "sherpa_onnx_core-2.0.3-py3-none-manylinux2014_aarch64.whl",
         "6db4c9e70d49ba38f4cd54c121a05bb63b6085b42867216086144e445ac603c1"),
    ],
}
MODEL_NAME = "sherpa-onnx-streaming-zipformer-fr-2023-04-14"
MODEL_URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{MODEL_NAME}.tar.bz2"
MODEL_SHA = "77d4cbd61dcfa55fd2c14efc0ce5c6798be5931c05f35df5bab60c921950bb8c"
MODEL_FILES = {"tokens.txt": "tokens.txt",
               "encoder-epoch-29-avg-9-with-averaged-model.int8.onnx": "encoder.onnx",
               "decoder-epoch-29-avg-9-with-averaged-model.int8.onnx": "decoder.onnx",
               "joiner-epoch-29-avg-9-with-averaged-model.int8.onnx": "joiner.onnx"}
ALIKES = {"mentor", "mentors", "menteur", "menteurs", "mentore", "mentard", "mentons", "m'entends", "m'entend"}
DETERMINERS = {"un", "une", "le", "la", "l'", "ce", "cet", "du", "au", "des", "les", "ces", "aux", "quel", "quelle"}
RECORD_S = 6
RATE = 16000


def cache_dir() -> str:
    return os.path.join(GLib.get_user_cache_dir(), "mentor")


def sherpa_dir() -> str:
    return os.path.join(cache_dir(), "essai-sherpa")


def records_dir() -> str:
    return os.path.join(cache_dir(), "essai")


# ------------------------------------------------------------------ installation (une fois)

def _download(url: str, sha: str, dest: str, label: str):
    req = urllib.request.Request(url, headers={"User-Agent": "Mentor (essai)"})
    h = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            block = r.read(1 << 20)
            if not block:
                break
            f.write(block)
            h.update(block)
            done += len(block)
            if total:
                print(f"\r  {label} : {done * 100 // total} % ({total // 1000000} Mo)", end="", flush=True)
    print()
    if h.hexdigest() != sha:
        os.remove(dest)
        raise SystemExit(f"Empreinte inattendue pour {label} : téléchargement refusé.")


def install():
    root = sherpa_dir()
    py, model = os.path.join(root, "py"), os.path.join(root, "model")
    os.makedirs(root, exist_ok=True)
    if not os.path.isdir(os.path.join(py, "sherpa_onnx")):
        wheels = WHEELS.get(os.uname().machine)
        if not wheels:
            raise SystemExit(f"Processeur {os.uname().machine} : pas de sherpa-onnx pour lui.")
        tmp = py + ".part"
        for url, sha in wheels:
            whl = os.path.join(root, "w.whl")
            _download(url, sha, whl, os.path.basename(url).split("-")[0])
            with zipfile.ZipFile(whl) as z:
                for n in z.namelist():
                    if n.startswith("/") or ".." in n.split("/"):
                        raise SystemExit("Paquet piégé : refusé.")
                z.extractall(tmp)
            os.remove(whl)
        os.replace(tmp, py)
    if not all(os.path.isfile(os.path.join(model, f)) for f in MODEL_FILES.values()):
        print("Modèle français de sherpa-onnx (400 Mo à télécharger, 130 Mo gardés) :")
        arc = os.path.join(root, "model.tar.bz2")
        _download(MODEL_URL, MODEL_SHA, arc, "modèle")
        print("  décompression…")
        os.makedirs(model, exist_ok=True)
        with tarfile.open(arc, "r:bz2") as t:
            for m in t:
                name = os.path.basename(m.name)
                if m.isfile() and name in MODEL_FILES:
                    with t.extractfile(m) as src, open(os.path.join(model, MODEL_FILES[name]), "wb") as dst:
                        dst.write(src.read())
        os.remove(arc)
    sys.path.insert(0, py)


def sherpa_recognizer():
    import sherpa_onnx
    m = os.path.join(sherpa_dir(), "model")
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=f"{m}/tokens.txt", encoder=f"{m}/encoder.onnx", decoder=f"{m}/decoder.onnx",
        joiner=f"{m}/joiner.onnx", num_threads=2, sample_rate=RATE, feature_dim=80)


def sherpa_text(rec, pcm: bytes) -> str:
    s = rec.create_stream()
    s.accept_waveform(RATE, [x / 32768 for x in array.array("h", pcm)])
    s.accept_waveform(RATE, [0.0] * (RATE // 2))
    s.input_finished()
    while rec.is_ready(s):
        rec.decode_stream(s)
    return rec.get_result(s).strip().lower()


# ------------------------------------------------------------------ enregistrement

def record(seconds: float) -> bytes:
    from .backend.audio import Microphone
    from .settings import settings
    out = bytearray()
    loop = GLib.MainLoop()
    mic = Microphone(out.extend, device=settings["microphone"] or "",
                     on_error=lambda msg: (print("Micro :", msg), loop.quit()))
    mic.start()
    GLib.timeout_add(int(seconds * 1000), lambda: (loop.quit(), False)[1])
    loop.run()
    mic.stop()
    return bytes(out)


def save(path: str, pcm: bytes):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)


def load(path: str) -> bytes:
    with wave.open(path) as w:
        return w.readframes(w.getnframes())


def prompts(cat) -> list[str]:
    """Des phrases faites avec VOS appareils (comme les exemples de la fenêtre), et deux sans « Mentor »."""
    from .backend import french
    name = lambda n: french.article(n) or n.lower()          # « la cuisine », « le chevet »
    out = []
    lights = [d for d in cat.devices if d.tab == "lights" and d.kind == "device"][:3]
    for d in lights:
        out += [f"Mentor, allume {name(d.name)}", f"Mentor, éteins {name(d.name)}"]
    others = [d for d in cat.devices if d.tab in ("switches", "plugs") and "/" not in d.name][:2]
    out += [f"Mentor, allume {name(d.name)}" for d in others]
    if cat.climates:
        out.append(f"Mentor, quelle température dans {name(cat.climates[0].name)}")
    out += ["(phrase de conversation, SANS dire « Mentor » : ce que vous voulez)",
            "(une autre phrase de conversation, avec « maintenant » ou « mon tort » dedans)"]
    return out[:12]


# ------------------------------------------------------------------ comparaison

def _key(c) -> str:
    if c.action == "question":
        return f"question ({c.target})"
    what = c.label or c.target
    if c.action in ("power", "outlet"):
        return f"{'allumer' if c.on else 'éteindre'} « {what} »"
    if c.action == "brightness":
        return f"« {what} » à {c.value} %"
    if c.action == "rooms":
        return f"aspirateur : {', '.join(c.names)}"
    return f"{c.action} « {what} » {' '.join(c.names or [])}".strip()


def as_mentor(lis, events, pcm: bytes, cat) -> str:
    events.clear()
    data = bytes(RATE) + pcm + bytes(RATE * 5)
    for i in range(0, len(data), 3200):
        lis.feed(data[i:i + 3200])
    lis.flush()
    time.sleep(0.5)
    lis._awake_until = 0.0
    heard, out = None, []
    for kind, d in events:
        if kind == "verify":
            heard = d
        elif kind == "command":
            try:
                c = commands.parse_first(d, cat)
            except commands.NotUnderstood as e:
                out.append(f"pas compris ({e.code})")
                continue
            if not commands.confirmed(c, heard or [], cat):
                out.append(f"refusé : « {d} » pas confirmé")
                continue
            out.append(_key(c))
        elif kind == "wake":
            out.append("« Mentor » seul")
    return " ; ".join(out) or "rien"


def as_hybrid(srec, vmodel, grammar, pcm: bytes, cat) -> tuple[str, str]:
    text = sherpa_text(srec, bytes(RATE) + pcm + bytes(RATE))
    words = text.replace("-", " ").split()
    for i, w in enumerate(words):
        if w in ALIKES and not (i and words[i - 1] in DETERMINERS):
            rec = vmodel.recognizer(grammar)
            found = []
            data = bytes(RATE) + pcm + bytes(RATE * 3)
            for k in range(0, len(data), 3200):
                if rec.accept(data[k:k + 3200]):
                    found += rec.result()[1]
            found += rec.final()[1]
            rec.free()
            said = [x[0] for x in found]
            after = said[said.index(commands.WAKE) + 1:] if commands.WAKE in said else said
            after = [x for x in after if x not in ("[unk]", commands.WAKE)]
            try:
                c = commands.parse_first(" ".join(after), cat)
            except commands.NotUnderstood as e:
                return text, f"pas compris ({e.code})"
            if not commands.confirmed(c, words[i + 1:], cat):
                return text, f"refusé : « {' '.join(after)} » pas confirmé"
            return text, _key(c)
    return text, "rien"


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    vosk.numeric_c()
    if not vosk.installed():
        print("Vosk n'est pas installé (ouvrir Mentor : « Télécharger et installer »).")
        return 1
    install()
    from .probe import describe
    lexicon = vosk.model_words(vosk.model_path())
    cat = commands.Catalog.from_describe(describe(), lexicon)
    grammar = sorted(set(commands.grammar(cat)) | {commands.WAKE})
    os.makedirs(records_dir(), exist_ok=True)
    files = sorted(f for f in os.listdir(records_dir()) if f.endswith(".wav"))
    if "--rejouer" not in argv or not files:
        for f in files:
            os.remove(os.path.join(records_dir(), f))
        files = []
        lines = prompts(cat)
        print(f"\n{len(lines)} phrases à dire, {RECORD_S} s chacune. Fermez Mentor avant (il écouterait aussi).")
        print("Télé allumée pour la moitié, éteinte pour l'autre, c'est l'idéal. Notez lesquelles.\n")
        for n, line in enumerate(lines, 1):
            input(f"{n:2}. Dites : {line}\n    [Entrée] pour enregistrer… ")
            print("    🎙  parlez")
            pcm = record(RECORD_S)
            name = f"{n:02d}.wav"
            save(os.path.join(records_dir(), name), pcm)
            with open(os.path.join(records_dir(), f"{n:02d}.txt"), "w", encoding="utf-8") as fh:
                fh.write(line)
            files.append(name)
    print("\nComparaison (aucun appareil n'est commandé)…\n")
    from .backend.listener import Listener
    events: list = []
    lis = Listener(vosk.model_path(), lambda k, d: events.append((k, d)))
    lis.set_grammar(commands.grammar(cat))
    lis.start()
    end = time.monotonic() + 30
    while (not lis.ready or lis._cmd is None) and time.monotonic() < end:
        time.sleep(0.05)
    vmodel = vosk.Vosk().model(vosk.model_path())
    srec = sherpa_recognizer()
    for f in files:
        pcm = load(os.path.join(records_dir(), f))
        txt = os.path.join(records_dir(), f.replace(".wav", ".txt"))
        said = open(txt, encoding="utf-8").read() if os.path.isfile(txt) else "?"
        a = as_mentor(lis, events, pcm, cat)
        text, b = as_hybrid(srec, vmodel, grammar, pcm, cat)
        print(f"{f[:2]}. {said}")
        print(f"    Mentor actuel : {a}")
        print(f"    Hybride       : {b}")
        print(f"    (sherpa a transcrit : « {text or '—'} »)\n")
    lis.stop()
    vmodel.free()
    print("Copiez-moi tout ce qui précède. Les enregistrements sont dans", records_dir())
    return 0


if __name__ == "__main__":
    sys.exit(main())
