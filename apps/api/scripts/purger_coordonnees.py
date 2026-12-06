"""
Purge des coordonnées échues des demandes de contact (promesse « conservé N mois » du formulaire), à la demande.

Usage, depuis apps/api, avec la configuration de la base visée (production : sur le serveur, configuration de ikan-api) :
    python scripts/purger_coordonnees.py              # SIMULATION : compte ce qui serait effacé, ne modifie rien
    python scripts/purger_coordonnees.py --executer   # efface réellement (irréversible)

La même purge tourne chaque nuit (tâche planifiée « purge_coordonnees », mode PURGE_MODE). Règles, lots, journal d'audit :
app/services/purge_coordonnees.py. Ce script n'affiche aucune coordonnée : seulement des nombres, par organisation.

Fait pour la production : il l'ANNONCE (avertir_si_production) au lieu de la refuser ; l'effacement exige --executer.
Code de sortie : 0 = terminé, 1 = au moins une organisation en échec (voir les journaux), 2 = erreur.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings
from app.core.garde_production import avertir_si_production
from app.db.session import SessionLocal
from app.models.organisation import Organisation
from app.services.purge_coordonnees import JOURS_PREVISION, MODE_REELLE, MODE_SIMULATION, BilanPurge, purger_coordonnees


def afficher(bilan: BilanPurge, noms: dict) -> None:
    titre = "SIMULATION (rien n'a été modifié)" if bilan.mode == MODE_SIMULATION else "EFFACEMENT RÉEL"
    print(f"\nPurge des coordonnées — {titre}")
    print(f"Date de référence : {bilan.maintenant:%Y-%m-%d %H:%M} UTC ; durée configurée : {bilan.duree_configuree_mois} mois\n")
    for organisation_id, b in sorted(bilan.organisations.items(), key=lambda e: noms.get(e[0], "")):
        a_effacer = sum(b.a_effacer.values())
        ligne = f"- {noms.get(organisation_id, organisation_id)} : {a_effacer} échue(s)"
        if bilan.mode == MODE_REELLE:
            ligne += f", {b.effacees} effacée(s)" + (" — ÉCHEC, voir les journaux" if b.echec else "")
        ligne += f" ; {b.dans_les_prochains_jours} dans les {JOURS_PREVISION} prochains jours"
        print(ligne)
    print(
        f"\nTotal : {bilan.total_a_effacer} échue(s), {bilan.total_effacees} effacée(s), "
        f"{bilan.total_dans_les_prochains_jours} dans les {JOURS_PREVISION} prochains jours."
    )


def main() -> int:
    analyseur = argparse.ArgumentParser(description="Purge des coordonnées échues des demandes de contact.")
    analyseur.add_argument("--executer", action="store_true", help="efface réellement (sans cette option : simulation)")
    options = analyseur.parse_args()

    avertir_si_production(settings.DATABASE_URL, "purge des coordonnées des demandes de contact")
    db = SessionLocal()
    try:
        bilan = purger_coordonnees(db, mode=MODE_REELLE if options.executer else MODE_SIMULATION)
        noms = dict(db.query(Organisation.id, Organisation.nom).filter(Organisation.id.in_(list(bilan.organisations))).all())
    except Exception as exc:  # noqa: BLE001 — message court pour la personne qui lance le script ; détail dans les journaux
        print(f"Erreur : {type(exc).__name__}. Rien n'a été effacé au-delà des lots déjà journalisés.", file=sys.stderr)
        return 2
    finally:
        db.close()
    afficher(bilan, noms)
    return 1 if bilan.organisations_en_echec else 0


if __name__ == "__main__":
    sys.exit(main())
