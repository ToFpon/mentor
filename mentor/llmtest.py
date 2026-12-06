"""Essai chez soi : un petit modèle de langage LOCAL (Ollama) comprend-il des phrases libres sur VOS appareils, et en
combien de temps ? Idée venue de Tof (décembre 2026), pour un éventuel « dernier recours » quand la grammaire n'a
rien compris. Rien n'est commandé : l'outil affiche seulement ce que le modèle propose.

    python3 -m mentor.llmtest                       # phrases d'essai, puis à vous d'en taper (ligne vide = fin)
    python3 -m mentor.llmtest "j'ai besoin de lumière dans la cuisine" "coupe tout sauf la chambre"
    python3 -m mentor.llmtest --model qwen3.5:9b

Il faut Ollama (https://ollama.com) et le modèle (`ollama pull qwen3.5:4b`). La liste des appareils vient
d'Euryclée (lancée). Elle est envoyée à l'identique en tête de chaque question : Ollama garde ce début en mémoire,
seule la phrase est relue ensuite (la première question est donc plus lente : « préchauffage »).
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

from .backend import commands

DEFAULT_MODEL = "qwen3.5:4b"
PHRASES = [
    "il fait sombre dans le salon",
    "coupe tout sauf la chambre",
    "j'ai besoin de lumière dans la cuisine",
    "éteins tout, je vais me coucher",
    "mets une lumière tamisée dans le séjour",
    "il y a trop de lumière dans la chambre",
    "allume là où je fais à manger",
    "lance le ménage dans la cuisine",
    "j'ai froid",
    "quelle heure est-il",
    "allume la cuisine",
]


def host() -> str:
    h = os.environ.get("OLLAMA_HOST", "127.0.0.1:11434")
    return h if h.startswith("http") else "http://" + h


def catalog() -> commands.Catalog:
    from .backend import vosk
    from .probe import describe
    lexicon = vosk.model_words(vosk.model_path()) if vosk.installed() else None
    return commands.Catalog.from_describe(describe(), lexicon)


def house(cat: commands.Catalog) -> tuple[str, list[str], list[str], list[str]]:
    """La maison en texte pour le modèle, et les noms permis (appareils, pièces de l'aspirateur, scènes)."""
    tabs = {"lights": "lumière", "switches": "interrupteur", "plugs": "prise"}
    lines, devices = [], []
    for d in cat.devices:
        if d.name in devices:
            continue
        devices.append(d.name)
        notes = [tabs.get(d.tab, d.tab or "appareil")]
        if d.dimmable:
            notes.append("luminosité réglable")
        if d.impulse:
            notes.append("télérupteur : bascule, pas d'état")
        lines.append(f"- {d.name} ({', '.join(notes)})")
    rooms = list(dict.fromkeys(r.name for r in cat.rooms))
    scenes = list(dict.fromkeys(s.name for s in cat.scenes))
    text = "Appareils :\n" + "\n".join(lines)
    if rooms:
        text += "\nPièces que l'aspirateur sait nettoyer : " + ", ".join(rooms)
    if scenes:
        text += "\nScènes : " + ", ".join(scenes)
    return text, devices, rooms, scenes


def system_prompt(house_text: str) -> str:
    return (
        "Tu es l'assistant vocal d'une maison. On te donne une phrase dite à voix haute, en français. "
        "Réponds UNIQUEMENT par le JSON demandé, avec des actions sur les appareils, pièces et scènes "
        "listés ci-dessous, en recopiant leurs noms exactement. Règles :\n"
        "- « on » allume, « off » éteint, « brightness » règle une lumière réglable (value de 1 à 100) ;\n"
        "- « scene » lance une scène, « vacuum » envoie l'aspirateur dans des pièces (rooms) ;\n"
        "- « tout » sans précision = les lumières seulement ;\n"
        "- une phrase qui n'est pas une commande de la maison, ou trop vague : actions vides ;\n"
        "- n'invente jamais un appareil.\n"
        "« say » = une réponse très courte à dire (ex. « D'accord »).\n\n" + house_text)


def schema(devices: list[str], rooms: list[str], scenes: list[str]) -> dict:
    targets = devices + scenes or ["-"]
    return {
        "type": "object",
        "properties": {
            "actions": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["on", "off", "brightness", "scene", "vacuum"]},
                    "target": {"type": "string", "enum": targets + ["aspirateur"]},
                    "value": {"type": "integer"},
                    "rooms": {"type": "array", "items": {"type": "string", "enum": rooms or ["-"]}},
                },
                "required": ["action", "target"],
            }},
            "say": {"type": "string"},
        },
        "required": ["actions", "say"],
    }


def ask(model: str, system: str, fmt: dict, phrase: str) -> tuple[dict, dict, float]:
    body = {
        "model": model, "stream": False, "think": False, "keep_alive": "30m", "format": fmt,
        "options": {"temperature": 0},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": phrase}],
    }
    req = urllib.request.Request(host() + "/api/chat", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=600) as r:
        data = json.loads(r.read())
    took = time.monotonic() - t0
    try:
        answer = json.loads(data.get("message", {}).get("content") or "{}")
    except ValueError:
        answer = {"raw": data.get("message", {}).get("content")}
    return answer, data, took


def show_actions(answer: dict) -> str:
    if "raw" in answer:
        return f"réponse illisible : {answer['raw']!r}"
    out = []
    for a in answer.get("actions") or []:
        act, tgt = a.get("action"), a.get("target")
        if act == "on":
            out.append(f"allumer « {tgt} »")
        elif act == "off":
            out.append(f"éteindre « {tgt} »")
        elif act == "brightness":
            out.append(f"« {tgt} » à {a.get('value')} %")
        elif act == "scene":
            out.append(f"scène « {tgt} »")
        elif act == "vacuum":
            out.append("aspirateur : " + ", ".join(a.get("rooms") or []))
        else:
            out.append(json.dumps(a, ensure_ascii=False))
    return " ; ".join(out) or "(rien)"


def grammar_view(phrase: str, cat) -> str:
    try:
        c = commands.parse_first(commands.WAKE + " " + phrase, cat)
    except commands.NotUnderstood:
        return "pas comprise"
    except Exception as e:                    # outil de diagnostic : ne jamais s'arrêter là-dessus
        return f"? ({e})"
    return "comprise" + (f" ({c.label})" if c.label else "")


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    model = DEFAULT_MODEL
    if "--model" in argv:
        i = argv.index("--model")
        model = argv[i + 1] if i + 1 < len(argv) else model
        argv = argv[:i] + argv[i + 2:]
    try:
        with urllib.request.urlopen(host() + "/api/tags", timeout=5) as r:
            names = [m.get("name") for m in json.loads(r.read()).get("models", [])]
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"Ollama ne répond pas sur {host()} ({e}). Est-il installé et lancé ?")
        return 1
    if model not in names and model + ":latest" not in names:
        print(f"Le modèle {model} n'est pas installé : ollama pull {model}")
        return 1
    cat = catalog()
    text, devices, rooms, scenes = house(cat)
    if not devices:
        print("Aucun appareil : Euryclée doit être lancée.")
        return 1
    system, fmt = system_prompt(text), schema(devices, rooms, scenes)
    print(f"Modèle {model}, {len(devices)} appareils, {len(rooms)} pièces, {len(scenes)} scènes. Rien n'est commandé.\n")

    _a, data, took = ask(model, system, fmt, "bonjour")
    print(f"Préchauffage (lecture de la maison, {data.get('prompt_eval_count', '?')} jetons) : {took:.1f} s\n")

    def one(phrase: str):
        answer, data, took = ask(model, system, fmt, phrase)
        print(f"« {phrase} »")
        print(f"   modèle    : {show_actions(answer)}   [{took:.1f} s]")
        if answer.get("say"):
            print(f"   dirait    : {answer['say']}")
        print(f"   grammaire : {grammar_view(phrase, cat)}\n")

    for p in argv or PHRASES:
        one(p)
    if not argv and sys.stdin.isatty():
        print("À vous : tapez une phrase (Entrée vide pour finir).")
        while True:
            try:
                p = input("> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if not p:
                break
            one(p)
    print("Copiez-moi ce qui précède. Rien n'a été commandé.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
