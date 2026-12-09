# Mentor

An offline voice assistant for the home, on GNOME, in GTK4 / libadwaita: say “Mentor”, then a short command, and
[Euryclée](https://github.com/ToFpon/tuya-dash) does it — lights, plugs, scenes — or
[Éole](https://github.com/ToFpon/eole) for the Xiaomi robot vacuum. Speech is
recognised on your computer with [Vosk](https://alphacephei.com/vosk/): nothing is sent to the Internet.

![Mentor](docs/captures/sombre.png)

- **Wake word “Mentor”**, then the command, in one breath or after the chime. Commands are in **French** for now:
  “Mentor, allume le chevet”, “mets le salon à cinquante pour cent”, “éteins toutes les lumières”, “aspirateur dans
  la cuisine”, “aspirateur, rentre à la base”, “scène bonne nuit”.
- **Made from your own devices**: Mentor reads the devices and scenes from Euryclée and the vacuum's rooms from Éole, and only
  listens for those words — accurate, and deaf to the TV and conversations. Part of a name is enough when it is clear
  (“le salon” for “Plafonnier salon”). “Éteins tout” means the lights only, never the plugs.
- **Names it cannot hear** (a word missing from the French model) are listed, to rename them in Euryclée.
- **Private**: Vosk and its small French model (48 MB) are downloaded once from their official sites, checksums
  verified, into `~/.local/share/mentor`.
- **In the background**: an icon in the top bar (microphone off / on, show, quit), started when you log in; closing
  the window only hides it. Euryclée (or Éole) is started in the background when a command needs it.
- **Listening orb** (can be switched off): a glowing orb at the bottom right of the screen while Mentor is in the
  background. Ribbons of light drift in it at rest, come alive with your voice when you say "Mentor", and the orb
  turns green when the command is done, red when it was not understood; hover it to read the last command. Its
  colours follow your theme. It disappears while the microphone is muted. Prefer words? Choose the **listening
  bubble** instead (Preferences → Listening): a line that waves with the microphone and the command received below.
- **Questions**: "Mentor, what's the temperature in the bathroom?", "is the front door closed?", "which lights are
  on?" — answered from Euryclée's sensors, read at that very moment. A question never switches anything.
- **Spoken replies** (can be switched off): Mentor says what it did ("Bedside lamp on"), or why it didn't work,
  with the natural French voice "siwis" of [Piper](https://github.com/rhasspy/piper), offline. Install it from
  Preferences → Listening (89 MB, checksums verified); espeak-ng's robotic voice until then. Always, or only when
  something fails; its own volume. Listening is paused while it speaks: Mentor never hears itself.
- **Enhanced listening** (recommended): [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) with the French
  [Kroko](https://huggingface.co/Banafo/Kroko-ASR) model spots "Mentor" and double-checks every command; much better
  with a deep, husky or breathy voice and with the TV on, never another action. Install it from Preferences →
  Listening (87 MB, checksums verified); Vosk alone until then.
- **Wake word of your choice**: "Mentor", "Athéna" (fewer look-alikes in French, the best in our measurements) or
  "Lola" (Preferences → Listening).
- Recent commands with what was heard and what was done, examples made from your devices, a field to type a command,
  wake-word strictness, microphone choice, sounds and notifications.

Website: https://tofmicro.pages-perso.free.fr/Mentor/

## Install

Ubuntu 24.04 / 26.04, Zorin OS 18, Linux Mint 22 (Euryclée is needed):

```sh
sudo add-apt-repository ppa:nourpon/mentor
sudo apt update && sudo apt install mentor
```

Other Debian-based distributions (Debian 13…): the .deb of the GitHub Releases, `sudo apt install ./mentor_*_all.deb`.

From the sources: `bin/mentor` (needs python3-gi, GTK 4.14, libadwaita 1.5, GStreamer with pulsesrc).

## License

GPL-3.0-or-later. Vosk (Alpha Cephei): Apache-2.0, downloaded separately. sherpa-onnx (k2-fsa): Apache-2.0, and
the Kroko French model (Banafo): CC-BY-SA, downloaded separately. Piper (Michael Hansen): MIT, downloaded
separately; voice "siwis" trained on the SIWIS French Speech Synthesis Database (University of Edinburgh),
CC-BY 4.0.

---

# Mentor (français)

Un assistant vocal hors ligne pour la maison, sous GNOME, en GTK4 / libadwaita : dites « Mentor », puis une courte
commande, et [Euryclée](https://github.com/ToFpon/tuya-dash) l'exécute — lumières, prises, scènes — ou
[Éole](https://github.com/ToFpon/eole) pour l'aspirateur robot Xiaomi. La voix est reconnue sur votre ordinateur avec [Vosk](https://alphacephei.com/vosk/) : rien ne part sur
Internet.

- **Mot d'activation « Mentor »**, puis la commande, d'une traite ou après le son. En français : « Mentor, allume le
  chevet », « mets le salon à cinquante pour cent », « éteins toutes les lumières », « aspirateur dans la cuisine »,
  « aspirateur, rentre à la base », « scène bonne nuit ».
- **Fait avec vos appareils** : Mentor lit les appareils et les scènes d'Euryclée, les pièces de l'aspirateur d'Éole, et
  n'écoute que ces mots-là — précis, et sourd à la télé et aux conversations. Une partie du nom suffit quand elle est
  claire (« le salon » pour « Plafonnier salon »). « Éteins tout » = les lumières seulement, jamais les prises.
- **Les noms qu'il ne peut pas entendre** (un mot absent du modèle français) sont listés, pour les renommer dans
  Euryclée.
- **Privé** : Vosk et son petit modèle français (48 Mo) sont téléchargés une fois depuis leurs sites officiels,
  empreintes vérifiées, dans `~/.local/share/mentor`.
- **En arrière-plan** : une icône dans la barre du haut (couper / rouvrir le micro, afficher, quitter), lancé à
  l'ouverture de session ; fermer la fenêtre la cache seulement. Euryclée est lancée en arrière-plan quand une
  commande en a besoin.
- **Orbe d'écoute** (désactivable) : une orbe lumineuse en bas à droite de l'écran quand Mentor est en
  arrière-plan. Des rubans de lumière y ondulent au repos, s'animent avec votre voix quand vous dites « Mentor »,
  et l'orbe passe au vert quand la commande est faite, au rouge quand elle n'est pas comprise ; au survol, la
  dernière commande. Ses couleurs suivent votre thème. Elle disparaît tant que le micro est coupé. Vous préférez
  les mots ? Choisissez la **bulle d'écoute** (Préférences → Écoute) : une ligne qui ondule au son du micro et,
  dessous, la commande reçue.
- **Questions** : « Mentor, quelle température dans la salle de bain ? », « est-ce que la porte d'entrée est
  fermée ? », « quelles lumières sont allumées ? » — réponse d'après les capteurs d'Euryclée, lus au moment même.
  Une question ne commande jamais rien.
- **Réponse à voix haute** (désactivable) : Mentor dit ce qu'il a fait (« Chevet allumé ») ou pourquoi ça n'a pas
  marché, avec la voix française naturelle « siwis » de [Piper](https://github.com/rhasspy/piper), hors ligne. À
  installer depuis Préférences → Écoute (89 Mo, empreintes vérifiées) ; la voix robotique d'espeak-ng en attendant.
  Toujours, ou seulement quand ça rate ; son propre volume. L'écoute est coupée pendant qu'il parle : Mentor ne
  s'entend jamais lui-même.
- **Écoute améliorée** (conseillée) : [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) avec le modèle français
  [Kroko](https://huggingface.co/Banafo/Kroko-ASR) repère « Mentor » et contrôle chaque commande ; bien meilleure avec
  une voix grave, cassée ou soufflée et avec la télé, jamais une autre action. À installer depuis Préférences →
  Écoute (87 Mo, empreintes vérifiées) ; Vosk seul en attendant.
- **Mot d'activation au choix** : « Mentor », « Athéna » (moins de voisins en français, le meilleur de nos mesures)
  ou « Lola » (Préférences → Écoute).
- Dernières commandes avec ce qui a été entendu et fait, exemples faits avec vos appareils, champ pour taper une
  commande, sévérité du mot d'activation, choix du micro, sons et notifications.

| Clair | Installation | Écoute |
|---|---|---|
| ![Clair](docs/captures/clair.png) | ![Installation](docs/captures/installation.png) | ![Écoute](docs/captures/ecoute.png) |

```sh
sudo add-apt-repository ppa:nourpon/mentor
sudo apt update && sudo apt install mentor
```

Licence : GPL-3.0 ou plus récente. Vosk (Alpha Cephei) : Apache-2.0, téléchargé à part. sherpa-onnx (k2-fsa) :
Apache-2.0, et le modèle français Kroko (Banafo) : CC-BY-SA, téléchargés à part. Piper (Michael Hansen) :
MIT, téléchargé à part ; voix « siwis » entraînée sur la SIWIS French Speech Synthesis Database (université
d'Édimbourg), CC-BY 4.0.
