"""Écoute améliorée (Tof, décembre 2026 : « Vosk a ses limites ») : sherpa-onnx (k2-fsa, Apache-2.0) avec le modèle
français Kroko (Banafo, communauté, CC-BY-SA : crédit dans À propos, README, debian/copyright), en écoute continue.

Pas dans apt : comme Vosk et Piper, Mentor télécharge les deux paquets Python officiels (PyPI, décompressés sans pip)
et le modèle (Hugging Face, révision figée) dans ~/.local/share/mentor/sherpa, empreintes SHA-256 FIGÉES ici.

Pourquoi (mesuré, voir CLAUDE.md « ÉCOUTE AMÉLIORÉE ») : sur les enregistrements de Tof (voix cassée, soufflée,
graves) et sous une télé, sherpa entend « Mentor » et les noms bien mieux que le petit modèle de Vosk ; seul, il écrit
mal les verbes courts et les noms en code (« éteins » → « étant », « SM2 » → « infemme deux » avec le modèle de 2023).
D'où l'HYBRIDE de `listener.py` : sherpa repère « Mentor » et relit la phrase (contrôle), la grammaire de Vosk lit la
commande.
"""

from __future__ import annotations

import array
import os
import shutil
import sys
import tempfile
import threading
import zipfile
from typing import Optional

from . import vosk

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
MODEL = "kroko-fr-2025-08-06"
MODEL_URL = ("https://huggingface.co/csukuangfj/sherpa-onnx-streaming-zipformer-fr-kroko-2025-08-06/resolve/"
             "08b84b7b7cf519be9817e9c16919d96a7a8bad91/")
MODEL_FILES = {
    "encoder.onnx": "e02facae1daf6f1f13da67ea3ace7c722516d0868d1768d78c0580bc22cc0c5b",
    "decoder.onnx": "6aed547570e3ab5afc05429a017cedd3a056c16df3baa5703f02461cefa25bac",
    "joiner.onnx": "a51eec759bcdcaae2614686fa2a8b57417b2d420dd55a5a5558b388d35a9b2b6",
    "tokens.txt": "fedfb9c844bfb2bf14171f8184863e3d617b815a8667bdd9fc9a3149fde73298",
}
SIZE_MB = 87                        # paquets + modèle, pour le bouton « Installer »
RATE = 16000


def root() -> str:
    return os.path.join(vosk.data_dir(), "sherpa")


def py_dir() -> str:
    return os.environ.get("MENTOR_SHERPA_PY") or os.path.join(root(), "py")


def model_dir() -> str:
    return os.environ.get("MENTOR_SHERPA_MODEL") or os.path.join(root(), MODEL)


def supported() -> bool:
    return vosk.arch() in WHEELS


def installed() -> bool:
    return (os.path.isdir(os.path.join(py_dir(), "sherpa_onnx"))
            and all(os.path.isfile(os.path.join(model_dir(), f)) for f in MODEL_FILES))


def install(log=lambda s: None, progress=lambda f: None, cancel: Optional[threading.Event] = None):
    """Paquets et modèle, vérifiés puis mis en place d'un coup (comme Vosk et Piper)."""
    from .installer import InstallError, _download, _swap
    cancel = cancel or threading.Event()
    if not supported():
        raise InstallError("arch")
    base = os.environ.get("MENTOR_DOWNLOAD_BASE")
    os.makedirs(root(), exist_ok=True)
    work = tempfile.mkdtemp(prefix=".install-sherpa-", dir=root())
    try:
        py = os.path.join(work, "py")
        wheels = WHEELS[vosk.arch()]
        for n, (url, sha) in enumerate(wheels):
            whl = os.path.join(work, f"{n}.whl")
            part = (0.2 * n / len(wheels), 0.2 * (n + 1) / len(wheels))
            _download((base + os.path.basename(url)) if base else url, whl, sha, log, progress, part, cancel)
            with zipfile.ZipFile(whl) as z:
                for name in z.namelist():
                    if name.startswith("/") or ".." in name.split("/"):
                        raise InstallError(f"bad path: {name}")
                z.extractall(py)
        mdir = os.path.join(work, "model")
        os.makedirs(mdir)
        sizes = {"encoder.onnx": 0.75, "decoder.onnx": 0.02, "joiner.onnx": 0.02, "tokens.txt": 0.01}
        at = 0.2
        for name, sha in MODEL_FILES.items():
            span = sizes[name]
            _download((base or MODEL_URL) + name, os.path.join(mdir, name), sha, log, progress, (at, at + span),
                      cancel)
            at += span
        if not os.path.isdir(os.path.join(py, "sherpa_onnx")):
            raise InstallError("content")
        _swap(py, os.path.join(root(), "py"))
        _swap(mdir, os.path.join(root(), MODEL))
        progress(1.0)
        log(f"→ {root()}")
    finally:
        shutil.rmtree(work, ignore_errors=True)


def remove():
    shutil.rmtree(root(), ignore_errors=True)


def _module():
    p = py_dir()
    if p not in sys.path:
        sys.path.insert(0, p)
    import sherpa_onnx
    return sherpa_onnx


def recognizer():
    """Reconnaissance continue avec fins de phrases : 1 s de silence après des paroles, 2,4 s sans paroles, 12 s au
    plus (une télé ne laisse jamais de silence)."""
    so = _module()
    m = model_dir()
    return so.OnlineRecognizer.from_transducer(
        tokens=f"{m}/tokens.txt", encoder=f"{m}/encoder.onnx", decoder=f"{m}/decoder.onnx",
        joiner=f"{m}/joiner.onnx", num_threads=2, sample_rate=RATE, feature_dim=80,
        enable_endpoint_detection=True, rule1_min_trailing_silence=2.4, rule2_min_trailing_silence=1.0,
        rule3_min_utterance_length=12.0)


class Stream:
    """Une écoute continue : `feed(pcm)` → les phrases finies, et la phrase en cours (`partial`), avec l'instant de
    chaque mot sur l'horloge de l'écouteur (secondes de son reçues depuis `t0`)."""

    def __init__(self, rec, t0: float = 0.0):
        self.rec = rec
        self.t0 = t0
        self.s = rec.create_stream()

    def feed(self, pcm: bytes) -> list:
        """Phrases FINIES par ce morceau : [(texte, [(mot, début, fin)])]."""
        self.s.accept_waveform(RATE, [x / 32768 for x in array.array("h", pcm)])
        while self.rec.is_ready(self.s):
            self.rec.decode_stream(self.s)
        if not self.rec.is_endpoint(self.s):
            return []
        out = self.result()
        self.rec.reset(self.s)
        return [out] if out[0] else []

    def result(self) -> tuple:
        r = self.rec.get_result_all(self.s)
        return r.text.strip(), self._words(r)

    def _words(self, r) -> list:
        """Mots (minuscules, sans ponctuation) avec leurs instants, recomposés depuis les morceaux du modèle (un
        morceau qui commence par une espace ouvre un mot)."""
        from .wakeword import words as clean
        start = self.t0 + float(getattr(r, "start_time", 0.0) or 0.0)
        out: list = []
        cur, t_first = "", None
        times = list(r.timestamps)
        for k, (tok, ts) in enumerate(zip(r.tokens, times)):
            t = start + float(ts)
            if tok.startswith(" ") and cur:
                out.append((cur, t_first, t))
                cur, t_first = "", None
            if t_first is None:
                t_first = t
            cur += tok
        if cur:
            end = start + float(times[-1]) + 0.3 if times else start
            out.append((cur, t_first, end))
        result = []
        for w, a, b in out:
            for piece in clean(w):
                result.append((piece, a, b))
        return result
