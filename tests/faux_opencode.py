#!/usr/bin/env python3
"""Faux opencode pour les tests : joue un scénario au lieu d'un modèle.

Il lit la configuration que lui donne Raton, lance le serveur d'outils qui y est déclaré,
appelle ses outils comme le ferait un modèle et écrit les mêmes événements qu'opencode
1.19.6 (`run --format json`). Le scénario est le fichier JSON nommé par FAUX_OPENCODE :

  {"version": "1.19.6", "passes": {"<titre>": [[pas, …], …], "*": …}}

Chaque lancement joue le tour suivant de la passe ; après le dernier, le modèle ne fait plus
rien. Un pas est l'un de :
  {"outil": nom, "arguments": {…}}   appel d'un outil de Raton (sans le préfixe « raton_ »)
  {"etranger": nom, "statut": "completed"|"error"}   appel d'un outil d'opencode
  {"dormir": secondes}   {"erreur": message}   {"sortir": code}   {"questions": {clé: réponse}}
Dans « questions », la clé « * » répond à toutes les autres.
Ce que le modèle aurait reçu est ajouté à <scénario>.recu, une ligne JSON par lancement.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path


def evenement(type_, **donnees):
    print(json.dumps({"type": type_, "timestamp": 0, "sessionID": "ses_essai", **donnees}), flush=True)


class Serveur:
    def __init__(self, declaration):
        self.processus = subprocess.Popen(declaration["command"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.numero = 0
        self.demander("initialize", protocolVersion="2025-11-25", capabilities={}, clientInfo={"name": "faux", "version": "0"})
        self.ecrire({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.outils = self.demander("tools/list")["result"]["tools"]

    def ecrire(self, message):
        self.processus.stdin.write(json.dumps(message) + "\n")
        self.processus.stdin.flush()

    def demander(self, methode, **params):
        self.numero += 1
        self.ecrire({"jsonrpc": "2.0", "id": self.numero, "method": methode, "params": params})
        return json.loads(self.processus.stdout.readline())

    def appeler(self, nom, arguments):
        res = self.demander("tools/call", name=nom, arguments=arguments)["result"]
        return res["content"][0]["text"], res["isError"]

    def fermer(self):
        self.processus.stdin.close()
        self.processus.wait(10)
        self.processus.stdout.close()


def main():
    scenario_chemin = Path(os.environ["FAUX_OPENCODE"])
    scenario = json.loads(scenario_chemin.read_text(encoding="utf-8"))
    if sys.argv[1:] == ["--version"]:
        print(scenario.get("version", "1.19.6"))
        return 0
    args = sys.argv[1:]
    options = {args[i]: args[i + 1] for i in range(1, len(args) - 1, 2)}
    titre = options.get("--title", "")
    config = json.loads(os.environ["OPENCODE_CONFIG_CONTENT"])
    recu = {
        "args": args, "titre": titre, "dossier": os.getcwd(), "contenu_du_dossier": os.listdir("."),
        "message": sys.stdin.read(), "config": config,
        "env": {k: v for k, v in os.environ.items() if k.startswith("OPENCODE_") and k != "OPENCODE_CONFIG_CONTENT"},
        "reponses": [],
    }
    journal = Path(f"{scenario_chemin}.recu")
    deja = [json.loads(x) for x in journal.read_text(encoding="utf-8").splitlines()] if journal.exists() else []
    tours = scenario["passes"].get(titre, scenario["passes"].get("*", []))
    numero = sum(1 for d in deja if d["titre"] == titre)
    pas = tours[numero] if numero < len(tours) else []

    serveur, code = Serveur(config["mcp"]["raton"]), 0
    recu["outils"] = serveur.outils
    try:
        for p in pas:
            if "outil" in p:
                texte, erreur = serveur.appeler(p["outil"], p.get("arguments", {}))
                recu["reponses"].append(texte)
                statut = {"status": "error", "error": texte} if erreur else {"status": "completed", "output": texte}
                evenement("tool_use", part={"type": "tool", "tool": f"raton_{p['outil']}", "state": statut})
            elif "etranger" in p:
                evenement("tool_use", part={"type": "tool", "tool": p["etranger"], "state": {"status": p["statut"]}})
            elif "dormir" in p:
                time.sleep(p["dormir"])
            elif "erreur" in p:
                evenement("error", error={"name": "APIError", "data": {"message": p["erreur"]}})
                code = 1
            elif "sortir" in p:
                code = p["sortir"]
                break
            elif "questions" in p:
                texte, _ = serveur.appeler("question", {})
                while "clé : " in texte:
                    cle = texte.split("clé : ", 1)[1].split("\n", 1)[0]
                    recu["reponses"].append(texte)
                    reponse = p["questions"].get(cle, p["questions"].get("*"))
                    if reponse is None:
                        break
                    texte, _ = serveur.appeler("trancher", {"cle": cle, "reponse": reponse, "motif": "essai"})
    finally:
        with open(journal, "a", encoding="utf-8") as f:
            f.write(json.dumps(recu) + "\n")
        serveur.fermer()
    evenement("text", part={"type": "text", "text": "J'ai fini."})
    return code


if __name__ == "__main__":
    sys.exit(main())
