"""
Prépare les feuilles d'étiquetage de VRAIS avis pour deux annotateurs. LECTURE SEULE.

Usage, sur le serveur, depuis apps/api, avec la configuration de la base à lire (celle de ikan-api) :
    python scripts/extraire_avis_a_etiqueter.py                              → 50 avis, feuilles pour lionel et rasmata
    python scripts/extraire_avis_a_etiqueter.py --organisation "Orange Burkina Faso" --total 50 --graine 2026

Pourquoi : le jeu d'évaluation de evaluation/analyse_avis a été écrit ET étiqueté par une seule source. Avant de changer
une règle de criticité, on mesure sur des avis que personne de l'équipe technique n'a rédigés, étiquetés par deux personnes
sans se concerter (le guide est dans evaluation/analyse_avis/README.md).

Ce que fait le script :
  - lit les avis avec commentaire dans une transaction en LECTURE SEULE, toujours annulée : rien n'est modifié ;
  - écarte les avis créés par les scripts de démonstration (textes relus dans seed*.py et demo*.py) et les trop courts ;
  - tire un échantillon équilibré par note, reproductible (--graine) ;
  - masque téléphones, e-mails et noms (client qui a laissé ses coordonnées, employés de l'organisation, nom après une
    civilité) ; ne garde AUCUN identifiant d'avis : la feuille ne permet pas de retrouver le client ;
  - écrit une feuille identique par annotateur (droits 600), dans un dossier hors du dépôt.
Les feuilles contiennent de vrais textes de clients : elles restent dans l'équipe et ne sont JAMAIS versées dans git.
Code de sortie : 0 = feuilles écrites, 1 = aucun avis réel disponible, 2 = erreur.
"""
import argparse
import csv
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

RACINE_API = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE_API))

from sqlalchemy import func, select, text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.garde_production import avertir_si_production  # noqa: E402
from app.models.agence import Agence  # noqa: E402
from app.models.demande_contact import DemandeContact  # noqa: E402
from app.models.feedback import Feedback  # noqa: E402
from app.models.organisation import Organisation  # noqa: E402
from app.models.qr_code import QRCode  # noqa: E402
from app.models.utilisateur import Utilisateur  # noqa: E402
from evaluation.analyse_avis.anonymisation import (  # noqa: E402
    AvisBrut,
    echantillonner,
    est_un_avis_de_demo,
    masquer,
    textes_de_demo,
)
from evaluation.analyse_avis.comparer_etiquetages import COLONNES_FEUILLE, SEPARATEUR  # noqa: E402


def lire_avis(session, organisation: str | None, longueur_min: int) -> tuple[list[AvisBrut], dict[str, int]]:
    """Avis réels candidats et compteurs d'exclusion. Aucune écriture."""
    requete = (
        select(Feedback.id, Feedback.note, Feedback.commentaire, Organisation.id, Organisation.secteur_code)
        .join(QRCode, QRCode.id == Feedback.qr_code_id)
        .join(Agence, Agence.id == QRCode.agence_id)
        .join(Organisation, Organisation.id == Agence.organisation_id)
        .where(Feedback.commentaire.is_not(None), func.length(func.trim(Feedback.commentaire)) > 0)
    )
    if organisation:
        requete = requete.where(Organisation.nom == organisation)
    lignes = session.execute(requete).all()

    noms_employes: dict = {}
    for org_id, nom, prenom in session.execute(select(Utilisateur.organisation_id, Utilisateur.nom, Utilisateur.prenom)):
        noms_employes.setdefault(org_id, []).extend([nom or "", prenom or ""])
    noms_clients: dict = {}
    for feedback_id, nom in session.execute(select(DemandeContact.feedback_id, DemandeContact.nom)
                                            .where(DemandeContact.nom.is_not(None))):
        noms_clients.setdefault(feedback_id, []).append(nom)

    demo = textes_de_demo(RACINE_API)
    compteurs = {"avec commentaire": len(lignes), "avis de démonstration écartés": 0, "trop courts écartés": 0}
    candidats = []
    for feedback_id, note, commentaire, org_id, secteur in lignes:
        if est_un_avis_de_demo(commentaire, demo):
            compteurs["avis de démonstration écartés"] += 1
        elif len(commentaire.strip()) < longueur_min:
            compteurs["trop courts écartés"] += 1
        else:
            noms = tuple(noms_employes.get(org_id, [])) + tuple(noms_clients.get(feedback_id, []))
            candidats.append(AvisBrut(note=note, commentaire=commentaire.strip(), secteur=secteur or "autre", noms_connus=noms))
    compteurs["avis réels disponibles"] = len(candidats)
    return candidats, compteurs


def ecrire_feuilles(avis: list[AvisBrut], dossier: Path, annotateurs: list[str]) -> list[Path]:
    dossier.mkdir(mode=0o700, parents=True, exist_ok=True)
    lignes = [[f"R{i:03d}", a.note, masquer(a.commentaire, a.noms_connus), "", "", ""] for i, a in enumerate(avis, 1)]
    chemins = []
    for nom in annotateurs:
        chemin = dossier / f"etiquetage-{nom}.csv"
        with chemin.open("w", encoding="utf-8-sig", newline="") as f:  # BOM : accents corrects dans Excel
            w = csv.writer(f, delimiter=SEPARATEUR)
            w.writerow(COLONNES_FEUILLE)
            w.writerows(lignes)
        os.chmod(chemin, 0o600)
        chemins.append(chemin)
    return chemins


def main() -> int:
    p = argparse.ArgumentParser(description="Feuilles d'étiquetage de vrais avis (lecture seule).")
    p.add_argument("--organisation", help="nom exact de l'organisation (défaut : toutes)")
    p.add_argument("--total", type=int, default=50)
    p.add_argument("--graine", type=int, default=2026, help="même graine = même échantillon")
    p.add_argument("--longueur-min", type=int, default=10, help="commentaires plus courts écartés (« ok », « top »)")
    p.add_argument("--annotateurs", default="lionel,rasmata")
    p.add_argument("--dossier", type=Path,
                   default=Path.home() / f"etiquetage-avis-{datetime.now(timezone.utc):%Y%m%d}")
    o = p.parse_args()

    avertir_si_production(settings.DATABASE_URL, "extraction (lecture seule) d'avis anonymisés à étiqueter")
    from app.db.session import SessionLocal

    session = SessionLocal()
    try:
        if session.bind.dialect.name == "postgresql":
            session.execute(text("SET TRANSACTION READ ONLY"))
        candidats, compteurs = lire_avis(session, o.organisation, o.longueur_min)
    except Exception as exc:  # noqa: BLE001
        print(f"Erreur : extraction impossible ({type(exc).__name__}). Rien n'a été modifié.", file=sys.stderr)
        return 2
    finally:
        session.rollback()
        session.close()

    for libelle, n in compteurs.items():
        print(f"{libelle:32} {n}")
    if not candidats:
        print("\nAucun avis réel disponible : la base ne contient que des avis de démonstration ou trop courts.")
        return 1
    echantillon = echantillonner(candidats, o.total, o.graine)
    if len(echantillon) < o.total:
        print(f"\nAttention : seulement {len(echantillon)} avis réels (demandé : {o.total}). La mesure sera moins précise.")
    par_note = {n: sum(a.note == n for a in echantillon) for n in range(1, 6)}
    print(f"\nÉchantillon : {len(echantillon)} avis, par note : {par_note}")
    for chemin in ecrire_feuilles(echantillon, o.dossier, o.annotateurs.split(",")):
        print(f"  → {chemin}")
    print("\nAvant de les envoyer : RELISEZ les feuilles. Un nom écrit seul, inconnu de la base (« merci à Awa »), n'est pas "
          "masqué automatiquement : remplacez-le par [NOM].")
    return 0


if __name__ == "__main__":
    sys.exit(main())
