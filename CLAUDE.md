# Mentor — notes de travail

Assistant vocal HORS LIGNE pour piloter la maison, en GTK4 / libadwaita, en Python, dans la famille d'Odysseus,
Ithaca, Nausicaa, Calypso, Télémaque, Sirène, Argos, Éos, Phémios et Euryclée (même ossature, reprise d'Euryclée et
de Sirène). Idée de Tof (« par curiosité »). Appli À PART : elle commande les appareils PAR Euryclée (D-Bus), et
l'aspirateur PAR Éole (ToFpon/eole, depuis décembre 2026), jamais directement. Nom : Mentor, dont Athéna prend les traits pour guider Télémaque ; icône = sa chouette, tons olive.

## Règles

- Répondre à Tof en français, tutoiement, avis francs. Messages de commit en français.
- Dossiers des dépôts chez Tof (la casse compte) : ~/argos, ~/Calypso, ~/Ithaca, ~/Nausicaa, ~/Odysseus, ~/Sirene,
  ~/Telemaque, ~/Eos, ~/Phemios, ~/tuya-dash, ~/mentor (cloné par `git clone https://github.com/ToFpon/mentor
  ~/mentor`). Toujours donner les commandes complètes, `git pull` compris.
- Cible : Zorin OS 18.1 (Ubuntu 24.04, GNOME 46, X11, GTK 4.14, libadwaita 1.5, GStreamer 1.24, Python 3.12). Pas
  d'API plus récente (pas d'Adw.Dialog, Adw.AlertDialog, Adw.Spinner…).
- Paquets apt, avec une entorse (comme yt-dlp dans Phémios), étendue ensuite à la voix (Piper + « siwis », voir
  RÉPONSE À VOIX HAUTE, même principe) : Vosk (bibliothèque officielle 0.3.45) et le petit
  modèle français (vosk-model-small-fr-0.22) téléchargés par Mentor dans ~/.local/share/mentor, empreintes SHA-256
  FIGÉES dans `backend/vosk.py`. Choix fait avec Tof : Vosk plutôt que Whisper (écoute continue, grammaire fermée,
  peu de calcul, pas de transcription inventée sur le silence, rien à compiler).
- Travail directement sur main. Publier seulement sur « on publie ».
- Le `python3` du bac à sable n'a pas `gi` : utiliser `python3.12`.
- Tout texte visible passe par `tr()` / `ntr()`. Après modification : `python3.12 tools/update-pot.py`, compléter
  `data/locale/en.po` et `de.po`, puis `msgfmt -c --statistics` et `msgcmp`. Les EXEMPLES de phrases à dire
  (« Mentor, allume … ») restent en français dans toutes les langues : les commandes sont en français.
- Dialogues : de vraies fenêtres. Thème du système : `data/base.css` ne fait que de la mise en page.
- Fonctionnalités dans `mentor/features.py` (sounds, voice, notify, bubble — orbe ou bulle —, tray), consultées au moment de l'usage.
- Toute fonction passée à `idle_add` / `timeout_add` renvoie False (sauf répétition voulue).

## Architecture

- `backend/vosk.py` : Vosk par ctypes (pas le module Python `vosk`, qui tire requests, tqdm…), `Model`,
  `Recognizer` TOUJOURS avec une grammaire (JSON en `ensure_ascii=False` : « \\u00e9teins » est ignoré par Vosk),
  mots avec confiance. `model_words` : vocabulaire du modèle lu dans la table des symboles de graph/Gr.fst (format
  binaire d'OpenFst, sans OpenFst ; 135 774 mots, 0,2 s) → noms inaudibles.
- `backend/commands.py` (pur, `test_commands`) : `Catalog.from_describe` (Describe d'Euryclée : appareils des
  onglets lights / switches / plugs et leurs touches, aspirateurs et pièces, scènes), `grammar` = MORCEAUX de phrases
  que Vosk enchaîne (« mentor » + « mets le salon » + « à cinquante pour cent ») — MESURÉ avec espeak-ng : mots en
  vrac = erreurs sur les nombres et les pièces (« allume les mets »), morceaux = 10 / 10 ; articles le / la / l'
  (élision = UN mot dans le modèle : « l'aspirateur », `base`), « les » seulement pour un nom au pluriel, nombres de 5
  en 5 seulement (`GRAMMAR_NUMBERS`). `parse` : aspirateur (mot, nom, ou verbe à lui) → pièces / pause / base / où ;
  « scène X » ; appareil (tous les mots importants, sinon une partie sans ambiguïté, une touche nommée l'emporte) +
  dernier verbe dit / nombre (luminosité) ; onglet (« éteins tout » = LUMIÈRES seulement : la prise du portable de
  Tof gère sa charge) ; « lance X » = scène. `NotUnderstood(code)` → message en clair (`app.reason_text`).
  `unhearable` : noms dont un mot manque au modèle. Chiffres des noms dits en mots (vu chez Tof : « Lampe 2 »,
  « SM1 », « CH3 », « X20 » — Vosk ne connaît que des mots) : `words_of` → « lampe deux », « sm un », « x vingt » ;
  la partie lettres d'un code (« sm », « ch ») reste signalée. Le nombre d'une luminosité est cherché HORS des mots
  du nom (« allume la lampe deux » ≠ 2 %) ; « un » / « une » ne sont plus des mots de liaison (« Lampe 1 »).
  Découpage des phrases (`vosk.tune_model`, à l'installation et au chargement) : conf/model.conf du modèle passé
  de 0,5 / 1,0 / 2,0 s à 1,0 / 1,5 / 2,5 s de silence (`ENDPOINTS`) — vu chez Tof : « Mentor, allume le…
  (respiration) … chevet » coupé avant la fin ; Vosk 0.3.45 n'a pas d'API pour ça (set_endpointer_delays : 0.3.47).
  Tests : 2,5 s de silence après chaque phrase d'espeak (sinon la phrase déborde sur le test suivant).
  Journal de Kaldi au niveau -2 (erreurs) : à -1, un avertissement par morceau de grammaire contenant un mot inconnu.
- QUESTIONS (demande de Tof, qui craignait que « allume la salle de bain » et « quelle température dans la salle de
  bain » s'entrechoquent) : `commands._question`, testé AVANT tout le reste dès qu'un mot de question est dit
  (`QUESTION` : quelle, combien, est-ce, est, sont…) — une question ne commande JAMAIS rien, et une question pas
  comprise → « Je n'ai pas compris la question » (pas de repli sur les commandes). Sortes : temperature / humidity
  (thermomètres `Catalog.climates`, aucun nommé = tous), contact (`Catalog.contacts` ; nommé : « c'est ouvert /
  fermé », sinon la liste des ouverts), state (lampe nommée ; aussi quand la fin « est éteint » est perdue, vu avec
  espeak), lights (« quelles lumières sont allumées »). Seuls les CAPTEURS répondent aux questions de température
  / d'ouverture : l'interrupteur « Salle de bain » et le thermomètre « Salle de bain » ne se gênent pas (testé).
  Grammaire : morceaux de questions + noms des capteurs (« dans la salle de bain », « de la chambre »…). ESSAYÉ ET
  RETIRÉ : des phrases entières « le chevet est éteint » → elles faisaient concurrence aux commandes (« aspirateur
  dans la cuisine » entendu « … dans la allumé »). Réponse : `app._answered` relit Describe AU MOMENT de la question
  (valeurs fraîches), `answers.answer` (phrases neutres en genre : « Porte d'entrée : c'est fermé », « Salle de
  bain : 21,4 degrés »), dite même en « seulement quand ça rate » (`say(question=True)`). Euryclée (0.8.0+) met
  temperature / humidity / open / impulse dans Describe. Testé : `QuestionTest`, `test_spoken_questions` (espeak :
  questions et commandes sur le même nom, mélangées), `commandes_tapees` d'ui_smoke (aucun appel hors Describe).
  Limite : la toute première phrase d'un écouteur neuf perd parfois un mot (déjà le cas avant, vu en test).
- GENRE DES NOMS (idée de Tof : « « Cuisine » allumé », c'est moche ; pièce particulière chez lui : pergola) :
  `backend/french.py` = dictionnaire des pièces et objets de la maison (`WORDS` : genre, pluriel ; h aspiré), genre
  d'un nom = celui de son PREMIER mot connu (« Lampe salon » → la lampe, « Plafonnier salon » → le) ; inconnu
  (« SM1 », « Xiaomi X20+ ») → None, tournure neutre (« SM1 : c'est allumé »). Sert : (1) aux phrases, en interface
  FRANÇAISE seulement (`answers.french_ui`) — réponses aux questions (« Il fait 21,4 degrés dans la salle de bain »,
  « La porte d'entrée est fermée ») et compte rendu des commandes fait par MENTOR (`answers.done_text` : « La cuisine
  est allumée », « Le chevet est à 50 % », « L'aspirateur part nettoyer le séjour et la cuisine », « J'ai actionné
  le télérupteur de la cuisine » d'après `impulse` / `impulse_outlets` du Describe d'Euryclée) ; échec ou autre
  langue : message d'Euryclée tel quel ; (2) à la grammaire de Vosk : genre connu → le SEUL bon article (« la
  cuisine », « l'entrée ») au lieu de le / la / les (moins de choix) ; vraie reconnaissance (espeak) inchangée,
  deux passages. Testé : `test_french`. Ordre des pièces de l'aspirateur = celui de la carte (comme avant).
- VOIX COURTE (demande de Tof, à l'usage : les phrases complètes lassaient) : `_result(…, spoken=)` — l'historique,
  l'orbe et les notifications gardent la phrase complète, la VOIX dit `answers.spoken_done` (« OK » / « D'accord »
  au hasard pour lumières, interrupteurs, télérupteurs, luminosité, aspirateur ; « Scène X activée ») ou
  `spoken_failure` (pas compris : « Je n'ai pas compris » / « Peux-tu répéter ? » ; ambigu : « Quelle lampe ? »
  d'après le premier mot commun et son genre, sinon « Lequel ? » ; autres refus et échecs d'Euryclée : le message).
  Questions : réponse entière. `voice.spoken` n'ajoute pas de point après « ? » / « ! ». Portes : « quel accès est
  ouvert ? » (accès, ouverture) → la liste, « La fenêtre chambre et la porte d'entrée sont ouvertes ». Aspirateur :
  TOUTES les pièces dites en entier (avant, « la cuisine et la salle de bain » ne gardait que la plus longue).
  Testé : `test_spoken_short`, `test_which_doors_are_open`, `test_vacuum`, `test_spoken_several_rooms` (espeak).
- `backend/listener.py` : DEUX écouteurs Vosk qui entendent TOUT, en continu, sur une horloge commune (secondes de
  son reçues, décalée de la création de chacun) : (1) « mentor » seul (grammaire ["mentor", "[unk]"]), (2) les
  commandes (grammaire des appareils, « mentor » compris : sinon il avalait le verbe qui suit). Vu chez Tof (`mentor.probe`) : avec UNE grammaire, « mentor »
  était pris pour « l'inter » (un mot de ses appareils), rien ne se passait ; seul, il est reconnu (0,63). Essai
  intermédiaire écarté : rejouer le son qui suit « mentor » à un écouteur remis à zéro (« allume le chambre » pour
  « chevet » : pas adapté à la voix). Phrase de (1) avec « mentor » (confiance ≥ seuil : strict 0,55 / normal 0,3 /
  souple 0,15) → la commande = les mots de (2) qui commencent APRÈS la fin de « mentor » (on attend — en SON traité, 3 s, pas à l'horloge : un
  processeur plus lent que le temps réel faisait abandonner trop tôt — que (2) ait rendu
  sa phrase JUSQU'À SON DERNIER MOT, `_utt_end`, 1,5 s au plus — vu chez Tof : il rendait d'abord le seul son de
  « mentor », « allume le » était perdu) ; aucun → « wake », (2) écoute `follow_s` secondes, sa première phrase
  non vide = la commande. Commande incomplète (`commands.incomplete` : « allume le », pause, « … chevet », vu chez
  Tof) : l'application garde le début (`_prefix`, `follow_s`) et `keep_awake` laisse l'écoute ouverte pour la suite.
  SECONDE LECTURE (`_second_reading`) : ça n'a pas suffi chez Tof (écouteurs neufs, 0 s de retard, 0 morceau perdu,
  toujours « mot d'activation : — » sur sa voix, crêtes 0,08 à 0,41). Une phrase finie SANS aucun mot reconnu mais où
  l'on a parlé (crête ≥ `SECOND_PEAK` 0,03) est relue en entier par des écouteurs neufs, comme mentor.probe (qui
  comprend ces mêmes sons) : « mentor » trouvé → le son qui suit relu par l'écouteur des commandes (+ 2 s de silence).
  Test : `test_second_reading`. Filet de sécurité gardé ; la VRAIE cause était la langue (voir PIÈGE ci-dessous).
  NOTE : un écouteur qui ne trouve aucun de ses mots ne termine pas toujours sa phrase (règle 4 : 2,5 s de silence).
  Jamais de « rien » silencieux (vu chez Tof : rien ne se passait, historique vide) : « Mentor » seul puis rien, ou
  une commande incomplète puis rien → une ligne dans « Dernières commandes » (étape `jamais_rien` d'ui_smoke). Sans « mentor » : rien. « heard » (texte, confiance) → ligne « Entendu : … » de la fenêtre.
  `MENTOR_DEBUG=1` : chaque phrase de (1) et (2) avec la confiance de chaque mot, crête du micro, gain, dernière
  phrase dans ~/.cache/mentor/derniere-phrase.wav. Gain automatique COUPÉ par défaut (`MENTOR_GAIN=1`) : il
  amplifiait le souffle ×20 entre deux phrases, et chez Tof (crête 0,15) Vosk ne reconnaissait plus rien — reproduit
  avec espeak + souffle ; réactivé, il n'amplifie qu'une voix (crête ≥ 0,02). Une exception dans le
  fil devient un « error ». `flush` (tests) attend la fin du traitement.
- FAUSSES ALERTES (vu chez Tof : une lumière allumée en pleine conversation, « assez drôle ») : la grammaire
  ["mentor", "[unk]"] range tout son en « m…t… » dans « mentor », confiance 1,00 comprise — MESURÉ : 10 phrases de
  conversation sur 10 déclenchaient une commande (« maintenant », « mon tort », « monte », « moteur », « mais enfin »,
  et même « allume la cuisine s'il te plaît » sans « Mentor »). La confiance de Vosk n'y peut rien. Vérification
  `Listener._confirmed` : le son du mot (historique `_hist`, indépendant des coupures de phrases — une pause
  juste avant « Mentor » coupait le mot en deux) relu par un décodeur LIBRE (`_free`, tout le vocabulaire, gardé
  prêt : 0,1 s) doit donner un mot de `WAKE_ALIKES` (la voix de Tof y donne « menteur ») ; précédé d'un déterminant
  (« un menteur », « le mentor de mon fils ») : refusé ; Strict seulement : aucun mot relu dans les 0,35 s d'avant
  (`first_word`). Fin de « mentor » prise sur le décodeur libre (l'écouteur 1 l'étirait sur « allume » : « le
  chevet » seul) et « mentor » remis dans la grammaire des commandes (sans lui, l'écouteur 2 avalait le verbe).
  Banc (voix Piper, 25 phrases de conversation × 4, 11 commandes × 4) : 3 alertes / 100 (« mon oncle est mentor dans
  une école » : le vrai mot ; 0 en Strict), 0 commande ratée, la phrase enregistrée de Tof comprise. Tests de vraie
  reconnaissance passés d'espeak (voix robotique : « Mentor » relu « hum ») à Piper siwis, bruit de synthèse à 0
  (`tests/voices.py`, sinon chaque synthèse diffère) : `test_conversation_does_not_trigger`,
  `test_wake_after_someone_speaks`, `test_strict_needs_start_of_phrase`.
- TÉLÉ À CÔTÉ (vu chez Tof : « Mentor ne comprend plus grand-chose », et « éteins la cuisine » a éteint une PRISE).
  Banc : `voices.tv` (présentateur espeak, voix d'homme, qui ne se tait jamais) sous les commandes (Piper), à -12 /
  -6 / 0 dB. Avant : à -12 dB, 3 bonnes, 2 MAUVAISES actions, 5 rien. Deux causes : la phrase ne finit jamais (pas
  de silence) → les mots de la télé s'ajoutent (« allume le chevet MET DANS À TRENTE », et `_last_verb` : le dernier
  verbe gagnait) ; la grammaire fermée range ce qu'elle entend mal dans un nom d'appareil. Corrigé :
  `commands.parse_first` (commande dite = première forme complète, prolongée tant que la suite la précise —
  « à cinquante pour cent », « et la salle de bain », « lampe » → « lampe deux » ; un nouveau verbe / mot de question
  arrête) ; `commands.confirmed` (le décodeur libre relit le son de la commande, événement « verify » du Listener juste
  avant « command » : un mot du nom de l'appareil / de la pièce / de la scène doit y être, le nombre d'une luminosité
  aussi, et le verbe ne doit pas être CONTREDIT — « éteins » après « Mentor » est souvent relu « est ») → sinon
  « Pas bien entendu … : rien fait », la voix dit « Peux-tu répéter ? ». Commandes tapées : pas de relecture.
  PIÈGE vu chez Tof (« allume le dégagement » relu tel quel et refusé) : l'élision retirée par `lstrip("ld'")`
  rongeait tout nom commençant par d / l (« égagement ») → seulement ce qui suit l'apostrophe. Mots presque pareils
  acceptés (`_stem_match` : 4 premières lettres, ou distance d'édition ≤ un tiers : « cuisine » relu « usine »).
  « aspirateur dans la [incompris] » : rien (avant : TOUT le ménage). « Mentor » sous la télé : « Men|tor » relu en
  deux mots (« présent tort ») accepté (`TOR_PARTS` / `MEN_ENDS`), possessifs retirés de `DETERMINERS` (le « mon » de
  la télé juste avant). Hypothèses suivantes du décodeur libre (`ALTERNATIVES`, `Recognizer.alternatives`) : aucun
  gain mesuré, gardées. Après : sans télé 10/10 ; -12 dB 6 bonnes, 0 mauvaise ; -6 / 0 dB : rien (une question au
  plus, sans action). Testé : `NoisyRoomTest`, `test_tv_never_wrong_action`. Limite assumée : télé forte = parler
  plus fort ou plus près du micro (comme les enceintes connectées).
- `backend/audio.py` : GStreamer `pulsesrc client-name=Mentor ! … S16LE mono 16 kHz ! appsink`, morceaux de 0,1 s,
  niveau ; `MENTOR_AUDIO_FILE` = un fichier à la place du micro (tests, captures ; silence ajouté à la fin).
  `sources()` : micros (GstDeviceMonitor).
- `backend/installer.py` : téléchargement (User-Agent, progression), SHA-256 vérifiée, décompression (chemins
  piégés refusés), mise en place d'un coup ; `MENTOR_DOWNLOAD_BASE` (tests).
- `backend/euryclee.py` : client de `io.github.euryclee.Control` (voir euryclee/control.py), présence suivie
  (bus_watch_name), lancement `euryclee --background` (`MENTOR_EURYCLEE_CMD` pour les tests, pid gardé).
- ÉOLE (décembre 2026 : l'aspirateur quitte Euryclée, qui répond désormais « L'aspirateur est maintenant dans Éole ») :
  `backend/euryclee.Eole` = même client, autres noms (io.github.eole.Eole, /io/github/eole/Eole/Control,
  io.github.eole.Control, `eole --background`, `MENTOR_EOLE_CMD`) — mêmes méthodes (Describe → « vacuums »,
  Vacuum, VacuumRooms). `app.merged_describe` : appareils / scènes d'Euryclée + aspirateurs d'Éole (ceux d'une
  ancienne Euryclée si Éole n'en a pas), chaque description gardée à part (`_described`). Commandes « vacuum » /
  « rooms » (`VACUUM_ACTIONS`) → `_vacuum_client` : Éole si présente ou installée (lancée, commande gardée 15 s,
  `_pending` porte le service attendu), sinon Euryclée (avant sa 1.0.0). Phrase pas comprise alors qu'Éole est
  installée mais jamais décrite → Éole lancée d'abord (ses pièces manquaient à la grammaire). Testé :
  `test_vacuum_goes_to_eole`, `aspirateur_dans_eole` d'ui_smoke (`fake_euryclee.py --eole`).
- `app.py` : moteur (lexique lu dans un fil, Listener, micro démarré à « ready » ; micro absent / PipeWire pas encore
  là à l'ouverture de session → nouvel essai toutes les 5 s), Describe relu à la présence d'Euryclée, à chaque
  « wake » et toutes les 5 min (grammaire refaite si elle change) ; commande sans Euryclée → lancée, commande gardée
  15 s puis comprise de nouveau avec les appareils connus ; historique (30), sons (thème freedesktop), notification
  éphémère si la fenêtre n'est pas active ; arrière-plan comme Sirène (icône, fermer = cacher, `--background`,
  lancement à l'ouverture de session coché d'office au premier lancement INSTALLÉ). Icône de la barre :
  `tray.py` de Sirène + `app.tray_icon()` (micro barré si coupé / indisponible).
- ORBE d'écoute (réglage `listen_display` = « orb », PAR DÉFAUT ; « bubble » = la bulle ci-dessous ; Préférences →
  Écoute → « En arrière-plan » ; demande de Tof, après une orbe qui n'apparaissait qu'à « Mentor » au-dessus de la
  bulle) : `ui/orb.py`, MÊME interface que la bulle (idle / listening / heard / result, attribut `kind`), permanente
  micro ouvert (retirée aussi micro coupé DANS Mentor, pas seulement dans le système). Dessin À NOUS (cairo), dans
  l'esprit des assistants vocaux mais PAS une copie de Siri (choix assumé : pas son dessin ni ses couleurs) : sphère
  de verre sombre, 4 rubans additifs (OPERATOR_ADD, cœur + 2 halos) découpés dans le disque, cœur blanc qui
  s'éclaire avec la voix, liseré + reflet ; couleurs = accent du thème et deux teintes voisines (`_shift`), au repos
  un peu estompée et lente (`energy`), « Mentor » → animée ; résultat → tirée vers @success_color / @error_color
  (`tint`, `tint_mix`, lues sur deux étiquettes cachées `.mentor-orb-ok` / `-fail` : les classes « success » /
  « error » d'Adwaita ne donnaient PAS le rouge) 3 s, puis thème. Infobulle = dernière commande et résultat ; clic =
  fenêtre. Testé : `orbe` d'ui_smoke (moteur arrêté dans l'étape : un vrai résultat en retard repeignait l'orbe).
- RÉPONSE À VOIX HAUTE (demande de Tof ; voix « siwis » CHOISIE par Tof : fr_FR-siwis-medium de Piper) :
  `backend/voice.py`. Deuxième entorse du même genre que Vosk : Piper 2023.11.14-2 (rhasspy/piper, MIT, binaire
  officiel avec onnxruntime et espeak-ng embarqués) + la voix (huggingface rhasspy/piper-voices v1.0.0, données SIWIS
  CC-BY 4.0 : crédit dans À propos, README, debian/copyright) dans ~/.local/share/mentor/piper et voices/, empreintes
  FIGÉES (`PIPERS`, `VOICE_FILES`), installées à la demande (Préférences → Écoute → Voix, `app.install_voice`,
  mêmes `_download` / `_swap` que Vosk, tar extrait en filter="data"). `Speaker` : Piper RESTE lancé
  (`--output_dir` : une ligne écrite → le chemin d'un .wav sur sa sortie, 0,2 s pour une phrase, voix chargée une
  fois ; relancé s'il meurt), lecture par playbin (volume `voice_volume`), une phrase à la fois ; repli espeak-ng
  (voix robotique) tant que Piper manque. `on_speaking` → `Listener.paused` (feed ignoré) pendant la phrase et
  `AFTER_S` (0,35 s) après : Mentor ne s'entend pas. Jamais « mentor » dans ce qui est dit (« Je n'ai entendu que
  « Mentor » » → « Je n'ai pas entendu la commande »). `app.say` : fonctionnalité `voice`, réglage `voice_mode`
  (always / errors) ; la voix REMPLACE le son de fin (ok / fail), le son de « Mentor » reste. `voice.spoken` : sans
  guillemets ni ✓ ✗, « % » → « pour cent ». Silence posé AVANT chaque phrase (`pad_wav`) : vu
  chez Tof, « Salle de bain allumé » entendu « de bain allumé » (la sortie son, PipeWire / Bluetooth, se réveille au
  début de la lecture) ; 0,6 s encore « un peu coupé » → `LEAD_S` 1 s, `LEAD_COLD_S` 1,4 s pour la première phrase
  après `COLD_AFTER_S` (20 s) sans parler. Limite : la voix est française, une interface en anglais / allemand lui
  fait lire de l'anglais / allemand. Testé : `test_voice` (faux serveur, `tests/fake_piper.py`, vrai Piper s'il est
  installé), étape `voix` d'ui_smoke (`MENTOR_PIPER`, `MENTOR_PIPER_VOICE`, `MENTOR_VOICE_SINK=fakesink sync=true`).
- Bulle d'écoute (fonctionnalité `bubble` = orbe OU bulle, active par défaut, demande de Tof) : `ui/bubble.py`, fenêtre PERMANENTE
  tant que la fenêtre principale est cachée (`app.sync_bubble` : démarrage, fermeture / retour de la fenêtre,
  réglages, état). Première idée (bulle qui apparaît sur « Mentor ») écartée par Tof : Vosk ne rend « mentor » qu'à la
  FIN de la phrase, elle serait arrivée en retard. `Wave` : trois sinusoïdes en couleur d'accent, enveloppe en
  cloche, amplitude lissée d'après `app.level` (tick callback) ; dessous l'état (« Dites « Mentor »… », « À
  l'écoute… » dès l'événement « mentor » du Listener), la commande (« heard »), puis « ✓ / ✗ message » 6 s.
  Fond comme la barre du plein écran de Nausicaa (demande de Tof) : `alpha(@window_bg_color, 0.72)` + `@view_bg_color`
  posé dessus, texte `@view_fg_color` (base.css) ; hauteur FIXE (ligne de détail jamais cachée : sinon elle
  grandissait vers le bas, hors du coin). Clic = fenêtre principale. `ui/x11.py` (repris de Nausicaa) : type
  _NET_WM_WINDOW_TYPE_NOTIFICATION + WM_HINTS input faux (au realize ET au map : GTK réécrit WM_HINTS), hors barre
  des tâches, au-dessus ; placée en bas à droite de la zone utile (18 px) après le map, opacité 0 jusque-là (pas de
  saut). Sous Wayland : GNOME la place. Testé : `bulle` d'ui_smoke (openbox absent : position seulement sous X11).
  Micro coupé DANS LE SYSTÈME (demande de Tof : touche du clavier, Paramètres) : bulle retirée, revient à la
  réouverture ; état « Micro coupé dans le système », icône de la barre barrée, phrase dans la fenêtre.
  `backend/sysmute.py` (repris du suivi du volume de Sirène) : `pactl subscribe` (« 'change' on source » /
  « on server », jamais « source-output » : nos propres flux), puis `pactl get-source-mute` sur le micro de Mentor
  (réglage `microphone`, sinon @DEFAULT_SOURCE@), relu quand on change de micro ; pulseaudio-utils en Recommends
  (sans pactl : rien n'est suivi). `app.system_muted`. Testé : fin de `bulle` d'ui_smoke (faux pactl : tail -F).
- `probe.py` (`python3 -m mentor.probe [FICHIER.wav]`, comme sirene.probe) : rejoue la dernière phrase enregistrée
  (MENTOR_DEBUG) à Vosk avec la grammaire des appareils d'Euryclée, une grammaire minimale et sans grammaire ;
  grammaire écrite dans ~/.cache/mentor/grammaire.txt. Ligne « 0. comme Mentor » : la phrase rejouée aux deux
  écouteurs, comme en vrai. C'est lui qui a montré le « l'inter » chez Tof. Phrases vides / espaces en trop retirées de la grammaire.
- ÉCOUTE AMÉLIORÉE (Tof, 06/12/2026 : « Vosk a ses limites », voix cassée, soufflée, graves — « une plaie pour le
  tts ») : `backend/sherpa.py` — sherpa-onnx 2.0.3 (k2-fsa, Apache-2.0 ; les deux paquets PyPI décompressés sans pip,
  `WHEELS` x86_64 / aarch64) + modèle français KROKO (Banafo, communauté, CC-BY-SA ; HF csukuangfj/…-fr-kroko-2025-08-06,
  révision figée, 70 Mo) dans ~/.local/share/mentor/sherpa, empreintes FIGÉES, installés depuis Préférences →
  Écoute (`app.install_sherpa`, l'écoute redémarre), fonctionnalité `sherpa` (deux interrupteurs reliés :
  `PreferencesWindow._feature`). Troisième entorse, même principe que Vosk / Piper. Crédits : À propos, README,
  debian/copyright. MESURES : outil `python3 -m mentor.compare` (11 phrases de Tof, son micro, sa télé — gardées
  hors dépôt) : Mentor actuel 6/9 commandes, hybride 9/9 ; modèle sherpa 2023 seul : « éteins » → « est à »,
  « SM2 » → « infemme deux », hotwords sans effet ; KROKO (2025) : « sm2 », « salle de bain », « chaperon rouge »
  justes, deux fois plus léger. Banc télé (Piper + fausse télé) : Vosk 10 / 6 / 0 / 0 (sans, -12, -6, 0 dB),
  hybride Kroko 10 / 6 / 6 / 3, 0 mauvaise action (une question sans action à -6 dB).
  HYBRIDE (`Listener(sherpa=True)`, `engine` = « sherpa ») : sherpa transcrit TOUT (`sherpa.Stream` : fins de phrase
  1 s de silence, 12 s au plus ; mots datés d'après les morceaux du modèle et `start_time`) et remplace l'écouteur
  « mentor » de Vosk + sa relecture libre ; « Mentor » repéré par `backend/wakeword.py` (texte normalisé : Kroko
  ponctue, « l’ » typographique ; forme SÛRE `ALIKES` → réveil même seul ; forme PROCHE — à une lettre, `WEAK`
  « montor », « lentor », « monteur », ou « mon torse » — seulement avec une commande derrière,
  `commands.looks_like_command` ; déterminant devant = un nom). La commande = la GRAMMAIRE de Vosk (« mentor »
  compris), coupée après le « mentor » de Vosk le plus proche (sherpa date ses mots en retard : le verbe était perdu),
  `_cmd.final()` forcé (horloges de Vosk continues), contrôlée sur la transcription de sherpa (événement « verify »).
  « Mentor » puis pause (vu chez Tof) : sherpa finit sa phrase sur « Mentor » → attente de la suivante (wake), jamais
  la grammaire coupée au milieu. Télé sans silence : phrase close `SH_COMMAND_S` (5 s) après « Mentor ». Bulle
  « Mentor » dès la phrase en cours (`result()` toutes les 0,3 s). Sans sherpa (pas installé, processeur sans paquet,
  chargement raté) : Vosk seul, comme avant. `commands.parse_first` durci au passage : un deuxième verbe arrête même
  une commande pas finie (« mets le salon à [télé] allume le »), rien de complet = le début seulement, un AUTRE
  appareil arrête (« … cent tv dans la cuisine ») sauf précision (`_refines` : « lampe » → « lampe deux »).
  Testé : `test_wakeword`, `SherpaRecognitionTest` (toutes les phrases réelles de `RealRecognitionTest` avec sherpa,
  + pause après « Mentor »), étape `preferences` d'ui_smoke. Outil `mentor.compare` gardé (diagnostic).
- MOT D'ACTIVATION RÉGLABLE (Tof, 07/12/2026 : « Mentor » a trop de voisins, il fallait insister ; il proposait
  « Lola », « Athéna » retenu — Mentor est Athéna déguisée) : réglage `wake_word` (mentor / athena / lola,
  Préférences → Écoute → « Mot d'activation » ; la sévérité s'appelle maintenant « Exigence »), profils dans
  `backend/wakeword.py` (`PROFILES` : formes sûres, proches, `never`, `split` pour « mon torse » ; `set_word` change
  aussi `commands.WAKE`, le mot de la grammaire de Vosk — les trois sont dans son vocabulaire). Textes : les
  « Mentor » ENTRE GUILLEMETS (« », “ ”, „ “) et en tête des exemples sont remplacés à l'affichage
  (`wakeword.named`), jamais le nom de l'application ; msgids inchangés. Changer de mot redémarre l'écoute. PIÈGE vu
  chez Tof (0.9.0) : les textes posés UNE fois gardaient l'ancien mot (« tapez ce que vous diriez après « Lola » » sous
  « À l'écoute de « Athéna » ») → refaits par `MainWindow.sync` / `PreferencesWindow._sync_wake_texts`.
  Banc (vrai écouteur sherpa, Piper, fausse télé, 20 phrases de conversation dont les pièges de chaque mot —
  « Athènes », « la tienne a », « atteint », « allô la », « le lot là », « holà ») :
  Mentor 10 / 3 / 6, Athéna 10 / 9 / 6, Lola 9 / 5 / 0 (sans télé, -12, -6 dB), 0 mauvaise action, 0 réveil en
  conversation pour les trois. PIÈGE mesuré : sous une télé forte, le « A » d'Athéna se perd (« … journée Téna,
  allume le porche ») → « téna », « tena »… en formes proches (Athéna -6 dB : 1 → 6). Limite de Lola : un prénom
  (« Lola est partie… » réveille). Possible : Alexa réagissant à « Athéna » (même musique) — à voir chez Tof.
  Vosk seul : les deux nouveaux mots marchent aussi (5 / 5). Défaut gardé : « Mentor » (habitudes des
  utilisateurs). Testé : `OtherWordsTest`, `test_athena` (sherpa), étape `preferences` d'ui_smoke.
- ESSAI D'UN MODÈLE DE LANGAGE LOCAL (idée de Tof, 07/12/2026, après jarvis-assistant-vocal : Ollama + Qwen, 100 % hors
  ligne) : `python3 -m mentor.llmtest [--model …] [phrases]` — DIAGNOSTIC seulement, rien n'est commandé : appareils
  d'Euryclée en consigne système (identique d'un appel à l'autre : Ollama garde ce début en mémoire), réponse forcée
  en JSON (`format` = schéma, noms en `enum`), `think: false` (avec réflexion : 2 236 jetons, 2 min pour une ligne),
  temps de chaque phrase, et ce qu'en fait la grammaire. Machine de Tof (Ryzen AI 9 365, 32 Go, sur le processeur) :
  écriture 18,5 jetons/s, lecture de la consigne ~80 jetons/s. RÉSULTAT (qwen3.5:4b, 619 jetons de maison) : 4 à 7 s
  par phrase, 20 à 38 s quand il énumère ; « éteins tout, je vais me coucher » → « Prise Lola » et les ventilateurs
  éteints, « coupe tout sauf la chambre » → scène « ÉTEINDRE TOUT », luminosités sans valeur, aspirateur sans pièce.
  ABANDONNÉ (Tof : « ce n'est pas fait pour moi ») ; outil gardé pour un futur modèle. Vu au passage : au clavier,
  la grammaire ignore « sauf » (« coupe tout sauf la chambre » = toutes les lumières) — pas demandé, pas corrigé.
- `ui/window.py` : page d'installation (journal, progression) ; page principale : icône, état, niveau du micro,
  essai au clavier, dernières commandes, exemples tirés des appareils (`examples`), noms inaudibles ; bandeau
  « Euryclée n'est pas lancée ». `ui/preferences.py` : Général (style, langue, démarrage), Écoute (micro, mot
  d'activation, attente), Fonctionnalités.

## PIÈGE principal (des jours à le trouver, avec le fichier son de Tof)

Vosk écrit ses résultats JSON avec les nombres de LC_NUMERIC. GTK active la langue du système : en français,
« "conf" : 1,000000 » → JSON illisible → chaque phrase lue VIDE (« mot d'activation : — »), alors que `mentor.probe`
(sans GTK, donc en C) comprenait parfaitement le même son. `vosk.numeric_c()` (LC_NUMERIC=C) au démarrage de
l'application et avant tout chargement de Vosk ; `Recognizer._parse` relit aussi une virgule entre deux chiffres.
Test : `LocaleTest`, et ui_smoke lancé avec `LANG=fr_FR.UTF-8 LC_ALL=fr_FR.UTF-8` (il échouait sur l'ancien code ;
`locale-gen fr_FR.UTF-8` dans le bac à sable). Les contournements essayés avant (gain automatique, écouteurs neufs à
chaque phrase) partaient de fausses pistes : le gain reste coupé (nuisible), les écouteurs neufs ont été retirés.

## Chasse de décembre 2026 (tests `HuntTest`, `ecoute_redemarree` d'ui_smoke… : ils échouent sur la 0.9.2)

- FIGÉ à 100 % du processeur dès que le serveur de son redémarrait : `read_line_finish` de PyGObject rend « b"" » à la
  fin du flux, pas None (`sysmute._on_line`, copie de Sirène, corrigée aussi). pactl est relancé après 10 s.
- `parse_first` coupait au deuxième verbe : « aspirateur pause » et « aspirateur, rentre à la base » DITS lançaient le
  ménage ; « éteins l'aspirateur » aussi (tapé). Jamais le contraire de ce qui est demandé : `NOT` (« sauf », « pas ») refusé.
- « à vingt » désignait le « Xiaomi X20+ » : un nombre seul ne désigne personne (`_match`). « … pour cent » sans nombre
  valait 100 %. « toutes les prises » éteignait les lumières ; « les lumières de la cuisine », toute la maison
  (`_narrows`). Commandes tapées : `commands.typed` (ponctuation, « 45% », apostrophe courbe).
- Commande commencée avant la fin de l'attente : on la laisse finir (`Listener._saying`, `GRACE_S`).
- Voix : Piper figé ou lecture sans fin → l'écoute restait coupée pour toujours (`RENDER_S`, `PLAY_EXTRA_S`).
- Deux commandes pendant le lancement d'Euryclée : `_pending` est une liste (la première était oubliée).
- Moteur redémarré deux fois de suite : `_load_gen` (un écouteur de trop restait en mémoire) ; autre micro choisi après
  une panne : l'état redevient « à l'écoute ».
- LAISSÉ : « allume la cuisine et le salon » ne fait qu'un des deux (jamais prévu ; le compte rendu dit lequel).
- Vraie reconnaissance dans le bac à sable : `installer.install`, `voice.install`, `sherpa.install` marchent (réseau
  ouvert), puis `apt install espeak-ng` pour la fausse télé.

## Tests

```sh
python3.12 -m unittest discover -s tests                     # commandes, installateur ; vraie voix si Vosk + espeak-ng
dbus-run-session -- python3.12 -m unittest discover -s tests # + client d'Euryclée (faux Euryclée sur le bus)
dbus-run-session -- xvfb-run -a python3.12 tests/ui_smoke.py # doit finir par « Aucune erreur. »
LANG=fr_FR.UTF-8 LC_ALL=fr_FR.UTF-8 dbus-run-session -- xvfb-run -a python3.12 tests/ui_smoke.py   # système en français
LANGUAGE=en … ; LANGUAGE=de …
python3 -m pyflakes mentor tests tools
```

Vraie reconnaissance : Vosk et le modèle dans ~/.local/share/mentor (ou MENTOR_VOSK_LIB / MENTOR_VOSK_MODEL) +
la voix Piper siwis (installée par Mentor, mêmes dossiers) ; phrases dites par Piper (`tests/voices.py`) : `RealRecognitionTest`, étape `vraie_voix`
d'ui_smoke (fichier lu comme un micro → Vosk → commande → faux Euryclée). Avec cette voix, « allume la cuisine »
bascule selon la phrase d'avant (adaptation de Vosk) : le test dit « éteins la cuisine ». Seul l'essai chez Tof, avec
une vraie voix et un vrai micro, tranche. `tests/fake_euryclee.py` : faux Euryclée (aussi seul, pour les captures).

Captures : `LANGUAGE=en dbus-run-session -- xvfb-run -a -s "-screen 0 1400x1100x24" python3.12 tools/screenshot.py
SORTIE.png [--dark] [--size=LxH] [--page=install] [--prefs=listening] [--awake]` — site `site/img/` en anglais
(dark 560x900, awake 560x480, install 560x640, prefs), README `docs/captures/` en français (sombre, clair,
installation, ecoute).

## Publication (comme Euryclée)

Paquet, commande et module : `mentor` (nom libre dans Ubuntu noble et Debian, vérifié le 02/12/2026 par
`apt-cache policy mentor`). PPA `ppa:nourpon/mentor` (créé par Tof) : `tools/ppa.sh` chez Tof (noble puis resolute,
garde-fou « à » en fin de ligne du changelog, puis le site par `tools/site.sh`, dossier Mentor des pages perso Free).
Nouvelle version : version dans `mentor/__init__.py`, `debian/mentor.1`, `<release>` de la fiche AppStream, entrée de
`debian/changelog` (« X~noble1 », date RÉELLE — `date -R`), commit « Version X » sur main :
`.github/workflows/release-deb.yml` publie le .deb. Depends : python3-gi, GTK, libadwaita, gir1.2-gstreamer-1.0,
gstreamer1.0-plugins-base, gstreamer1.0-pulseaudio ; Recommends : euryclee, gnome-shell-extension-appindicator,
sound-theme-freedesktop. Site : tons olive (Athéna) ; version dans la pastille et l'accroche ; aucune ligne de plus
de 512 caractères. Paquet vérifié ici : dpkg-buildpackage, lintian sans remarque, appstreamcli validate.

## Feuille de route

1. FAIT et publié en 0.1.0 (validé par Tof : « BINGO ! », plusieurs commandes sans accroc) : écoute, mot « Mentor », commandes en français vers Euryclée, installation de
   Vosk, arrière-plan, traductions de l'interface, paquet, site.
2. FAIT et publié en 0.2.0 (validé par Tof : « magnifique ») : bulle d'écoute en bas à droite ; 0.2.1 : ses couleurs
   suivent le thème (view_bg_color) ; 0.2.2 : elle disparaît quand le micro est coupé dans le système.
   FAIT et publié en 0.3.0 (validé par Tof : « vraiment parfait ») : orbe d'écoute permanente (85 px), verte / rouge
   selon le résultat ; la bulle reste au choix.
   FAIT et publié en 0.4.0 (validé par Tof : « nickel », « one shot ») : réponse à voix haute, Piper + voix « siwis ».
   FAIT et publié en 0.5.0 (validé par Tof : « bien comprises, réponses fiables ») : questions (température,
   humidité, portes et fenêtres, état d'une lampe, lumières allumées), avec Euryclée 0.8.1.
   FAIT et publié en 0.6.0 (validé par Tof : « parfait ») : phrases accordées en genre (dictionnaire de la maison),
   seul bon article dans la grammaire ; avec Euryclée 0.8.3 (impulse_outlets dans Describe).
   FAIT et publié en 0.7.0 (validé par Tof : « précis et ça me plaît ») : voix courte (OK / D'accord), « quel accès
   est ouvert ? », plusieurs pièces pour l'aspirateur.
   FAIT et publié en 0.8.0 (Tof : « ça match beaucoup plus », à suivre au quotidien) : écoute améliorée
   (sherpa-onnx + Kroko), fausses alertes en conversation, jamais la mauvaise action avec la télé.
   FAIT et publié en 0.9.0 (Tof : « Athéna et Lola se tirent la bourre, ça match plus souvent sur Athéna », même
   avec une télé un peu forte ; les trois mots gardés pour qu'il trouve son confort) : mot d'activation au choix.
   FAIT et publié en 0.9.1 (validé par Tof) : textes qui citent le mot d'activation suivis partout.
   FAIT et publié en 0.9.2 (avec Éole 1.0.0 et Euryclée 1.0.0) : l'aspirateur commandé par Éole.
3. Plus tard (idées) : commandes en anglais et en allemand (modèles Vosk
   small-en / small-de + règles), autres cibles (Ithaca, Nausicaa par MPRIS).
