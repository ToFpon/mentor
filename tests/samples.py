"""Ce qu'Euryclée décrit (Describe) pour les tests : la maison de démonstration (calquée sur celle de Tof, sans rien
de privé)."""

DESCRIBE = {
    "devices": [
        {"id": "l1", "name": "Plafonnier salon", "tab": "lights", "kind": "light", "online": True, "on": True,
         "brightness": 70},
        {"id": "l2", "name": "Chevet", "tab": "lights", "kind": "light", "online": True, "on": False,
         "brightness": 40},
        {"id": "l3", "name": "Cuisine", "tab": "lights", "kind": "light", "online": True, "on": True,
         "brightness": 100},
        {"id": "l4", "name": "Bandeau TV", "tab": "lights", "kind": "light", "online": True, "on": False,
         "brightness": 50},
        {"id": "s1", "name": "Entrée / porche", "tab": "switches", "kind": "switch", "online": True, "on": True,
         "outlets": ["Entrée", "Porche"]},
        {"id": "p1", "name": "Prise portable", "tab": "plugs", "kind": "plug", "online": True, "on": True},
        {"id": "p2", "name": "Prise chambre", "tab": "plugs", "kind": "plug", "online": True, "on": False},
        {"id": "s2", "name": "Salle de bain", "tab": "switches", "kind": "switch", "online": True, "on": False},
        {"id": "z1", "name": "Fenêtre chambre", "tab": "sensors", "kind": "contact", "online": True, "on": None,
         "open": True},
        {"id": "z2", "name": "Porte d'entrée", "tab": "sensors", "kind": "contact", "online": True, "on": None,
         "open": False},
        {"id": "t1", "name": "Salle de bain", "tab": "sensors", "kind": "climate", "online": True, "on": None,
         "temperature": 21.4, "humidity": 63},
        {"id": "t2", "name": "Chambre", "tab": "sensors", "kind": "climate", "online": True, "on": None,
         "temperature": 19.0, "humidity": 55},
    ],
    "vacuums": [{"id": "v1", "name": "Xiaomi X20+", "status": 6,
                 "rooms": [{"id": 1, "name": "Séjour"}, {"id": 2, "name": "Cuisine"},
                           {"id": 3, "name": "Chambre"}, {"id": 4, "name": "Salle de bain"}]}],
    "scenes": [{"id": "sc1", "name": "Bonne nuit"}, {"id": "sc2", "name": "Cinéma"}],
}
