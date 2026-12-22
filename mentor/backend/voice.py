"""Réponse à voix haute (demande de Tof) : Piper (rhasspy/piper, MIT, synthèse neuronale hors ligne) avec la voix
française « siwis » (fr_FR-siwis-medium, choix de Tof ; données SIWIS sous licence CC-BY 4.0). Pas dans apt : comme
Vosk, Mentor télécharge le programme officiel et la voix dans ~/.local/share/mentor, empreintes SHA-256 FIGÉES ici.
Tant que Piper n'est pas installé : espeak-ng s'il est là (voix robotique), sinon rien.

Piper reste lancé (`--output_dir`) : une ligne de texte écrite → le chemin d'un .wav rendu sur sa sortie (0,2 s
pour une phrase courte, sans recharger la voix). Lecture par GStreamer (playbin, volume réglable). L'application est
prévenue au début et à la fin de chaque phrase : elle coupe l'écoute pendant ce temps (Mentor ne doit pas s'entendre).
"""

from __future__ import annotations

import os
import re
import select
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
from typing import Callable, Optional

import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst  # noqa: E402

from . import vosk  # noqa: E402  (dossier de données, architecture)

PIPER_VERSION = "2023.11.14-2"
PIPER_URL = f"https://github.com/rhasspy/piper/releases/download/{PIPER_VERSION}/"
PIPERS = {
    "x86_64": ("piper_linux_x86_64.tar.gz", "a50cb45f355b7af1f6d758c1b360717877ba0a398cc8cbe6d2a7a3a26e225992"),
    "aarch64": ("piper_linux_aarch64.tar.gz", "fea0fd2d87c54dbc7078d0f878289f404bd4d6eea6e7444a77835d1537ab88eb"),
}
VOICE = "fr_FR-siwis-medium"
VOICE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/fr/fr_FR/siwis/medium/"
VOICE_FILES = {
    VOICE + ".onnx": "641d1ab097da2b81128c076810edb052b385decc8be3381814802a64a73baf99",
    VOICE + ".onnx.json": "39479916c2db192b5ac9764daddd0c744d83e023ad890c6976c0633ae4df8959",
}
VOICE_MB = 89                       # programme + voix, pour le bouton « Installer »
AFTER_S = 0.35                      # écoute rouverte un peu après la fin (écho de la pièce)
# Silence posé AVANT chaque phrase : vu chez Tof, « Salle de bain allumé » entendu « de bain allumé » — la sortie
# son (PipeWire, et plus encore un casque Bluetooth) se réveille au début de la lecture et en mange le début.
LEAD_S = 1.0                        # 0,6 s : encore « un peu coupé, limite » chez Tof
LEAD_COLD_S = 1.4                   # première phrase après un silence : la sortie dort plus profondément
COLD_AFTER_S = 20
# l'écoute est coupée tant que Mentor parle : une voix qui ne finit jamais (Piper bloqué, sortie son figée) le
# rendait SOURD jusqu'au redémarrage
RENDER_S = 20                       # fabrication d'une phrase, au plus
PLAY_EXTRA_S = 5                    # lecture : durée du son + ça, au plus


def piper_dir() -> str:
    return os.path.join(vosk.data_dir(), "piper")


def piper_path() -> str:
    return os.environ.get("MENTOR_PIPER") or os.path.join(piper_dir(), "piper")


def voice_path() -> str:
    return os.environ.get("MENTOR_PIPER_VOICE") or os.path.join(vosk.data_dir(), "voices", VOICE, VOICE + ".onnx")


def installed() -> bool:
    return os.access(piper_path(), os.X_OK) and os.path.isfile(voice_path())


def supported() -> bool:
    return vosk.arch() in PIPERS


def espeak() -> Optional[str]:
    return shutil.which("espeak-ng")


def available() -> bool:
    """Une voix est possible : Piper installé, ou espeak-ng en attendant."""
    return installed() or espeak() is not None


# ------------------------------------------------------------------ installation

def _extract_tar(path: str, into: str):
    with tarfile.open(path) as t:
        for m in t.getmembers():
            if m.name.startswith("/") or ".." in m.name.split("/"):
                from .installer import InstallError
                raise InstallError(f"bad path: {m.name}")
        t.extractall(into, filter="data")


def install(log=lambda s: None, progress=lambda f: None, cancel: Optional[threading.Event] = None):
    """Programme et voix, vérifiés puis mis en place d'un coup (comme `installer.install` pour Vosk)."""
    from .installer import InstallError, _download, _swap
    cancel = cancel or threading.Event()
    if not supported():
        raise InstallError("arch")
    tname, tsha = PIPERS[vosk.arch()]
    base = os.environ.get("MENTOR_DOWNLOAD_BASE")
    root = vosk.data_dir()
    os.makedirs(root, exist_ok=True)
    work = tempfile.mkdtemp(prefix=".install-voice-", dir=root)
    try:
        _download((base or PIPER_URL) + tname, os.path.join(work, "piper.tar.gz"), tsha, log, progress, (0.0, 0.3),
                  cancel)
        vdir = os.path.join(work, "voice")
        os.makedirs(vdir)
        parts = [(0.3, 0.98), (0.98, 0.99)]
        for (name, sha), part in zip(VOICE_FILES.items(), parts):
            _download((base or VOICE_URL) + name, os.path.join(vdir, name), sha, log, progress, part, cancel)
        log("Décompression…")
        _extract_tar(os.path.join(work, "piper.tar.gz"), os.path.join(work, "x"))
        exe = os.path.join(work, "x", "piper", "piper")
        if not os.path.isfile(exe):
            raise InstallError("content")
        os.chmod(exe, 0o755)
        _swap(os.path.join(work, "x", "piper"), piper_dir())
        _swap(vdir, os.path.join(root, "voices", VOICE))
        progress(1.0)
        log(f"→ {piper_dir()}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def remove():
    shutil.rmtree(piper_dir(), ignore_errors=True)
    shutil.rmtree(os.path.join(vosk.data_dir(), "voices"), ignore_errors=True)


# ------------------------------------------------------------------ texte

def spoken(text: str) -> str:
    """Texte des messages (« « Chevet » à 50 % ») rendu prononçable : sans guillemets ni coches, « pour cent »."""
    t = re.sub(r"[«»\"“”„✓✗]", " ", text)
    t = re.sub(r"\s*%", " pour cent", t)
    t = t.replace("…", ".").replace("\n", ". ")
    t = re.sub(r"\s+", " ", t).strip(" .,;:")
    return t if t.endswith(("?", "!")) else t + "."            # « Peux-tu répéter ? » sans point de plus


# ------------------------------------------------------------------ voix

def pad_wav(path: str, lead_s: float = LEAD_S):
    """Ajoute `lead_s` secondes de silence au début du .wav (même format), réécrit sur place."""
    import wave
    with wave.open(path, "rb") as r:
        params = r.getparams()
        frames = r.readframes(r.getnframes())
    silence = b"\0" * (int(params.framerate * lead_s) * params.sampwidth * params.nchannels)
    with wave.open(path, "wb") as w:
        w.setparams(params)
        w.writeframes(silence + frames)


def wav_s(path: str) -> float:
    """Durée d'un .wav, en secondes."""
    import wave
    try:
        with wave.open(path, "rb") as r:
            return r.getnframes() / (r.getframerate() or 1)
    except (OSError, EOFError, wave.Error):
        return 0.0


def _end(p: Optional[subprocess.Popen]):
    """Piper arrêté pour de bon : processus attendu, tuyaux fermés."""
    if p is None:
        return
    if p.poll() is None:
        p.kill()
    try:
        p.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    for f in (p.stdin, p.stdout):
        try:
            if f is not None:
                f.close()
        except OSError:
            pass


class Speaker:
    """Dit des phrases, une à la fois. `on_speaking(vrai / faux)` dans la boucle GLib (écoute coupée / rouverte)."""

    def __init__(self, on_speaking: Callable[[bool], None] = lambda b: None):
        self.on_speaking = on_speaking
        self.volume = 0.8
        self._queue: list[str] = []
        self._busy = False
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._tmp = tempfile.mkdtemp(prefix="mentor-voice-")
        self._player = None
        self._after_id = 0
        self.spoken: list[str] = []                     # dernières phrases (tests, diagnostic)
        self.engine = ""                                 # « piper » ou « espeak-ng » : dernière voix utilisée
        self._last_end = 0.0                             # fin de la dernière phrase (monotone ; 0 = jamais)

    @property
    def speaking(self) -> bool:
        return self._busy

    def say(self, text: str):
        text = spoken(text)
        if not text.strip(" ."):
            return
        self._queue.append(text)
        if not self._busy:
            self._next()

    def stop(self):
        self._queue.clear()
        if self._player is not None:
            self._player.set_state(Gst.State.NULL)
            self._player = None
        p = self._proc
        if p is not None and p.poll() is None:
            p.kill()                                     # avant le verrou : le fil attend peut-être sa réponse
        with self._lock:
            _end(self._proc)
            self._proc = None
        shutil.rmtree(self._tmp, ignore_errors=True)     # refait au besoin (`_render`)
        if self._busy:
            self._busy = False
            self.on_speaking(False)

    # --- fabrication (fil) puis lecture (boucle GLib)
    def _next(self):
        if not self._queue:
            self._busy = False
            if self._after_id:
                GLib.source_remove(self._after_id)
            self._after_id = GLib.timeout_add(int(AFTER_S * 1000), self._after)
            return
        if self._after_id:
            GLib.source_remove(self._after_id)
            self._after_id = 0
        if not self._busy:
            self._busy = True
            self.on_speaking(True)
        text = self._queue.pop(0)
        threading.Thread(target=self._render, args=(text,), daemon=True).start()

    def _after(self):
        self._after_id = 0
        if not self._busy:
            self.on_speaking(False)
        return False

    def _render(self, text: str):
        path, engine = None, ""
        try:
            with self._lock:
                if not os.path.isdir(self._tmp):         # /tmp nettoyé sous une session longue
                    self._tmp = tempfile.mkdtemp(prefix="mentor-voice-")
                    _end(self._proc)
                    self._proc = None
            if installed():
                path, engine = self._piper(text), "piper"
            if path is None and espeak():
                path, engine = self._espeak(text), "espeak-ng"
            if path is not None:
                cold = not self._last_end or time.monotonic() - self._last_end > COLD_AFTER_S
                pad_wav(path, LEAD_COLD_S if cold else LEAD_S)
        except Exception:                                # noqa: BLE001 — une voix qui échoue ne bloque rien
            path = None
        GLib.idle_add(lambda: (self._play(text, path, engine), False)[1])

    def _piper(self, text: str) -> Optional[str]:
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                _end(self._proc)
                self._proc = subprocess.Popen(
                    [piper_path(), "--model", voice_path(), "--output_dir", self._tmp, "--quiet"],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
            p = self._proc
            try:
                p.stdin.write(text + "\n")
                p.stdin.flush()
                line = p.stdout.readline().strip() if select.select([p.stdout], [], [], RENDER_S)[0] else ""
            except (OSError, ValueError):
                line = ""
            if not line or not os.path.isfile(line):
                _end(p)
                self._proc = None
                return None
            return line

    def _espeak(self, text: str) -> Optional[str]:
        fd, path = tempfile.mkstemp(suffix=".wav", dir=self._tmp)
        os.close(fd)
        r = subprocess.run([espeak(), "-v", "fr", "-s", "160", "-w", path, text], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=20)
        return path if r.returncode == 0 and os.path.getsize(path) > 44 else None

    def _play(self, text: str, path: Optional[str], engine: str):
        if path is None:
            self._next()
            return
        self.spoken.append(text)
        del self.spoken[:-20]
        self.engine = engine
        if not Gst.is_initialized():
            Gst.init(None)
        p = Gst.ElementFactory.make("playbin", None)
        if p is None:
            self._next()
            return
        sink = os.environ.get("MENTOR_VOICE_SINK")
        if sink:
            p.set_property("audio-sink", Gst.parse_bin_from_description(sink, True))
        p.set_property("uri", Gst.filename_to_uri(path))
        p.set_property("volume", max(0.0, min(1.0, self.volume)))
        bus = p.get_bus()
        bus.add_signal_watch()
        guard = [0]

        def late():
            guard[0] = 0
            done()
            return False

        def done(*_):
            if guard[0]:
                GLib.source_remove(guard[0])
                guard[0] = 0
            bus.remove_signal_watch()
            p.set_state(Gst.State.NULL)
            try:
                os.unlink(path)
            except OSError:
                pass
            self._last_end = time.monotonic()
            if self._player is p:
                self._player = None
                self._next()
        bus.connect("message::eos", done)
        bus.connect("message::error", done)
        self._player = p
        guard[0] = GLib.timeout_add(int((wav_s(path) + PLAY_EXTRA_S) * 1000), late)
        p.set_state(Gst.State.PLAYING)
