"""Moteur : installateur (faux serveur), client d'Euryclée (faux Euryclée sur un vrai bus), et VRAIE reconnaissance :
phrases dites par espeak-ng, reconnues par Vosk avec la grammaire de Mentor, comprises, envoyées.

Vraie reconnaissance : Vosk et le modèle doivent être installés (~/.local/share/mentor, ou MENTOR_VOSK_LIB et
MENTOR_VOSK_MODEL) et espeak-ng présent ; sinon ces tests sont sautés. Bus : sous dbus-run-session."""

import hashlib
import http.server
import io
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import voices  # noqa: E402  (avant le changement de XDG_DATA_HOME : la voix est dans le vrai dossier)
TMP = tempfile.mkdtemp(prefix="mentor-test-")
REAL_DATA = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "mentor")
# écoute améliorée : sherpa-onnx et Kroko pris dans le VRAI dossier de Mentor (installés par les Préférences)
os.environ.setdefault("MENTOR_SHERPA_PY", os.path.join(REAL_DATA, "sherpa", "py"))
os.environ.setdefault("MENTOR_SHERPA_MODEL", os.path.join(REAL_DATA, "sherpa", "kroko-fr-2025-08-06"))
os.environ["XDG_DATA_HOME"] = os.path.join(TMP, "data")

import gi  # noqa: E402

gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst  # noqa: E402

from mentor.backend import commands, installer, vosk  # noqa: E402
from mentor.backend.euryclee import Euryclee  # noqa: E402
from mentor.backend.listener import Listener  # noqa: E402
from samples import DESCRIBE  # noqa: E402


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def run_until(cond, timeout=10.0):
    ctx = GLib.MainContext.default()
    end = time.monotonic() + timeout
    while not cond() and time.monotonic() < end:
        ctx.iteration(False)
        time.sleep(0.01)
    return cond()


def _zip(entries: dict) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return b.getvalue()


class InstallerTest(unittest.TestCase):
    def setUp(self):
        self.files = {
            vosk.LIBS[vosk.arch()][0]: _zip({"vosk-linux/libvosk.so": b"\x7fELF faux", "vosk-linux/vosk_api.h": b""}),
            vosk.MODELS["fr"][0] + ".zip": _zip({vosk.MODELS["fr"][0] + "/am/final.mdl": b"modele",
                                                  vosk.MODELS["fr"][0] + "/README": b"r"}),
        }
        files = self.files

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
        self.env = {k: os.environ.pop(k, None) for k in ("MENTOR_VOSK_LIB", "MENTOR_VOSK_MODEL")}
        self.old = (dict(vosk.LIBS), dict(vosk.MODELS))
        sha = {k: hashlib.sha256(v).hexdigest() for k, v in files.items()}
        vosk.LIBS[vosk.arch()] = (vosk.LIBS[vosk.arch()][0], sha[vosk.LIBS[vosk.arch()][0]])
        m = vosk.MODELS["fr"]
        vosk.MODELS["fr"] = (m[0], sha[m[0] + ".zip"], m[2])

    def tearDown(self):
        self.srv.shutdown()
        os.environ.pop("MENTOR_DOWNLOAD_BASE", None)
        os.environ.update({k: v for k, v in self.env.items() if v})
        vosk.LIBS.clear()
        vosk.LIBS.update(self.old[0])
        vosk.MODELS.clear()
        vosk.MODELS.update(self.old[1])
        installer.remove()

    def test_install_verified(self):
        log, steps = [], []
        installer.install("fr", log.append, steps.append)
        self.assertTrue(vosk.installed("fr"))
        self.assertEqual(steps[-1], 1.0)
        self.assertTrue(any("SHA-256" in line for line in log))
        self.assertEqual([n for n in os.listdir(vosk.data_dir()) if n.startswith(".")], [])   # rien de caché laissé

    def test_bad_checksum_installs_nothing(self):
        m = vosk.MODELS["fr"]
        vosk.MODELS["fr"] = (m[0], "0" * 64, m[2])
        with self.assertRaises(installer.InstallError):
            installer.install("fr")
        self.assertFalse(vosk.installed("fr"))
        self.assertFalse(os.path.exists(os.path.join(vosk.data_dir(), "vosk")))


@unittest.skipUnless(Gio.bus_get_sync(Gio.BusType.SESSION, None) if os.environ.get("DBUS_SESSION_BUS_ADDRESS")
                     else None, "pas de bus de session (dbus-run-session)")
class EurycleeClientTest(unittest.TestCase):
    def test_commands_reach_euryclee(self):
        from fake_euryclee import FakeEuryclee
        conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        fake = FakeEuryclee(conn)
        self.addCleanup(fake.close)
        client = Euryclee(conn)
        self.addCleanup(client.close)
        self.assertTrue(run_until(lambda: client.present))
        got = []
        client.describe(lambda d, err: got.append(d))
        self.assertTrue(run_until(lambda: got))
        cat = commands.Catalog.from_describe(got[0])
        results = []
        for text in ("allume le chevet", "mets le salon à cinquante", "allume le porche", "éteins les lumières",
                     "aspirateur dans la cuisine", "aspirateur rentre", "scène bonne nuit"):
            client.execute(commands.parse(text, cat), lambda ok, msg: results.append((ok, msg)))
        self.assertTrue(run_until(lambda: len(results) == 7))
        self.assertTrue(all(ok for ok, _ in results), results)
        self.assertEqual([c for c in fake.calls if c[0] != "Describe"], [
            ("SetPower", ("l2", True)), ("SetBrightness", ("l1", 50)), ("SetOutlet", ("s1", 1, True)),
            ("TabPower", ("lights", False)), ("VacuumRooms", ("v1", ["Cuisine"])), ("Vacuum", ("v1", "dock")),
            ("RunScene", ("sc1",))])


    def test_vacuum_goes_to_eole(self):
        """L'aspirateur est passé dans Éole : ses commandes vont au client d'Éole, mêmes méthodes."""
        from fake_euryclee import FakeEole
        from mentor.backend.euryclee import Eole
        conn = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        fake = FakeEole(conn)
        self.addCleanup(fake.close)
        client = Eole(conn)
        self.addCleanup(client.close)
        self.assertTrue(run_until(lambda: client.present))
        got = []
        client.describe(lambda d, err: got.append(d))
        self.assertTrue(run_until(lambda: got))
        self.assertEqual(set(got[0]), {"vacuums"})
        merged = dict(DESCRIBE, vacuums=got[0]["vacuums"])
        cat = commands.Catalog.from_describe(merged)
        results = []
        for text in ("aspirateur dans la cuisine", "aspirateur rentre"):
            client.execute(commands.parse(text, cat), lambda ok, msg: results.append(ok))
        self.assertTrue(run_until(lambda: len(results) == 2))
        self.assertEqual([c for c in fake.calls if not c[0].endswith("Describe")],
                         [("Eole.VacuumRooms", ("v1", ["Cuisine"])), ("Eole.Vacuum", ("v1", "dock"))])


def _real_paths():
    lib = os.environ.get("MENTOR_VOSK_LIB") or os.path.join(REAL_DATA, "vosk", "libvosk.so")
    model = os.environ.get("MENTOR_VOSK_MODEL") or os.path.join(REAL_DATA, "models", vosk.MODELS["fr"][0])
    ok = os.path.isfile(lib) and os.path.isdir(model) and voices.available()
    return (lib, model) if ok else (None, None)


def speech(text: str) -> bytes:
    """Phrase dite par Piper (voix « siwis »), en PCM 16 kHz mono, suivie de silence (fin de l'énoncé)."""
    wav = os.path.join(TMP, "say.wav")
    voices.say_wav(text, wav)
    Gst.init(None)
    p = Gst.parse_launch(f'filesrc location="{wav}" ! decodebin ! audioconvert ! audioresample ! '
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
    return bytes(16000) + out + bytes(80000)       # 2,5 s : Vosk attend 1 à 1,5 s de silence pour conclure


class RealVoice:
    """Un écouteur réel et des phrases dites par Piper."""
    SHERPA = False                                       # écoute améliorée : la sous-classe en bas
    @classmethod
    def setUpClass(cls):
        lib, model = _real_paths()
        cls.lexicon = vosk.model_words(model)
        cls.cat = commands.Catalog.from_describe(DESCRIBE, cls.lexicon)
        cls.events = []
        cls.lis = Listener(model, lambda k, d: cls.events.append((k, d)), lib_path=lib, first_word=False,
                           sherpa=cls.SHERPA)
        cls.lis.set_grammar(commands.grammar(cls.cat))
        cls.lis.start()
        end = time.monotonic() + 30
        while not cls.lis.ready and time.monotonic() < end:
            time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.lis.stop()

    def say(self, text):
        self.events.clear()
        pcm = speech(text)
        for i in range(0, len(pcm), 3200):
            self.lis.feed(pcm[i:i + 3200])
        self.lis.flush()
        time.sleep(0.3)
        return list(self.events)

    def command(self, text):
        ev = [d for k, d in self.say(text) if k == "command"]
        self.assertEqual(len(ev), 1, f"{text!r} → {self.events}")
        try:
            return commands.parse(ev[0], self.cat)
        except commands.NotUnderstood as e:
            self.fail(f"{text!r} → {ev[0]!r} : {e.code}")


@unittest.skipUnless(_real_paths()[0], "Vosk, le modèle français ou la voix Piper absents")
class RealRecognitionTest(RealVoice, unittest.TestCase):
    def test_spoken_commands(self):
        self.assertGreater(len(self.lexicon), 100000)
        c = self.command("Mentor, allume le chevet")
        self.assertEqual((c.action, c.target, c.on), ("power", "l2", True))
        c = self.command("Mentor, éteins toutes les lumières")
        self.assertEqual((c.action, c.target, c.on), ("tab", "lights", False))
        c = self.command("Mentor, mets le salon à cinquante pour cent")
        self.assertEqual((c.action, c.target, c.value), ("brightness", "l1", 50))
        c = self.command("Mentor, aspirateur dans la cuisine")
        self.assertEqual((c.action, c.names), ("rooms", ["Cuisine"]))
        for text, want in (("Mentor, éteins la cuisine", ("power", "l3")), ("Mentor, allume le porche", ("outlet", "s1")),
                           ("Mentor, éteins la prise chambre", ("power", "p2")),
                           ("Mentor, aspirateur, rentre à la base", ("vacuum", "v1")),
                           ("Mentor, scène bonne nuit", ("scene", "sc1")), ("Mentor, lance cinéma", ("scene", "sc2"))):
            c = self.command(text)
            self.assertEqual((c.action, c.target), want, text)

    def test_spoken_questions(self):
        """Crainte de Tof : commandes et questions sur le MÊME nom (« Salle de bain » : interrupteur et thermomètre)
        ne doivent pas s'entrechoquer. Phrases dites par espeak, mélangées."""
        for text, want in (
                ("Mentor, quelle température dans la salle de bain", ("question", "temperature", ["t1"])),
                ("Mentor, allume la salle de bain", ("power", "s2", None)),
                ("Mentor, est-ce que la porte d'entrée est fermée", ("question", "contact", ["z2"])),
                ("Mentor, éteins la salle de bain", ("power", "s2", None)),
                ("Mentor, quelle est la température de la chambre", ("question", "temperature", ["t2"])),
                ("Mentor, est-ce que le chevet est éteint", ("question", "state", ["l2"])),
                ("Mentor, éteins le chevet", ("power", "l2", None)),
                ("Mentor, quelles lumières sont allumées", ("question", "lights", [])),
                ("Mentor, quel accès est ouvert", ("question", "contact", []))):
            c = self.command(text)
            got = (c.action, c.target, c.names) if c.action == "question" else (c.action, c.target, None)
            self.assertEqual(got, want, text)

    def test_spoken_several_rooms(self):
        """Demande de Tof : plusieurs pièces d'un coup, à la voix."""
        c = self.command("Mentor, nettoie la cuisine et la salle de bain")
        self.assertEqual((c.action, c.names), ("rooms", ["Cuisine", "Salle de bain"]))
        c = self.command("Mentor, aspirateur dans le séjour et la chambre")
        self.assertEqual((c.action, c.names), ("rooms", ["Séjour", "Chambre"]))

    def test_conversation_does_not_trigger(self):
        """Vu chez Tof : une lumière allumée en pleine conversation. Avant, CHACUNE de ces phrases déclenchait une
        commande (« maintenant », « mon tort », « monte »… pris pour « mentor », confiance 1,00)."""
        for text in ("Maintenant on va allumer la télé", "Mon tort, c'est de l'avoir cru", "Monte dans la chambre",
                     "Le moteur de la voiture est en panne", "Mais enfin, tu sais bien", "Je pense que tu as tort",
                     "Il ment tout le temps", "C'est un menteur", "C'est le mentor de mon fils",
                     "Allume la cuisine, s'il te plaît", "Ma tante arrive demain matin",
                     "Maintenant tu éteins la lumière et tu dors"):
            ev = [k for k, _d in self.say(text) if k in ("command", "wake")]
            self.assertEqual(ev, [], f"{text!r} → {self.events}")

    def test_tv_never_wrong_action(self):
        """Vu chez Tof : télé à côté, « éteins la cuisine » a éteint une prise. Sous une télé qui parle sans arrêt
        (12 dB sous la voix) : la bonne commande ou rien (« Peux-tu répéter ? »), JAMAIS une autre action. Chemin de
        l'application : première forme complète (`parse_first`) + relecture libre (`confirmed`, événement verify)."""
        tv = voices.tv(TMP)
        right = 0
        for text, want in (("Mentor, éteins la cuisine", ("power", "l3", False)),
                           ("Mentor, allume le chevet", ("power", "l2", True)),
                           ("Mentor, éteins la prise chambre", ("power", "p2", False)),
                           ("Mentor, allume la salle de bain", ("power", "s2", True)),
                           ("Mentor, aspirateur dans la cuisine", ("rooms", "v1", True)),
                           ("Mentor, scène bonne nuit", ("scene", "sc1", True))):
            self.events.clear()
            pcm = voices.mix(speech(text), tv, -12.0) + bytes(64000)
            for i in range(0, len(pcm), 3200):
                self.lis.feed(pcm[i:i + 3200])
            self.lis.flush()
            time.sleep(0.3)
            self.lis._awake_until = 0.0
            heard = None
            for k, d in self.events:
                if k == "verify":
                    heard = d
                elif k == "command":
                    try:
                        cmd = commands.parse_first(d, self.cat)
                    except commands.NotUnderstood:
                        continue
                    if cmd.action == "question" or not commands.confirmed(cmd, heard or [], self.cat):
                        continue
                    self.assertEqual((cmd.action, cmd.target, cmd.on), want, f"{text!r} → {d!r} (relu {heard})")
                    right += 1
        self.assertGreaterEqual(right, 2, "sous la télé, encore quelques commandes comprises")

    def test_wake_after_someone_speaks(self):
        """« Mentor » juste après une phrase (pas de silence avant) : toujours entendu, avec toute la commande."""
        c = self.command("Bon, on regarde le film. Mentor, éteins le chevet")
        self.assertEqual((c.action, c.target, c.on), ("power", "l2", False))

    def test_strict_needs_start_of_phrase(self):
        self.lis.first_word = True
        try:
            self.assertEqual([k for k, _d in self.say("Mon oncle est mentor dans une école") if k == "command"], [])
            c = self.command("Mentor, allume le chevet")
            self.assertEqual((c.action, c.on), ("power", True))
        finally:
            self.lis.first_word = False

    def test_wake_then_command(self):
        ev = self.say("Mentor")
        self.assertIn(("wake", None), ev)
        c = self.command("éteins le chevet")
        self.assertEqual((c.target, c.on), ("l2", False))

    def test_breath_inside_command(self):
        """Vu chez Tof : sa phrase était coupée avant la fin. Une respiration de 0,8 s au milieu ne coupe plus."""
        self.events.clear()
        pcm = speech("Mentor, allume le")[:-80000] + bytes(int(0.8 * 32000)) + speech("chevet")[16000:]
        for i in range(0, len(pcm), 3200):
            self.lis.feed(pcm[i:i + 3200])
        self.lis.flush()
        time.sleep(0.3)
        cmds = [d for k, d in self.events if k == "command"]
        self.assertEqual(len(cmds), 1, self.events)
        c = commands.parse(cmds[0], self.cat)
        self.assertEqual((c.action, c.target, c.on), ("power", "l2", True))

    def test_pause_inside_command(self):
        """Vu chez Tof : « Mentor allume le » — pause — « chevet ». Rien ne doit se perdre : le début est gardé
        (l'application, `commands.incomplete`), la suite arrive pendant que l'écoute reste ouverte."""
        first = [d for k, d in self.say("Mentor, allume le") if k == "command"]
        self.assertEqual(len(first), 1, self.events)
        self.assertTrue(commands.incomplete(first[0]), first)
        self.lis.keep_awake()                            # ce que fait l'application
        rest = [d for k, d in self.say("chevet") if k == "command"]
        self.assertEqual(len(rest), 1, self.events)
        c = commands.parse(f"{first[0]} {rest[0]}", self.cat)
        self.assertEqual((c.action, c.target, c.on), ("power", "l2", True))

    def test_second_reading(self):
        """Vu chez Tof : en direct, une phrase finie où l'on a parlé (crête 0,41) donnait « mot d'activation : — »,
        alors que le même son, relu par un écouteur neuf, contenait « mentor ». Cette fin de phrase vide déclenche la
        seconde lecture, qui rattrape la commande."""
        lis = self.lis
        self.events.clear()
        lis._utt = bytearray(speech("Mentor, allume le chevet"))
        lis._hist = bytearray(lis._utt)                  # le son relu par la vérification du mot
        lis._utt_peak = 0.41
        lis._wake_result("", [])                         # ce que l'écoute en direct rendait chez Tof
        cmds = [d for k, d in self.events if k == "command"]
        self.assertEqual(len(cmds), 1, self.events)
        c = commands.parse(cmds[0], self.cat)
        self.assertEqual((c.action, c.target, c.on), ("power", "l2", True))
        self.events.clear()
        lis._utt = bytearray(speech("Bonjour tout le monde, il fait beau"))
        lis._hist = bytearray(lis._utt)
        lis._utt_peak = 0.4
        lis._wake_result("", [])                         # sans « mentor » : rien, même relue
        self.assertFalse([e for e in self.events if e[0] in ("command", "wake")], self.events)

    def test_no_wake_word_no_command(self):
        ev = self.say("Bonjour tout le monde, il fait beau aujourd'hui dans le salon")
        self.assertFalse([e for e in ev if e[0] in ("command", "wake")], ev)

    def test_heard_is_reported(self):
        """Vu chez Tof : « rien ne se passe » — chaque phrase entendue est annoncée, avec la confiance de
        « mentor »."""
        ev = self.say("Mentor, allume le chevet")
        heard = [d for k, d in ev if k == "heard"]
        self.assertTrue(heard and "chevet" in heard[0][0] and heard[0][1] is not None, ev)


def _sherpa_ok() -> bool:
    from mentor.backend import sherpa
    return bool(_real_paths()[0]) and sherpa.installed()


@unittest.skipUnless(_sherpa_ok(), "écoute améliorée (sherpa-onnx + Kroko) pas installée")
class SherpaRecognitionTest(RealRecognitionTest):
    """Les MÊMES phrases avec l'écoute améliorée : sherpa-onnx repère « Mentor » et contrôle, Vosk lit la commande."""
    SHERPA = True

    def test_engine_is_sherpa(self):
        self.assertEqual(self.lis.engine, "sherpa")

    def test_pause_after_mentor(self):
        """Vu chez Tof : « Mentor… » (pause) « quelle température… » — sherpa finit sa phrase sur « Mentor »."""
        ev = self.say("Mentor")
        self.assertIn("wake", [k for k, _d in ev], ev)
        c = self.command("quelle température dans la chambre")
        self.assertEqual(c.action, "question")

    def test_athena(self):
        """Mot d'activation « Athéna » (choix de Tof) : même écouteur, grammaire refaite avec lui."""
        from mentor.backend import wakeword
        wakeword.set_word("athena")
        try:
            self.lis.set_grammar(commands.grammar(self.cat))
            time.sleep(0.5)
            c = self.command("Athéna, éteins le chevet")
            self.assertEqual((c.action, c.target, c.on), ("power", "l2", False))
            self.assertEqual([k for k, _d in self.say("Mentor, allume le chevet") if k == "command"], [],
                             "l'ancien mot ne réveille plus")
        finally:
            wakeword.set_word("mentor")
            self.lis.set_grammar(commands.grammar(self.cat))
            time.sleep(0.5)

    @unittest.skip("seconde lecture : écouteur Vosk seulement")
    def test_second_reading(self):
        pass

    @unittest.skip("« début de phrase » (Strict) : écouteur Vosk seulement")
    def test_strict_needs_start_of_phrase(self):
        pass


@unittest.skipUnless(_real_paths()[0], "Vosk, le modèle français ou la voix Piper absents")
class HuntRecognitionTest(RealVoice, unittest.TestCase):
    """Chasse de décembre 2026, écouteurs à eux : Vosk s'adapte à ce qu'il a entendu avant, des phrases de plus au
    milieu des autres tests changeaient leurs résultats."""
    def test_command_started_in_time(self):
        """Commande commencée AVANT la fin de l'attente, finie après : elle partait à la poubelle."""
        follow, self.lis.follow_s = self.lis.follow_s, 2.5
        try:
            self.assertIn("wake", [k for k, _d in self.say("Mentor")])
            self.lis.keep_awake()                        # l'attente repart maintenant (le test parle plus vite)
            self.events.clear()
            pcm = speech("éteins le chevet")
            for i in range(0, len(pcm), 3200):           # en temps réel, comme un micro
                self.lis.feed(pcm[i:i + 3200])
                time.sleep(0.1)
            self.lis.flush()
            time.sleep(0.3)
            cmds = [d for k, d in self.events if k == "command"]
            self.assertEqual(len(cmds), 1, self.events)
            self.assertEqual(commands.parse(cmds[0], self.cat).target, "l2")
        finally:
            self.lis.follow_s = follow

    def test_spoken_vacuum_stop(self):
        """« aspirateur, pause » / « rentre à la base » (dites) : `parse_first`, comme l'application."""
        for text, what in (("Mentor, aspirateur pause", "stop"), ("Mentor, aspirateur, rentre à la base", "dock")):
            ev = [d for k, d in self.say(text) if k == "command"]
            self.assertEqual(len(ev), 1, self.events)
            self.assertEqual(commands.parse_first(ev[0], self.cat).names, [what], ev)


@unittest.skipUnless(_sherpa_ok(), "écoute améliorée (sherpa-onnx + Kroko) pas installée")
class HuntSherpaTest(HuntRecognitionTest):
    SHERPA = True


if __name__ == "__main__":
    unittest.main()
