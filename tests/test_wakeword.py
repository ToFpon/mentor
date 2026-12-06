"""« Mentor » dans une transcription libre (sherpa-onnx) : formes vues sur les enregistrements de Tof."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mentor.backend import commands, wakeword  # noqa: E402


class WakeWordTest(unittest.TestCase):
    def find(self, text):
        return wakeword.find(wakeword.words(text))

    def test_words(self):
        self.assertEqual(wakeword.words("Mentor, allume l’entrée."), ["mentor", "allume", "l'entrée"])
        self.assertEqual(wakeword.words("quelle température fait-il ?"), ["quelle", "température", "fait", "il"])

    def test_sure(self):
        self.assertEqual(self.find("Mentor allume l’ampoule C"), (0, 1, True))
        self.assertEqual(self.find("Mireille. Mentor éteint l’ampoule SM3"), (1, 2, True))
        self.assertEqual(self.find("Menteur allume le buffet."), (0, 1, True))

    def test_close_forms_of_tof(self):
        """Ce que Kroko a écrit pour la voix de Tof : réveil seulement avec une commande derrière."""
        for text in ("Montor étant l’ampoule C", "Lentor allume l’ampoule SM3", "Monteur éteint l’ampoule C",
                     "mon torse allume la salle à manger"):
            hit = self.find(text)
            self.assertIsNotNone(hit, text)
            self.assertFalse(hit[2], text)

    def test_not_a_call(self):
        for text in ("Il était une fois le petit chaperon rouge.", "maintenant, on me dit que ce n’est pas moi",
                     "c'est un menteur", "c'est le mentor de mon fils", "il ne faut pas mentir",
                     "il s'est cogné le menton", "le moteur est en panne"):
            self.assertIsNone(self.find(text), text)

    def test_looks_like_command(self):
        self.assertTrue(commands.looks_like_command(["allume", "la", "cuisine"]))
        self.assertTrue(commands.looks_like_command(["quelle", "température"]))
        self.assertFalse(commands.looks_like_command(["la"]))
        self.assertFalse(commands.looks_like_command(["c'est", "de", "l'avoir"]))


class OtherWordsTest(unittest.TestCase):
    """Choix de Tof : « Mentor » a trop de voisins ; « Athéna » ou « Lola » à la place (Préférences → Écoute)."""

    def tearDown(self):
        wakeword.set_word("mentor")

    def find(self, text):
        return wakeword.find(wakeword.words(text))

    def test_athena(self):
        wakeword.set_word("athena")
        self.assertEqual(commands.WAKE, "athéna", "le mot de la grammaire de Vosk suit")
        self.assertEqual(self.find("Athéna, allume la cuisine"), (0, 1, True))
        self.assertEqual(self.find("Bonsoir et bienvenue dans votre journée Téna, allume le porche")[2], False,
                         "« A » mangé par la télé : forme proche, il faut une commande derrière")
        for text in ("Il est parti à Athènes cet été", "la tienne a plus de charme", "il a atteint le sommet",
                     "attends à demain", "Mentor allume la cuisine", "maintenant on va manger"):
            self.assertIsNone(self.find(text), text)

    def test_lola(self):
        wakeword.set_word("lola")
        self.assertEqual(self.find("Lola, quelle température dans la chambre ?"), (0, 1, True))
        for text in ("Allo, la maison.", "Le loua est vendu.", "Verse l’eau là-dedans.", "Ola, doucement,",
                     "Voilà la lampe.", "c'est mon lolo"):
            hit = self.find(text)
            self.assertTrue(hit is None or not hit[2], text)

    def test_named(self):
        wakeword.set_word("athena")
        self.assertEqual(wakeword.named("Dites « Mentor », puis votre commande"), "Dites « Athéna », puis votre commande")
        self.assertEqual(wakeword.named("Say “Mentor”, then your command"), "Say “Athéna”, then your command")
        self.assertEqual(wakeword.named("Sagen Sie „Mentor“"), "Sagen Sie „Athéna“")
        self.assertEqual(wakeword.named("Mentor, allume « Cuisine »"), "Athéna, allume « Cuisine »")
        self.assertEqual(wakeword.named("Euryclée n'est pas lancée : Mentor ne peut rien commander"),
                         "Euryclée n'est pas lancée : Mentor ne peut rien commander", "le nom de l'appli reste")


if __name__ == "__main__":
    unittest.main()
