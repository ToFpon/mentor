"""Diagnostic en ligne de commande (comme sirene.probe) : rejoue une phrase enregistrée à Vosk.

    python3 -m mentor.probe [FICHIER.wav]

Par défaut, la dernière phrase enregistrée par `MENTOR_DEBUG=1 python3 -m mentor`
(~/.cache/mentor/derniere-phrase.wav). Trois essais : la grammaire faite avec VOS appareils (lus dans Euryclée),
une grammaire minimale, et Vosk sans grammaire. La grammaire est écrite dans ~/.cache/mentor/grammaire.txt.
"""

from __future__ import annotations

import json
import os
import sys
import wave

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst  # noqa: E402

from .backend import commands, vosk  # noqa: E402
from .backend.euryclee import IFACE, NAME, PATH  # noqa: E402
from .backend.listener import debug_wav  # noqa: E402


def read_pcm(path: str) -> bytes:
    """PCM 16 bits mono 16 kHz (converti par GStreamer s'il le faut)."""
    try:
        with wave.open(path) as w:
            if (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16000):
                return w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        pass
    Gst.init(None)
    p = Gst.parse_launch(f'filesrc location="{path}" ! decodebin ! audioconvert ! audioresample ! '
                         "audio/x-raw,format=S16LE,channels=1,rate=16000 ! appsink name=s sync=false")
    sink = p.get_by_name("s")
    p.set_state(Gst.State.PLAYING)
    out = b""
    while True:
        sample = sink.emit("pull-sample")
        if sample is None:
            break
        buf = sample.get_buffer()
        out += buf.extract_dup(0, buf.get_size())
    p.set_state(Gst.State.NULL)
    return out


def describe() -> dict:
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync(NAME, PATH, IFACE, "Describe", None, GLib.VariantType("(s)"),
                            Gio.DBusCallFlags.NONE, 5000, None)
        return json.loads(res.unpack()[0])
    except (GLib.Error, ValueError) as e:
        print(f"Euryclée injoignable ({e}) : grammaire sans vos appareils")
        return {}


def run(model, phrases, pcm: bytes, label: str):
    rec = model.recognizer(phrases)
    out = []
    for i in range(0, len(pcm), 3200):
        if rec.accept(pcm[i:i + 3200]):
            out.append(rec.result())
    out.append(rec.final())
    rec.free()
    said = [" ".join(f"{w}({c:.2f})" for w, c, *_t in words) or text or "—" for text, words in out if text or words]
    print(f"{label:<28} {' | '.join(said) or '— (rien)'}")


def as_mentor(phrases, pcm: bytes, cat) -> str:
    """La phrase rejouée exactement comme Mentor l'écoute : écouteur « mentor » + écouteur des commandes."""
    import time
    from .backend.listener import Listener
    events = []
    lis = Listener(vosk.model_path(), lambda k, d: events.append((k, d)))
    lis.set_grammar(phrases)
    lis.start()
    end = time.monotonic() + 30
    while not lis.ready and time.monotonic() < end:
        time.sleep(0.05)
    while lis._cmd is None and time.monotonic() < end:     # grammaire prête
        time.sleep(0.05)
    data = pcm + bytes(80000)                                # 2,5 s : Vosk attend jusqu'à 1,5 s de silence
    for i in range(0, len(data), 3200):
        lis.feed(data[i:i + 3200])
    lis.flush()
    time.sleep(2.0)                                          # délai de l'écouteur 2
    lis.stop()
    out = []
    for kind, d in events:
        if kind == "heard":
            out.append(f"entendu « {d[0]} »" + (f" (mentor {d[1]:.2f})" if d[1] is not None else ""))
        elif kind == "command":
            try:
                c = commands.parse(d, cat)
                out.append(f"→ {c.action} {c.label or c.target} {c.names or ''}".rstrip())
            except commands.NotUnderstood as e:
                out.append(f"→ pas compris ({e.code})")
        elif kind == "wake":
            out.append("→ « Mentor » seul : attend la commande")
    return " ; ".join(out) or "— (rien : « mentor » pas entendu)"


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    path = argv[0] if argv else debug_wav()
    if not os.path.isfile(path):
        print(f"Pas de fichier {path} : lancer d'abord « MENTOR_DEBUG=1 python3 -m mentor » et parler.")
        return 1
    if not vosk.installed():
        print("Vosk n'est pas installé (ouvrir Mentor : « Télécharger et installer »).")
        return 1
    from .backend import wakeword
    from .settings import settings
    wakeword.set_word(settings["wake_word"])
    pcm = read_pcm(path)
    print(f"Fichier : {path} — {len(pcm) / 32000:.1f} s")
    lexicon = vosk.model_words(vosk.model_path())
    cat = commands.Catalog.from_describe(describe(), lexicon)
    phrases = commands.grammar(cat)
    out = os.path.join(os.path.dirname(debug_wav()), "grammaire.txt")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(phrases) + "\n")
    print(f"Appareils : {len(cat.devices)}, pièces : {len(cat.rooms)}, scènes : {len(cat.scenes)} ; "
          f"grammaire : {len(phrases)} morceaux → {out}")
    hard = commands.unhearable(cat, lexicon)
    if hard:
        print("Noms inaudibles :", ", ".join(f"{n} ({' '.join(m)})" for n, m in hard))
    print(f"{'0. comme Mentor :':<28} {as_mentor(phrases, pcm, cat)}")
    model = vosk.Vosk().model(vosk.model_path())
    run(model, phrases, pcm, "1. vos appareils :")
    run(model, [commands.WAKE, "allume", "éteins", "le", "la", "les", "lumières", "toutes"], pcm, "2. grammaire minimale :")
    run(model, None, pcm, "3. sans grammaire :")
    model.free()
    return 0


if __name__ == "__main__":
    sys.exit(main())
