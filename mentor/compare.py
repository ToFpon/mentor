"""Essai chez soi : Mentor avec Vosk seul contre l'ÉCOUTE AMÉLIORÉE (sherpa-onnx + Kroko), sur VOTRE voix, avec
VOTRE micro (c'est ainsi que Tof a tranché, voir CLAUDE.md).

    python3 -m mentor.compare            # enregistre une dizaine de phrases, puis compare
    python3 -m mentor.compare --rejouer  # compare de nouveau les phrases déjà enregistrées

Outil de diagnostic : aucun appareil n'est commandé. L'écoute améliorée est installée si besoin (comme depuis les
Préférences). Les enregistrements restent chez vous, dans ~/.cache/mentor/essai. Chaque phrase est rejouée aux deux
vrais écouteurs de Mentor, exactement comme le micro les nourrit.
"""

from __future__ import annotations

import os
import sys
import time
import wave

import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib  # noqa: E402

from .backend import commands, vosk  # noqa: E402

RECORD_S = 6
RATE = 16000


def records_dir() -> str:
    return os.path.join(GLib.get_user_cache_dir(), "mentor", "essai")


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
    from .backend import french, wakeword
    w = wakeword.name()
    name = lambda n: french.article(n) or n.lower()          # « la cuisine », « le chevet »
    out = []
    lights = [d for d in cat.devices if d.tab == "lights" and d.kind == "device"][:3]
    for d in lights:
        out += [f"{w}, allume {name(d.name)}", f"{w}, éteins {name(d.name)}"]
    others = [d for d in cat.devices if d.tab in ("switches", "plugs") and "/" not in d.name][:2]
    out += [f"{w}, allume {name(d.name)}" for d in others]
    if cat.climates:
        out.append(f"{w}, quelle température dans {name(cat.climates[0].name)}")
    out += [f"(phrase de conversation, SANS dire « {w} » : ce que vous voulez)",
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


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    vosk.numeric_c()
    from .backend import wakeword
    from .settings import settings
    wakeword.set_word(settings["wake_word"])         # le mot choisi dans les Préférences
    if not vosk.installed():
        print("Vosk n'est pas installé (ouvrir Mentor : « Télécharger et installer »).")
        return 1
    from .backend import sherpa
    if not sherpa.installed():
        print(f"Installation de l'écoute améliorée ({sherpa.SIZE_MB} Mo, empreintes vérifiées)…")
        sherpa.install(log=print)
    from .probe import describe
    lexicon = vosk.model_words(vosk.model_path())
    cat = commands.Catalog.from_describe(describe(), lexicon)
    os.makedirs(records_dir(), exist_ok=True)
    files = sorted(f for f in os.listdir(records_dir()) if f.endswith(".wav"))
    if "--rejouer" not in argv or not files:
        for f in os.listdir(records_dir()):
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
    results = {}
    for use in (False, True):
        events: list = []
        lis = Listener(vosk.model_path(), lambda k, d, ev=events: ev.append((k, d)), sherpa=use)
        lis.set_grammar(commands.grammar(cat))
        lis.start()
        end = time.monotonic() + 30
        while (not lis.ready or lis._cmd is None) and time.monotonic() < end:
            time.sleep(0.05)
        for f in files:
            results[(use, f)] = as_mentor(lis, events, load(os.path.join(records_dir(), f)), cat)
        lis.stop()
    for f in files:
        txt = os.path.join(records_dir(), f.replace(".wav", ".txt"))
        said = open(txt, encoding="utf-8").read() if os.path.isfile(txt) else "?"
        print(f"{f[:2]}. {said}")
        print(f"    Vosk seul         : {results[(False, f)]}")
        print(f"    Écoute améliorée  : {results[(True, f)]}\n")
    print("Copiez-moi tout ce qui précède. Les enregistrements sont dans", records_dir())
    return 0


if __name__ == "__main__":
    sys.exit(main())
