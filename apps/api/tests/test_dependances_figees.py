"""
Dépendances figées : la CI, Render et le serveur EC2 installent tous `requirements.txt` (pip install -r). Si une version n'y est
qu'une borne basse (`>=`), chaque installation prend la dernière version publiée : la CI teste alors une bibliothèque que la
production n'a peut-être pas (pip ne met pas à jour un paquet déjà présent), et une nouvelle version peut casser l'API sans qu'aucune
ligne de notre code n'ait changé.

Règles vérifiées :
1. chaque ligne de `requirements.txt` fixe une version exacte (`nom==version`), dépendances indirectes comprises ;
2. chaque dépendance directe déclarée dans `requirements.in` (la liste éditée à la main) figure dans `requirements.txt`,
   ce qui détecte un ajout dans `requirements.in` oublié lors de la régénération (voir apps/api/README.md, « Dépendances »).
"""

import re
from pathlib import Path

DOSSIER_API = Path(__file__).resolve().parent.parent
FICHIER_FIGE = DOSSIER_API / "requirements.txt"
FICHIER_SOURCE = DOSSIER_API / "requirements.in"

# nom[extras]==version ; marqueur d'environnement facultatif (ex. « ; sys_platform != 'win32' »).
LIGNE_FIGEE = re.compile(r"^(?P<nom>[A-Za-z0-9][A-Za-z0-9._-]*)(\[[A-Za-z0-9,._-]+\])?==[A-Za-z0-9.+!-]+(\s*;.+)?$")
NOM_DEPENDANCE = re.compile(r"^(?P<nom>[A-Za-z0-9][A-Za-z0-9._-]*)")


def _lignes_utiles(fichier: Path) -> list[str]:
    """Lignes de dépendances, sans commentaires (entiers ou en fin de ligne) ni lignes vides."""
    lignes = []
    for brute in fichier.read_text(encoding="utf-8").splitlines():
        ligne = brute.split(" #", 1)[0].strip()
        if ligne and not ligne.startswith("#"):
            lignes.append(ligne)
    return lignes


def _nom(ligne: str, motif: re.Pattern[str]) -> str | None:
    """Nom canonique (PEP 503) du paquet d'une ligne, ou None si la ligne ne suit pas `motif`."""
    correspondance = motif.match(ligne)
    return _normaliser(correspondance["nom"]) if correspondance else None


def _normaliser(nom: str) -> str:
    """Forme canonique d'un nom de paquet (PEP 503) : `Psycopg_Binary` et `psycopg-binary` désignent le même paquet."""
    return re.sub(r"[-_.]+", "-", nom).lower()


def test_le_fichier_source_des_dependances_existe() -> None:
    assert FICHIER_SOURCE.is_file(), "requirements.in manque : c'est la liste des dépendances directes, éditée à la main."


def test_chaque_dependance_a_une_version_exacte() -> None:
    non_figees = [ligne for ligne in _lignes_utiles(FICHIER_FIGE) if not LIGNE_FIGEE.match(ligne)]
    assert not non_figees, f"Versions non figées dans requirements.txt (attendu « nom==version ») : {non_figees}"


def test_chaque_dependance_directe_est_figee() -> None:
    figees = {_nom(ligne, LIGNE_FIGEE) for ligne in _lignes_utiles(FICHIER_FIGE)} - {None}
    directes = {_nom(ligne, NOM_DEPENDANCE) for ligne in _lignes_utiles(FICHIER_SOURCE)} - {None}
    manquantes = sorted(n for n in directes - figees if n is not None)
    assert not manquantes, f"Dépendances de requirements.in absentes de requirements.txt (régénérer le fichier) : {manquantes}"
