"""Genre des noms de la maison et phrases accordées (idée de Tof : « Cuisine allumé », c'est moche)."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from mentor import answers  # noqa: E402
from mentor.backend import commands as c  # noqa: E402
from mentor.backend import french  # noqa: E402
from samples import DESCRIBE  # noqa: E402


class GenderTest(unittest.TestCase):
    def test_names_of_tof(self):
        for name, want in (("Cuisine", "la cuisine"), ("Chevet", "le chevet"), ("Lampe 1", "la lampe 1"),
                           ("Salle de bain", "la salle de bain"), ("Porte d'entrée", "la porte d'entrée"),
                           ("Entrée", "l'entrée"), ("Plafonnier salon", "le plafonnier salon"),
                           ("Séjour", "le séjour"), ("Pergola", "la pergola"), ("Toilettes", "les toilettes"),
                           ("WC", "le WC"), ("Hall", "le hall"), ("Inter E/C", "l'inter E/C"),
                           ("Prise portable", "la prise portable"), ("Bandeau TV", "le bandeau TV")):
            self.assertEqual(french.article(name), want, name)
        self.assertIsNone(french.article("SM1"))
        self.assertIsNone(french.article("Xiaomi X20+"))

    def test_sentences(self):
        self.assertEqual(french.state("Cuisine", "allumé"), "La cuisine est allumée")
        self.assertEqual(french.state("Chevet", "éteint"), "Le chevet est éteint")
        self.assertEqual(french.state("Toilettes", "allumé"), "Les toilettes sont allumées")
        self.assertEqual(french.state("Porte d'entrée", "fermé"), "La porte d'entrée est fermée")
        self.assertEqual(french.state("SM1", "allumé"), "SM1 : c'est allumé", "genre inconnu : neutre")
        self.assertEqual(french.contracted("dans", "Salle de bain"), "dans la salle de bain")
        self.assertEqual(french.contracted("de", "Salon"), "du salon")
        self.assertEqual(french.contracted("de", "Entrée"), "de l'entrée")

    def test_grammar_one_article(self):
        """Genre connu : le seul bon article pour Vosk (moins de choix) ; inconnu : tous, comme avant."""
        self.assertEqual(c._with_articles(["cuisine"]), {"cuisine", "la cuisine"})
        self.assertEqual(c._with_articles(["entrée"]), {"entrée", "l'entrée"})
        self.assertIn("le sm", c._with_articles(["sm"]))
        self.assertIn("la sm", c._with_articles(["sm"]))


class FrenchAnswersTest(unittest.TestCase):
    def setUp(self):
        self.old = answers.french_ui
        answers.french_ui = lambda: True
        self.cat = c.Catalog.from_describe(DESCRIBE)

    def tearDown(self):
        answers.french_ui = self.old

    def p(self, text):
        return c.parse(text, self.cat)

    def test_commands(self):
        d = answers.done_text
        self.assertEqual(d(self.p("allume la cuisine"), "« Cuisine » allumé"), "La cuisine est allumée")
        self.assertEqual(d(self.p("éteins le chevet"), ""), "Le chevet est éteint")
        self.assertEqual(d(self.p("allume le porche"), ""), "Le porche est allumé", "une touche : son nom")
        self.assertEqual(d(self.p("mets le chevet à cinquante pour cent"), ""), "Le chevet est à 50 %")
        self.assertEqual(d(self.p("nettoie la cuisine et le séjour"), ""),
                         "L'aspirateur part nettoyer le séjour et la cuisine")
        self.assertEqual(d(self.p("scène bonne nuit"), ""), "Scène Bonne nuit lancée")
        cmd = self.p("éteins la cuisine")
        cmd.impulse = True
        self.assertEqual(d(cmd, ""), "J'ai actionné le télérupteur de la cuisine")

    def test_questions(self):
        a = lambda text: answers.answer(self.p(text), DESCRIBE)[1]
        self.assertEqual(a("quelle température dans la salle de bain"), "Il fait 21,4 degrés dans la salle de bain")
        self.assertEqual(a("quelle température fait-il"),
                         "21,4 degrés dans la salle de bain, 19 degrés dans la chambre")
        self.assertEqual(a("quelle humidité dans la chambre"), "55 % d'humidité dans la chambre")
        self.assertEqual(a("est-ce que la porte d'entrée est fermée"), "La porte d'entrée est fermée")
        self.assertEqual(a("quelles fenêtres sont ouvertes"), "La fenêtre chambre est ouverte")
        self.assertEqual(a("est-ce que le chevet est allumé"), "Le chevet est éteint")

    def test_spoken_short(self):
        """Demande de Tof, à l'usage : la voix répond court (l'historique garde la phrase complète)."""
        for text in ("allume la cuisine", "éteins le chevet", "allume le porche", "mets le chevet à cinquante",
                     "nettoie la cuisine et le séjour"):
            self.assertIn(answers.spoken_done(self.p(text), "…"), ("OK", "D'accord"), text)
        cmd = self.p("éteins la cuisine")
        cmd.impulse = True
        self.assertIn(answers.spoken_done(cmd, "…"), ("OK", "D'accord"), "télérupteur aussi")
        self.assertEqual(answers.spoken_done(self.p("scène bonne nuit"), "…"), "Scène Bonne nuit activée")
        self.assertIn(answers.spoken_failure("unknown", "", "…"), ("Je n'ai pas compris", "Peux-tu répéter ?"))
        self.assertEqual(answers.spoken_failure("ambiguous", "Lampe 1, Lampe 2", "…"), "Quelle lampe ?")
        self.assertEqual(answers.spoken_failure("ambiguous", "Plafonnier salon, Plafonnier cuisine", "…"),
                         "Quel plafonnier ?")
        self.assertEqual(answers.spoken_failure("ambiguous", "Chevet, SM1", "…"), "Lequel ?")
        self.assertEqual(answers.spoken_failure("not_dimmable", "Prise", "« Prise » ne règle pas sa luminosité"),
                         "« Prise » ne règle pas sa luminosité")
        from mentor.backend import voice
        self.assertEqual(voice.spoken("Peux-tu répéter ?"), "Peux-tu répéter ?")

    def test_which_doors_are_open(self):
        """Demande de Tof : « quel accès est ouvert ? » → lesquels."""
        import copy
        d = copy.deepcopy(DESCRIBE)
        for dev in d["devices"]:
            if dev["id"] == "z2":
                dev["open"] = True
        self.assertEqual(answers.answer(self.p("quel accès est ouvert"), d)[1],
                         "La fenêtre chambre et la porte d'entrée sont ouvertes")
        self.assertEqual(answers.answer(self.p("quel accès est ouvert"), DESCRIBE)[1], "La fenêtre chambre est ouverte")

    def test_other_languages_unchanged(self):
        answers.french_ui = lambda: False
        self.assertEqual(answers.done_text(self.p("allume la cuisine"), "“Kitchen” on"), "“Kitchen” on")


if __name__ == "__main__":
    unittest.main()
