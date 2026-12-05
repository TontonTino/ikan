"""
Vérifie qu'AUCUN compte n'utilise le mot de passe de démonstration de seed.py. LECTURE SEULE.

Usage, depuis apps/api, avec la configuration de la base à contrôler (production : sur le serveur, configuration de ikan-api) :
    python scripts/verifier_mot_de_passe_demo.py

Pourquoi : seed.py crée des comptes de démonstration avec un mot de passe écrit dans le code (donc public tant que le dépôt l'est).
Un compte réel qui l'utiliserait (copie d'une base de développement, compte de test devenu réel, mot de passe réutilisé) serait
ouvert à n'importe qui (OWASP ASVS V2.1.7, mots de passe connus ; OWASP Top 10 A07).

Fonctionnement : chaque empreinte Argon2 est comparée au mot de passe de démonstration (verify, jamais de déchiffrement) dans une
transaction en LECTURE SEULE. Rien n'est modifié. Le mot de passe et les empreintes ne sont jamais affichés ; les e-mails sont masqués.
Code de sortie : 0 = aucun compte actif concerné, 1 = au moins un compte actif concerné (à traiter), 2 = erreur.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.garde_production import avertir_si_production  # noqa: E402
from app.core.security import verify_password  # noqa: E402
from app.models.utilisateur import Utilisateur  # noqa: E402


def mot_de_passe_demo() -> str:
    """Lu dans seed.py (source unique), sans exécuter le seed."""
    from seed import MOT_DE_PASSE_DEMO

    return MOT_DE_PASSE_DEMO


def masquer(email: str) -> str:
    local, _, domaine = (email or "").partition("@")
    return f"{local[:2]}***@{domaine}" if domaine else "***"


def comptes_concernes(session, mot_de_passe: str) -> list[dict]:
    """Comptes dont l'empreinte correspond au mot de passe donné. Aucune écriture."""
    concernes = []
    for u in session.execute(select(Utilisateur)).scalars():
        try:
            correspond = verify_password(mot_de_passe, u.mot_de_passe_hash)
        except Exception:  # noqa: BLE001 — empreinte d'un autre format : ne correspond pas
            correspond = False
        if correspond:
            concernes.append({"id": str(u.id), "email": masquer(u.email), "role": getattr(u.role, "value", str(u.role)),
                              "actif": bool(u.active)})
    return concernes


def main() -> int:
    avertir_si_production(settings.DATABASE_URL, "vérification (lecture seule) du mot de passe de démonstration")
    from app.db.session import SessionLocal

    session = SessionLocal()
    try:
        if session.bind.dialect.name == "postgresql":
            session.execute(text("SET TRANSACTION READ ONLY"))
        total = session.execute(select(Utilisateur.id)).all()
        concernes = comptes_concernes(session, mot_de_passe_demo())
    except Exception as exc:  # noqa: BLE001
        print(f"Erreur : vérification impossible ({type(exc).__name__}). Rien n'a été modifié.", file=sys.stderr)
        return 2
    finally:
        session.rollback()
        session.close()

    actifs = [c for c in concernes if c["actif"]]
    print(f"{len(total)} compte(s) vérifié(s) ; {len(concernes)} utilisent le mot de passe de démonstration ({len(actifs)} actif(s)).")
    for c in concernes:
        print(f"  - {c['email']}  rôle={c['role']}  actif={'oui' if c['actif'] else 'non'}  id={c['id']}")
    if actifs:
        print("\nÀ FAIRE : pour chaque compte actif ci-dessus, s'il est réel, imposer un nouveau mot de passe (page Utilisateurs,"
              " ou creer_admin/réinitialisation), sinon le désactiver. Puis relancer cette vérification.")
        return 1
    print("Aucun compte actif ne peut être ouvert avec le mot de passe de démonstration.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
