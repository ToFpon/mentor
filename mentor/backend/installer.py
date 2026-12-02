"""Installer Vosk et le modèle français dans ~/.local/share/mentor (sans GTK, testé contre un faux serveur).

Fichiers officiels (github.com/alphacep/vosk-api, alphacephei.com/vosk/models) dont l'empreinte SHA-256 est
FIGÉE dans `vosk.py` : un fichier différent est refusé, rien n'est installé. Téléchargé dans un dossier caché à côté,
décompressé, vérifié, puis mis en place d'un coup (`os.replace`) : jamais de moitié d'installation.
`MENTOR_DOWNLOAD_BASE` (tests) : une seule adresse pour les deux fichiers.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
import threading
import urllib.request
import zipfile
from typing import Callable, Optional

from .. import VERSION
from . import vosk

Log = Callable[[str], None]
Progress = Callable[[float], None]


class InstallError(Exception):
    pass


def _download(url: str, dest: str, sha: str, log: Log, progress: Progress, part: tuple, cancel: threading.Event):
    log(f"GET {url}")
    req = urllib.request.Request(url, headers={"User-Agent": f"Mentor/{VERSION}"})
    h = hashlib.sha256()
    done = 0
    try:
        with urllib.request.urlopen(req, timeout=30) as r, open(dest, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            while True:
                if cancel.is_set():
                    raise InstallError("cancelled")
                block = r.read(1 << 16)
                if not block:
                    break
                f.write(block)
                h.update(block)
                done += len(block)
                if total:
                    progress(part[0] + (part[1] - part[0]) * done / total)
    except OSError as e:
        raise InstallError(f"{url} : {e}") from None
    got = h.hexdigest()
    log(f"  {done / 1e6:.1f} Mo, SHA-256 {got}")
    if got != sha:
        log(f"  attendue  {sha}")
        raise InstallError("checksum")


def _extract(zpath: str, into: str):
    with zipfile.ZipFile(zpath) as z:
        for m in z.infolist():
            name = m.filename
            if name.startswith("/") or ".." in name.split("/"):
                raise InstallError(f"bad path: {name}")
        z.extractall(into)


def _swap(src: str, dest: str):
    """Met `src` à la place de `dest` (ancienne version retirée après)."""
    old = None
    if os.path.exists(dest):
        old = dest + ".old"
        shutil.rmtree(old, ignore_errors=True)
        os.replace(dest, old)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    os.replace(src, dest)
    if old:
        shutil.rmtree(old, ignore_errors=True)


def install(lang: str = "fr", log: Log = lambda s: None, progress: Progress = lambda f: None,
            cancel: Optional[threading.Event] = None):
    cancel = cancel or threading.Event()
    if not vosk.supported():
        raise InstallError("arch")
    zname, lsha = vosk.LIBS[vosk.arch()]
    mname, msha, _size = vosk.MODELS[lang]
    base = os.environ.get("MENTOR_DOWNLOAD_BASE")
    lib_url = (base or vosk.LIB_URL) + zname
    model_url = (base or vosk.MODEL_URL) + mname + ".zip"
    root = vosk.data_dir()
    os.makedirs(root, exist_ok=True)
    work = tempfile.mkdtemp(prefix=".install-", dir=root)
    try:
        _download(lib_url, os.path.join(work, "lib.zip"), lsha, log, progress, (0.0, 0.15), cancel)
        _download(model_url, os.path.join(work, "model.zip"), msha, log, progress, (0.15, 0.95), cancel)
        log("Décompression…")
        _extract(os.path.join(work, "lib.zip"), os.path.join(work, "lib"))
        _extract(os.path.join(work, "model.zip"), os.path.join(work, "model"))
        so = next((os.path.join(d, f) for d, _s, files in os.walk(os.path.join(work, "lib")) for f in files
                   if f == "libvosk.so"), None)
        mdir = os.path.join(work, "model", mname)
        if so is None or not os.path.isfile(os.path.join(mdir, "am", "final.mdl")):
            raise InstallError("content")
        vosk.tune_model(mdir)
        libdir = os.path.join(work, "vosk")
        os.makedirs(libdir)
        os.replace(so, os.path.join(libdir, "libvosk.so"))
        _swap(libdir, os.path.dirname(os.path.join(root, "vosk", "libvosk.so")))
        _swap(mdir, os.path.join(root, "models", mname))
        progress(1.0)
        log(f"→ {root}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def remove():
    shutil.rmtree(vosk.data_dir(), ignore_errors=True)
