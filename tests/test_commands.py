"""Compréhension des commandes (pur)."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from mentor.backend import commands as c  # noqa: E402
from samples import DESCRIBE  # noqa: E402

CAT = c.Catalog.from_describe(DESCRIBE)


def p(text):
    return c.parse(text, CAT)


class NumberTest(unittest.TestCase):
    def test_numbers(self):
        for words, n in (("cinquante", 50), ("vingt-cinq", 25), ("soixante-quinze", 75), ("quatre-vingt-dix", 90),
                         ("quatre-vingts", 80), ("vingt et un", 21), ("cent", 100), ("dix", 10), ("trente", 30),
                         ("soixante-dix", 70), ("quatre vingt", 80)):
            self.assertEqual(c.parse_number(words.split()), n, words)
        self.assertIsNone(c.parse_number("allume le chevet".split()))

    def test_spelling(self):
        self.assertEqual([c.french_number(n) for n in (21, 71, 80, 81, 91, 99)],
                         ["vingt-et-un", "soixante-et-onze", "quatre-vingts", "quatre-vingt-un", "quatre-vingt-onze",
                          "quatre-vingt-dix-neuf"])
        for n in range(101):
            self.assertEqual(c.parse_number(c.french_number(n).split()), n if n else 0, n)


class ParseTest(unittest.TestCase):
    def test_power(self):
        cmd = p("mentor allume le chevet")
        self.assertEqual((cmd.action, cmd.target, cmd.on), ("power", "l2", True))
        cmd = p("éteins la prise chambre")
        self.assertEqual((cmd.action, cmd.target, cmd.on), ("power", "p2", False))
        self.assertEqual(p("allume le salon").target, "l1")              # une partie du nom suffit
        self.assertEqual(p("ÉTEINS LE CHEVET").on, False)

    def test_outlet(self):
        cmd = p("allume le porche")
        self.assertEqual((cmd.action, cmd.target, cmd.value, cmd.on), ("outlet", "s1", 1, True))

    def test_brightness(self):
        cmd = p("mets le chevet à cinquante pour cent")
        self.assertEqual((cmd.action, cmd.target, cmd.value), ("brightness", "l2", 50))
        self.assertEqual(p("salon vingt-cinq").value, 25)
        self.assertEqual(p("allume le salon à soixante-quinze").action, "brightness")
        self.assertEqual(p("mets le chevet à zéro").action, "power")
        with self.assertRaises(c.NotUnderstood) as e:
            p("prise portable cinquante")
        self.assertEqual(e.exception.code, "not_dimmable")

    def test_tabs(self):
        cmd = p("éteins toutes les lumières")
        self.assertEqual((cmd.action, cmd.target, cmd.on), ("tab", "lights", False))
        self.assertEqual(p("éteins tout").target, "lights")               # jamais les prises (portable de Tof)
        self.assertEqual(p("allume les prises").target, "plugs")

    def test_vacuum(self):
        cmd = p("mentor aspirateur dans la cuisine")
        self.assertEqual((cmd.action, cmd.target, cmd.names), ("rooms", "v1", ["Cuisine"]))
        self.assertEqual(p("nettoie le séjour et la chambre").names, ["Séjour", "Chambre"])
        # plusieurs pièces de longueurs différentes : toutes gardées (« salle de bain » faisait oublier les autres)
        self.assertEqual(p("nettoie la cuisine et la salle de bain").names, ["Cuisine", "Salle de bain"])
        self.assertEqual(p("aspirateur dans le séjour la chambre et la salle de bain").names,
                         ["Séjour", "Chambre", "Salle de bain"])
        self.assertEqual(p("nettoie la salle de bain").names, ["Salle de bain"])
        self.assertEqual(p("lance l'aspirateur").names, ["start"])
        self.assertEqual(p("aspirateur pause").names, ["stop"])
        self.assertEqual(p("aspirateur rentre à la base").names, ["dock"])
        self.assertEqual(p("aspirateur où es-tu").names, ["locate"])
        self.assertEqual(p("allume la cuisine").action, "power")          # la lampe, pas la pièce

    def test_scene(self):
        self.assertEqual(p("scène bonne nuit").target, "sc1")
        self.assertEqual(p("lance cinéma").target, "sc2")

    def test_not_understood(self):
        for text, code in (("mentor", "empty"), ("allume le grille-pain", "unknown"), ("chevet", "missing_verb"),
                           ("éteins la prise", "ambiguous"), ("scène vacances", "unknown_scene")):
            with self.assertRaises(c.NotUnderstood, msg=text) as e:
                p(text)
            self.assertEqual(e.exception.code, code, text)

    def test_digits_in_names(self):
        """Vu chez Tof : « Lampe 1 », « Lampe 2 », « SM1 »… Vosk ne connaît pas « 2 »."""
        d = {"devices": [{"id": "a", "name": "Lampe 1", "tab": "lights", "brightness": 50},
                         {"id": "b", "name": "Lampe 2", "tab": "lights", "brightness": 50},
                         {"id": "c", "name": "Prise SM3", "tab": "plugs"}]}
        cat = c.Catalog.from_describe(d)
        self.assertEqual(cat.devices[1].words, ["lampe", "deux"])
        self.assertEqual(cat.devices[2].words, ["prise", "sm", "trois"])
        cmd = c.parse("allume la lampe deux", cat)
        self.assertEqual((cmd.action, cmd.target, cmd.on), ("power", "b", True))
        self.assertEqual(c.parse("éteins la lampe un", cat).target, "a")
        cmd = c.parse("mets la lampe deux à cinquante pour cent", cat)
        self.assertEqual((cmd.action, cmd.target, cmd.value), ("brightness", "b", 50))
        with self.assertRaises(c.NotUnderstood) as e:
            c.parse("allume la lampe", cat)
        self.assertEqual(e.exception.code, "ambiguous")
        self.assertIn("allume la lampe deux", c.grammar(cat))
        lexicon = c.vocabulary(cat) - {"sm"}
        self.assertEqual(c.unhearable(cat, lexicon), [("Prise SM3", ["sm"])])

    def test_incomplete(self):
        """Vu chez Tof : « Mentor allume le » … (pause) … « chevet »."""
        self.assertTrue(c.incomplete("allume le"))
        self.assertTrue(c.incomplete("mets la"))
        self.assertFalse(c.incomplete("allume le chevet"))
        self.assertFalse(c.incomplete("le"))
        self.assertFalse(c.incomplete("éteins toutes les lumières"))

    def test_euryclee_group(self):
        """Groupe de lumières d'Euryclée (« group:… ») : remplace les scènes Séjour / ambiance faites pour Alexa."""
        import copy
        d = copy.deepcopy(DESCRIBE)
        d["devices"] += [{"id": "group:abc", "name": "Séjour", "tab": "lights", "kind": "group", "brightness": 40},
                         {"id": "p9", "name": "Plafonnier séjour", "tab": "lights", "brightness": 40}]
        cat = c.Catalog.from_describe(d)
        for text, on in (("allume le séjour", True), ("éteins le séjour", False)):
            cmd = c.parse(text, cat)
            self.assertEqual((cmd.action, cmd.target, cmd.on), ("power", "group:abc", on), text)
        cmd = c.parse("mets le séjour à cinquante pour cent", cat)
        self.assertEqual((cmd.action, cmd.target, cmd.value), ("brightness", "group:abc", 50))
        self.assertEqual(c.parse("allume le plafonnier séjour", cat).target, "p9")
        self.assertEqual(c.parse("nettoie le séjour", cat).names, ["Séjour"])     # la pièce de l'aspirateur

    def test_only_controllable(self):
        with self.assertRaises(c.NotUnderstood):
            p("éteins la fenêtre")                                       # un capteur ne se commande pas


class QuestionTest(unittest.TestCase):
    """Questions (demande de Tof) — crainte de Tof : « allume la salle de bain » et « quelle température dans la
    salle de bain » ne doivent pas s'entrechoquer. Une question ne commande JAMAIS rien."""

    def test_temperature(self):
        for text in ("quelle température dans la salle de bain", "quelle est la température de la salle de bain",
                     "mentor il fait combien dans la salle de bain"):
            q = p(text)
            self.assertEqual((q.action, q.target, q.names), ("question", "temperature", ["t1"]), text)
        self.assertEqual(p("quelle température fait-il").names, [], "aucune pièce : tous les thermomètres")
        q = p("quelle humidité dans la chambre")
        self.assertEqual((q.target, q.names), ("humidity", ["t2"]), "le thermomètre, pas la prise chambre")

    def test_same_name_switch_and_sensor(self):
        cmd = p("allume la salle de bain")
        self.assertEqual((cmd.action, cmd.target, cmd.on), ("power", "s2", True), "la commande reste une commande")
        q = p("quelle température dans la salle de bain")
        self.assertEqual((q.action, q.names), ("question", ["t1"]))

    def test_open_closed(self):
        q = p("est-ce que la porte d'entrée est fermée")
        self.assertEqual((q.target, q.names, q.value), ("contact", ["z2"], 0))
        q = p("est-ce que la fenêtre chambre est ouverte")
        self.assertEqual((q.target, q.names, q.value), ("contact", ["z1"], 1))
        q = p("quelles fenêtres sont ouvertes")
        self.assertEqual((q.target, q.names), ("contact", []))
        self.assertEqual(p("qu'est-ce qui est ouvert").target, "contact")
        self.assertEqual((p("quel accès est ouvert").target, p("quel accès est ouvert").names), ("contact", []))

    def test_state_never_commands(self):
        q = p("est-ce que le chevet est éteint")
        self.assertEqual((q.action, q.target, q.names, q.value), ("question", "state", ["l2"], 0),
                         "« éteint » ne l'éteint pas : c'est une question")
        q = p("est-ce que le chevet est allumé")
        self.assertEqual((q.target, q.value), ("state", 1))
        self.assertEqual(p("quelles lumières sont allumées").target, "lights")
        self.assertEqual(p("qu'est-ce qui est allumé").target, "lights")
        with self.assertRaises(c.NotUnderstood) as e:
            p("est-ce que le grille-pain")
        self.assertEqual(e.exception.code, "unknown_question")

    def test_answers(self):
        """Phrases neutres (interface pas en français ; en français : test_french)."""
        from mentor import answers
        from mentor.i18n import tr
        old = answers.french_ui
        answers.french_ui = lambda: False
        self.addCleanup(setattr, answers, "french_ui", old)
        a = lambda text, d=DESCRIBE: answers.answer(p(text), d)
        deg = lambda n, t: tr("{name} : {t} degrés").format(name=n, t=t)
        self.assertEqual(a("quelle température dans la salle de bain"), (True, deg("Salle de bain", "21,4")))
        self.assertEqual(a("quelle température fait-il"),
                         (True, deg("Salle de bain", "21,4") + ", " + deg("Chambre", "19")))
        self.assertEqual(a("quelle humidité dans la chambre"),
                         (True, tr("{name} : {h} % d'humidité").format(name="Chambre", h="55")))
        self.assertEqual(a("est-ce que la porte d'entrée est fermée"),
                         (True, tr("{name} : c'est fermé").format(name="Porte d'entrée")))
        self.assertEqual(a("quelles fenêtres sont ouvertes"),
                         (True, tr("Ouvert : {names}").format(names="Fenêtre chambre")))
        self.assertEqual(a("est-ce que le chevet est allumé"), (True, tr("{name} : c'est éteint").format(name="Chevet")))
        self.assertEqual(a("quelles lumières sont allumées"),
                         (True, tr("Allumé : {names}").format(names="Plafonnier salon, Cuisine")))
        import copy
        d = copy.deepcopy(DESCRIBE)
        for dev in d["devices"]:
            if dev["id"] == "z1":
                dev["open"] = False
            if dev["id"] == "t1":
                dev["temperature"] = None
        self.assertEqual(a("qu'est-ce qui est ouvert", d), (True, tr("Tout est fermé")))
        self.assertEqual(a("quelle température dans la salle de bain", d),
                         (True, tr("{name} : pas encore de mesure").format(name="Salle de bain")))

    def test_grammar(self):
        g = c.grammar(CAT)
        for phrase in ("quelle température", "dans la salle de bain", "de la salle de bain", "est-ce que",
                       "la porte d'entrée", "est fermée", "quelles lumières sont allumées", "il fait combien"):
            self.assertIn(phrase, g, phrase)


class TuneModelTest(unittest.TestCase):
    def test_endpoints(self):
        import tempfile
        from mentor.backend import vosk
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "conf"))
        conf = os.path.join(d, "conf", "model.conf")
        with open(conf, "w") as f:
            f.write("--beam=13.0\n--endpoint.rule2.min-trailing-silence=0.5\n--endpoint.rule3.min-trailing-silence=1.0\n")
        self.assertTrue(vosk.tune_model(d))
        text = open(conf).read()
        self.assertIn("--beam=13.0", text)
        self.assertIn("--endpoint.rule2.min-trailing-silence=1.0", text)
        self.assertIn("--endpoint.rule4.min-trailing-silence=2.5", text)
        self.assertFalse(vosk.tune_model(d))                  # déjà réglé : rien ne change


class LocaleTest(unittest.TestCase):
    def test_comma_decimals(self):
        """Vu chez Tof : Vosk en français écrit « 1,000000 » ; chaque phrase était lue vide."""
        from mentor.backend import vosk
        raw = b'{"result" : [{"conf" : 1,000000, "end" : 1,350000, "start" : 0,810000, "word" : "mentor"}], ' \
              b'"text" : "mentor"}'
        self.assertEqual(vosk.Recognizer._parse(raw), ("mentor", [("mentor", 1.0, 0.81, 1.35)]))


class VocabularyTest(unittest.TestCase):
    def test_words(self):
        v = c.vocabulary(CAT)
        for w in ("mentor", "allume", "éteins", "chevet", "plafonnier", "porche", "séjour", "salle", "bain",
                  "vingt-cinq", "cinquante", "bonne", "nuit", "aspirateur"):
            self.assertIn(w, v, w)
        self.assertIn("fenêtre", v)                    # capteurs : dans la grammaire pour les QUESTIONS seulement
        g = c.grammar(CAT)
        for phrase in ("mentor", "allume le chevet", "éteins la prise chambre", "mets le salon", "à cinquante pour cent",
                       "l'entrée", "aspirateur dans la cuisine", "nettoie la salle de bain", "scène bonne nuit",
                       "éteins toutes les lumières"):
            self.assertIn(phrase, g, phrase)

    def test_unhearable(self):
        lexicon = c.vocabulary(CAT) - {"bandeau", "tv"}
        names = c.unhearable(CAT, lexicon)
        self.assertEqual(names, [("Bandeau TV", ["bandeau", "tv"])])
        self.assertEqual(c.words_of("L'entrée / Porche", {"entrée", "porche", "l'"}), ["l'", "entrée", "porche"])


class NoisyRoomTest(unittest.TestCase):
    """Vu chez Tof : télé allumée, « Mentor, éteins la cuisine » a éteint une PRISE. Au banc (fausse télé sous la
    voix) : les mots de la télé s'ajoutaient à la commande et la grammaire fermée inventait l'appareil."""

    def setUp(self):
        self.cat = c.Catalog.from_describe(DESCRIBE)

    def test_first_complete_command(self):
        p = lambda t: c.parse_first(t, self.cat)
        cmd = p("allume le chevet mets dans à trente")           # la télé continue après la commande
        self.assertEqual((cmd.action, cmd.target, cmd.on), ("power", "l2", True))
        cmd = p("éteins la prise chambre éteins entrée porche")
        self.assertEqual((cmd.action, cmd.target, cmd.on), ("power", "p2", False))
        cmd = p("mets le salon à cinquante pour cent")            # la suite précise : gardée
        self.assertEqual((cmd.action, cmd.value), ("brightness", 50))
        cmd = p("aspirateur dans la cuisine et la salle de bain")
        self.assertEqual(cmd.names, ["Cuisine", "Salle de bain"])
        with self.assertRaises(c.NotUnderstood):                 # le nombre manquait : pas le verbe de la télé
            p("mets le salon à allume le")
        cmd = p("mets le salon à cinquante pour cent tv dans la cuisine chevet entrée")   # vu au banc, télé
        self.assertEqual((cmd.action, cmd.target, cmd.value), ("brightness", "l1", 50))
        cmd = p("quelle température dans la chambre active")
        self.assertEqual(cmd.action, "question")
        with self.assertRaises(c.NotUnderstood):                 # une pièce demandée, pas comprise : pas TOUT
            p("aspirateur dans la la tv")
        with self.assertRaises(c.NotUnderstood):
            c.parse("aspirateur dans la la tv", self.cat)

    def test_confirmed_by_free_reading(self):
        import copy
        d = copy.deepcopy(DESCRIBE)
        d["devices"] += [{"id": "d1", "name": "Dégagement", "tab": "switches", "kind": "switch", "online": True},
                         {"id": "d2", "name": "Lampe 2", "tab": "lights", "kind": "light", "online": True}]
        cat = c.Catalog.from_describe(d)
        ok = lambda t, heard: c.confirmed(c.parse_first(t, cat), heard.split(), cat)
        self.assertTrue(ok("éteins la cuisine", "éteins la cuisine"))
        self.assertTrue(ok("éteins la cuisine", "il est à la cuisine"), "« éteins » relu « est » : pas contredit")
        self.assertFalse(ok("éteins la prise chambre", "et un la cuisine"), "la prise n'a pas été dite")
        self.assertFalse(ok("éteins la cuisine", "allume la cuisine"), "verbe contredit")
        self.assertFalse(ok("mets le salon à cinquante", "mets le salon à trente"), "nombre différent")
        self.assertTrue(ok("mets le salon à cinquante", "mais le salon à cinquante"))
        self.assertTrue(ok("aspirateur dans la cuisine", "aspirateur dans la cuisine"))
        self.assertFalse(ok("scène bonne nuit", "hommes et femmes et vraiment de l'article"))
        self.assertTrue(ok("quelle température dans la chambre", "il fera beau"), "une question ne commande rien")
        self.assertTrue(ok("allume le chevet", ""), "pas de relecture (commande tapée) : rien à vérifier")
        # vus chez Tof : « dégagement » rongé en « égagement » par le nettoyage des élisions ; « cuisine » → « usine »
        self.assertTrue(ok("allume le dégagement", "allume le dégagement"))
        self.assertTrue(ok("allume le dégagement", "le dégagement"))
        self.assertTrue(ok("éteins la cuisine", "le temps est usine"))
        self.assertTrue(ok("allume la lampe deux", "allume la lampe deux"))
        self.assertTrue(ok("allume l'entrée", "allume l'entrée"))
        self.assertFalse(ok("éteins la prise chambre", "le temps est usine"))
        self.assertTrue(ok("mets le salon à cinquante pour cent", "mais le salon a cinq ans pour cent"))
        self.assertFalse(ok("allume la salle de bain", "alle aux page"), "« alle » n'est pas « salle »")



class HuntTest(unittest.TestCase):
    """Chasse de décembre 2026 : jamais le CONTRAIRE de ce qui est demandé (chaque cas échouait sur la 0.9.2)."""

    def both(self, text):
        """Tapée (`parse`) et dite (`parse_first`)."""
        out = []
        for fn in (c.parse, c.parse_first):
            try:
                r = fn(c.typed(text), CAT)
                out.append((r.action, r.label, r.on if r.action != "brightness" else r.value, r.names))
            except c.NotUnderstood as e:
                out.append(e.code)
        self.assertEqual(out[0], out[1], text)
        return out[0]

    def test_vacuum_is_not_started_by_stop(self):
        for text, what in (("aspirateur pause", "stop"), ("mets l'aspirateur en pause", "stop"),
                           ("éteins l'aspirateur", "stop"), ("coupe l'aspirateur", "stop"),
                           ("aspirateur rentre à la base", "dock"), ("lance l'aspirateur", "start")):
            self.assertEqual(self.both(text)[3], [what], text)

    def test_twenty_is_not_the_x20(self):
        self.assertEqual(self.both("mets le salon à vingt")[:3], ("brightness", "Plafonnier salon", 20))
        self.assertEqual(self.both("mets le salon à vingt pour cent")[:3], ("brightness", "Plafonnier salon", 20))

    def test_percent_is_not_a_hundred(self):
        self.assertEqual(self.both("mets le salon à pour cent"), "missing_verb")
        self.assertEqual(self.both("mets le salon à cent pour cent")[2], 100)

    def test_tabs(self):
        self.assertEqual(self.both("éteins toutes les prises")[:2], ("tab", "plugs"))
        self.assertEqual(self.both("éteins toutes les lumières")[:2], ("tab", "lights"))
        self.assertEqual(self.both("éteins tous les interrupteurs")[:2], ("tab", "switches"))
        self.assertEqual(self.both("éteins les lumières de la cuisine")[:3], ("power", "Cuisine", False))

    def test_except_and_not(self):
        for text in ("coupe tout sauf la chambre", "n'allume pas le salon"):
            self.assertEqual(self.both(text), "unknown")
        self.assertFalse(c.confirmed(c.Command("tab", "lights", on=False), ["coupe", "tout", "sauf", "la"],
                                            CAT))

    def test_typed_punctuation(self):
        self.assertEqual(self.both("Allume le salon.")[:2], ("power", "Plafonnier salon"))
        self.assertEqual(self.both("Mets le salon à 45%")[2], 45)
        self.assertEqual(self.both("allume l’entrée !")[0], "outlet")


if __name__ == "__main__":
    unittest.main()
