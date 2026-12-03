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
        self.assertNotIn("fenêtre", v)                                   # capteurs : pas dans la grammaire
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


if __name__ == "__main__":
    unittest.main()
