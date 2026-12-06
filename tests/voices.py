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


TV_LINES = ["Bonsoir et bienvenue dans votre journal de vingt heures", "Le gouvernement a annoncé ce matin une série de mesures",
            "Place maintenant à la météo de demain", "Il fera beau sur la moitié sud du pays",
            "Le match de ce soir oppose Marseille à Lyon", "Mais revenons à notre invité de ce soir",
            "Monsieur le ministre, merci d'être avec nous", "On se retrouve tout de suite après la publicité",
            "Et maintenant, place au cinéma avec le film de la semaine", "Dans la cuisine du chef, un plat de saison"]


def tv(path_dir: str) -> bytes:
    """Une « télé » : un présentateur (espeak-ng, voix d'homme, autre que celle des commandes) qui ne se tait jamais,
    en PCM 16 kHz mono (≈ 30 s)."""
    import array
    out = b""
    wav = os.path.join(path_dir, "tv.wav")
    for line in TV_LINES:
        subprocess.run(["espeak-ng", "-v", "fr+m3", "-s", "170", "-w", wav, line], check=True)
        out += _pcm16k(wav) + bytes(3200)
    return array.array("h", out).tobytes()


def _pcm16k(wav: str) -> bytes:
    raw = wav + ".raw"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", wav, "-ar", "16000", "-ac", "1", "-f", "s16le", raw],
                   check=True)
    with open(raw, "rb") as f:
        return f.read()


def mix(voice: bytes, background: bytes, db: float, lead_s: float = 2.0, tail_s: float = 3.0) -> bytes:
    """La voix posée sur le fond (le fond continue avant et après), fond à `db` décibels sous la voix (efficaces)."""
    import array
    import math
    v = array.array("h", voice)
    lead, n = int(16000 * lead_s), len(v) + int(16000 * (lead_s + tail_s))
    bg = array.array("h", (background * (n // max(1, len(background) // 2) + 2))[:n * 2])
    rms = lambda a: math.sqrt(sum(x * x for x in a) / max(1, len(a))) or 1.0
    g = rms(v) * 10 ** (db / 20) / rms(bg)
    out = array.array("h", (max(-32767, min(32767, int(bg[i] * g + (v[i - lead] if lead <= i < lead + len(v) else 0))))
                            for i in range(n)))
    return out.tobytes()
