"""Faux Piper (tests) : même usage que le vrai avec `--output_dir` — une ligne de texte lue → un .wav écrit dans ce
dossier (0,3 s de silence, 22 050 Hz comme siwis), son chemin écrit sur la sortie. Le texte reçu est noté dans
`FAKE_PIPER_LOG` s'il est donné."""

import os
import sys
import time
import wave

args = sys.argv[1:]
out = args[args.index("--output_dir") + 1]
log = os.environ.get("FAKE_PIPER_LOG")
for line in sys.stdin:
    text = line.rstrip("\n")
    if log:
        with open(log, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    if "bloque" in text:                  # Piper figé
        time.sleep(60)
    path = os.path.join(out, f"{time.monotonic_ns()}.wav")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(22050)
        w.writeframes(b"\0\0" * 6615)
    print(path, flush=True)
