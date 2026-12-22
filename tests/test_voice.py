"""Réponse à voix haute : texte prononçable, installation de Piper et de la voix (faux serveur, empreintes
vérifiées), et Speaker avec un faux Piper resté lancé (une ligne → un .wav), écoute coupée pendant qu'il parle."""

import hashlib
import http.server
import io
import os
import shutil
import sys
import tarfile
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
TMP = tempfile.mkdtemp(prefix="mentor-voice-test-")
os.environ["XDG_DATA_HOME"] = os.path.join(TMP, "data")
os.environ["MENTOR_VOICE_SINK"] = "fakesink sync=true"

from gi.repository import GLib  # noqa: E402

from mentor.backend import installer, voice, vosk  # noqa: E402


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def run_until(cond, timeout=10.0):
    ctx = GLib.MainContext.default()
    end = time.monotonic() + timeout
    while not cond() and time.monotonic() < end:
        ctx.iteration(False)
        time.sleep(0.01)
    return cond()


def fake_piper() -> str:
    path = os.path.join(TMP, "piper")
    with open(path, "w") as f:
        f.write(f'#!/bin/sh\nexec "{sys.executable}" "{os.path.join(HERE, "fake_piper.py")}" "$@"\n')
    os.chmod(path, 0o755)
    return path


class SpokenTest(unittest.TestCase):
    def test_spoken(self):
        self.assertEqual(voice.spoken("« Chevet » à 50 %"), "Chevet à 50 pour cent.")
        self.assertEqual(voice.spoken("✓ « Lampe 2 » allumé"), "Lampe 2 allumé.")
        self.assertEqual(voice.spoken("Lequel ? Lampe 1, Lampe 2"), "Lequel ? Lampe 1, Lampe 2.")
        self.assertEqual(voice.spoken("« Couloir » : télérupteur actionné"), "Couloir : télérupteur actionné.")
        self.assertEqual(voice.spoken("  "), ".")


class PadTest(unittest.TestCase):
    def test_silence_before(self):
        """« Salle de bain allumé » entendu « de bain allumé » chez Tof : la sortie son mangeait le début."""
        import wave
        path = os.path.join(TMP, "p.wav")
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(22050)
            w.writeframes(b"\x10\x00" * 2205)
        voice.pad_wav(path, 0.5)
        with wave.open(path, "rb") as r:
            self.assertEqual((r.getframerate(), r.getnchannels(), r.getnframes()), (22050, 1, 11025 + 2205))
            data = r.readframes(r.getnframes())
        self.assertEqual(data[:22050], b"\0" * 22050)
        self.assertEqual(data[-2:], b"\x10\x00")


class InstallVoiceTest(unittest.TestCase):
    def setUp(self):
        b = io.BytesIO()
        with tarfile.open(fileobj=b, mode="w:gz") as t:
            for name, data, mode in (("piper/piper", b"#!/bin/sh\n", 0o755), ("piper/libpiper.so", b"x", 0o644)):
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(data), mode
                t.addfile(info, io.BytesIO(data))
        files = {voice.PIPERS[vosk.arch()][0]: b.getvalue(), voice.VOICE + ".onnx": b"onnx",
                 voice.VOICE + ".onnx.json": b"{}"}

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                data = files.get(self.path.lstrip("/"))
                if data is None:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        os.environ["MENTOR_DOWNLOAD_BASE"] = f"http://127.0.0.1:{self.srv.server_port}/"
        self.old = (dict(voice.PIPERS), dict(voice.VOICE_FILES))
        sha = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
        name = voice.PIPERS[vosk.arch()][0]
        voice.PIPERS[vosk.arch()] = (name, sha[name])
        for k in list(voice.VOICE_FILES):
            voice.VOICE_FILES[k] = sha[k]

    def tearDown(self):
        self.srv.shutdown()
        os.environ.pop("MENTOR_DOWNLOAD_BASE", None)
        voice.PIPERS.clear()
        voice.PIPERS.update(self.old[0])
        voice.VOICE_FILES.clear()
        voice.VOICE_FILES.update(self.old[1])
        voice.remove()

    def test_install_verified(self):
        steps = []
        voice.install(progress=steps.append)
        self.assertTrue(voice.installed())
        self.assertEqual(steps[-1], 1.0)
        self.assertEqual([n for n in os.listdir(vosk.data_dir()) if n.startswith(".")], [])

    def test_bad_checksum_installs_nothing(self):
        voice.VOICE_FILES[voice.VOICE + ".onnx"] = "0" * 64
        with self.assertRaises(installer.InstallError):
            voice.install()
        self.assertFalse(voice.installed())
        self.assertFalse(os.path.exists(voice.piper_dir()))


class SpeakerTest(unittest.TestCase):
    def setUp(self):
        self.log = os.path.join(tempfile.mkdtemp(dir=TMP), "said.txt")
        voice_file = os.path.join(TMP, "siwis.onnx")
        open(voice_file, "w").close()
        os.environ.update(MENTOR_PIPER=fake_piper(), MENTOR_PIPER_VOICE=voice_file, FAKE_PIPER_LOG=self.log)

    def tearDown(self):
        for k in ("MENTOR_PIPER", "MENTOR_PIPER_VOICE", "FAKE_PIPER_LOG"):
            os.environ.pop(k, None)

    def test_one_process_two_phrases_listening_paused(self):
        events = []
        sp = voice.Speaker(events.append)
        try:
            sp.say("« Chevet » allumé")
            sp.say("Je n'ai pas compris")
            self.assertTrue(run_until(lambda: events == [True, False], 10), events)
            self.assertEqual(sp.spoken, ["Chevet allumé.", "Je n'ai pas compris."])
            self.assertEqual(sp.engine, "piper")
            with open(self.log, encoding="utf-8") as f:
                self.assertEqual(f.read().splitlines(), ["Chevet allumé.", "Je n'ai pas compris."])
            pid = sp._proc.pid
            sp.say("Encore")
            self.assertTrue(run_until(lambda: events == [True, False, True, False], 10), events)
            self.assertEqual(sp._proc.pid, pid, "Piper reste lancé : la voix n'est chargée qu'une fois")
            self.assertEqual(os.listdir(sp._tmp), [], "fichiers dits effacés")
        finally:
            sp.stop()

    def test_never_deaf(self):
        """Piper figé, ou lecture qui ne finit pas : l'écoute restait coupée jusqu'au redémarrage de Mentor."""
        events = []
        sp = voice.Speaker(events.append)
        old = voice.RENDER_S, voice.PLAY_EXTRA_S
        voice.RENDER_S, voice.PLAY_EXTRA_S = 1, 1
        try:
            sp.say("bloque")
            self.assertTrue(run_until(lambda: events == [True, False], 8), events)
            os.environ["MENTOR_VOICE_SINK"] = "valve drop=true ! fakesink sync=true"      # sortie son figée
            sp.say("Un")
            self.assertTrue(run_until(lambda: events == [True, False, True, False], 8), events)
            os.environ["MENTOR_VOICE_SINK"] = "fakesink sync=true"
            shutil.rmtree(sp._tmp)                       # /tmp nettoyé par le système
            sp.say("Deux")
            self.assertTrue(run_until(lambda: len(events) == 6, 8), events)
            self.assertEqual((sp.spoken[-1], sp.engine), ("Deux.", "piper"))
        finally:
            voice.RENDER_S, voice.PLAY_EXTRA_S = old
            os.environ["MENTOR_VOICE_SINK"] = "fakesink sync=true"
            sp.stop()
        self.assertFalse(os.path.exists(sp._tmp), "pas de dossier laissé dans /tmp")

    def test_piper_dead_is_restarted(self):
        events = []
        sp = voice.Speaker(events.append)
        try:
            sp.say("Un")
            self.assertTrue(run_until(lambda: events == [True, False], 10))
            sp._proc.kill()
            sp._proc.wait()
            sp.say("Deux")
            self.assertTrue(run_until(lambda: events == [True, False, True, False], 10), events)
            self.assertEqual(sp.spoken[-1], "Deux.")
        finally:
            sp.stop()


@unittest.skipUnless(os.path.isfile(os.path.join(os.path.expanduser("~/.local/share/mentor"), "voices",
                                                 voice.VOICE, voice.VOICE + ".onnx")), "Piper et siwis pas installés")
class RealPiperTest(unittest.TestCase):
    """Le vrai Piper et la vraie voix siwis, s'ils sont installés sur cette machine."""

    def test_real_voice(self):
        real = os.path.join(os.path.expanduser("~/.local/share/mentor"))
        os.environ.update(MENTOR_PIPER=os.path.join(real, "piper", "piper"),
                          MENTOR_PIPER_VOICE=os.path.join(real, "voices", voice.VOICE, voice.VOICE + ".onnx"))
        events = []
        sp = voice.Speaker(events.append)
        try:
            sp.say("« Chevet » à 50 %")
            self.assertTrue(run_until(lambda: events == [True, False], 20), events)
            self.assertEqual(sp.engine, "piper")
        finally:
            sp.stop()
            os.environ.pop("MENTOR_PIPER", None)
            os.environ.pop("MENTOR_PIPER_VOICE", None)


if __name__ == "__main__":
    unittest.main()
