"""scripts/verifier_mot_de_passe_demo.py : détecte les comptes au mot de passe de démonstration, sans rien modifier ni afficher."""
import sys
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.core.security import get_password_hash
from app.db.session import Base
from app.models.enums import UserRole
from app.models.organisation import Organisation
from app.models.utilisateur import Utilisateur

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import verifier_mot_de_passe_demo as verif  # noqa: E402


def _session():
    engine = create_engine("sqlite+pysqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    for table in Base.metadata.sorted_tables:
        try:
            table.create(engine, checkfirst=True)
        except Exception:  # noqa: BLE001
            pass
    return sessionmaker(bind=engine)()


def test_detecte_les_comptes_au_mot_de_passe_demo_sans_rien_modifier():
    db = _session()
    org = Organisation(id=uuid4(), nom="Org", active=True)
    db.add(org); db.flush()
    demo = verif.mot_de_passe_demo()
    comptes = [("demo.actif@exemple.org", demo, True), ("demo.inactif@exemple.org", demo, False),
               ("solide@exemple.org", "Un-autre-mot-de-passe-long-2026", True)]
    for email, mdp, actif in comptes:
        db.add(Utilisateur(id=uuid4(), organisation_id=org.id, nom="N", prenom="P", email=email,
                           mot_de_passe_hash=get_password_hash(mdp), role=UserRole.CX_MANAGER, active=actif))
    db.commit()
    empreintes_avant = sorted(u.mot_de_passe_hash for u in db.query(Utilisateur))

    concernes = verif.comptes_concernes(db, demo)

    assert sorted(c["email"] for c in concernes) == ["de***@exemple.org", "de***@exemple.org"]
    assert sorted(c["actif"] for c in concernes) == [False, True]
    assert all(demo not in str(c) for c in concernes)                       # ni mot de passe…
    assert all("argon2" not in str(c) for c in concernes)                   # …ni empreinte affichés
    assert sorted(u.mot_de_passe_hash for u in db.query(Utilisateur)) == empreintes_avant   # rien modifié


def test_le_mot_de_passe_vient_de_seed():
    import seed
    assert verif.mot_de_passe_demo() == seed.MOT_DE_PASSE_DEMO
