"""
Version DÉPLOYÉE du service, affichée par GET /health : on sait toujours quel commit tourne en ligne.

Le fichier `.ikan-version.json` est écrit à la racine du dépôt par scripts/deployer-ec2.sh, juste avant le redémarrage des
services (« étape de publication » au sens Twelve-Factor V). Il est cherché en remontant depuis ce module, ou lu à l'adresse
donnée par IKAN_VERSION_FICHIER. Absent (poste de développement, tests) : commit « inconnu ».

Seuls le commit court et la date de déploiement sont exposés publiquement (le commit est déjà public dans GitHub) ; qui a
déployé et depuis quelle exécution restent dans le fichier et le journal du serveur.

Ce fichier existe en trois exemplaires identiques (apps/api/app/core, apps/agent/app/config, apps/veille/scraping_service) :
un test vérifie qu'ils ne divergent pas.
"""
import json
import os
import re
from functools import lru_cache
from pathlib import Path

NOM_FICHIER = ".ikan-version.json"
_COMMIT_VALIDE = re.compile(r"^[0-9a-f]{7,40}$")


def _trouver_fichier() -> Path | None:
    explicite = os.environ.get("IKAN_VERSION_FICHIER")
    if explicite:
        return Path(explicite)
    for dossier in Path(__file__).resolve().parents:
        candidat = dossier / NOM_FICHIER
        if candidat.is_file():
            return candidat
    return None


@lru_cache(maxsize=1)
def version_deployee() -> dict:
    """{"commit": "abc1234", "deploye_le": "2026-12-05T10:00:00Z"} ; lu une fois (le service redémarre à chaque déploiement)."""
    inconnue = {"commit": "inconnu", "deploye_le": None}
    fichier = _trouver_fichier()
    if fichier is None:
        return inconnue
    try:
        donnees = json.loads(fichier.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return inconnue
    if not isinstance(donnees, dict):
        return inconnue
    commit = str(donnees.get("commit", "")).lower()
    if not _COMMIT_VALIDE.match(commit):
        return inconnue
    deploye_le = donnees.get("deploye_le")
    return {"commit": commit[:7], "deploye_le": deploye_le if isinstance(deploye_le, str) else None}
