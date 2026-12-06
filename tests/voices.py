"""Phrases d'essai dites par une VRAIE voix de synthèse : Piper + « siwis » (installés par Mentor dans
~/.local/share/mentor). Depuis la vérification du mot « Mentor » (relu par un décodeur libre, en début de phrase),
la voix robotique d'espeak-ng ne suffit plus : son « Mentor » se relit « hum », précédé d'un clic pris pour un mot."""

import os
import subprocess

REAL_DATA = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "mentor")
PIPER = os.path.join(REAL_DATA, "piper", "piper")
VOICE = os.path.join(REAL_DATA, "voices", "fr_FR-siwis-medium", "fr_FR-siwis-medium.onnx")


def available() -> bool:
    return os.access(PIPER, os.X_OK) and os.path.isfile(VOICE)


def say_wav(text: str, wav: str):
    # bruit de la synthèse à 0 : la même phrase donne toujours le même son (sinon tests au hasard)
    subprocess.run([PIPER, "--model", VOICE, "--output_file", wav, "--quiet", "--noise_scale", "0", "--noise_w", "0"], input=text, text=True, check=True,
                   capture_output=True)
