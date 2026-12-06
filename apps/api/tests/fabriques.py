"""
Fabriques de données de test partagées.

Elles créent de VRAIES lignes, pour que les clés étrangères soient respectées comme en production. Sur SQLite, une référence
vers une ligne absente passe inaperçue (clés étrangères non vérifiées par défaut) ; PostgreSQL la refuse (tests/base_de_test.py).
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.models.enums import UserRole
from app.models.utilisateur import Utilisateur

# Jamais utilisé pour se connecter : ces comptes ne servent qu'à être référencés (auteur d'une escalade, d'un traitement…).
EMPREINTE_INUTILISABLE = "compte-de-test-sans-mot-de-passe"


def responsable_cx(db: Session, organisation_id: uuid.UUID) -> Utilisateur:
    """
    Un responsable CX réel de l'organisation, créé au premier appel puis réutilisé dans la même session. À utiliser partout où
    une ligne doit référencer un utilisateur (ex. `issue_escalations.declenchee_par_id`, obligatoire et contraint).
    """
    cache: dict[uuid.UUID, Utilisateur] = db.info.setdefault("responsables_cx_de_test", {})
    if organisation_id not in cache:
        compte = Utilisateur(
            id=uuid.uuid4(),
            organisation_id=organisation_id,
            nom="Test",
            prenom="Responsable CX",
            email=f"cx-{uuid.uuid4().hex[:12]}@test.invalid",
            mot_de_passe_hash=EMPREINTE_INUTILISABLE,
            role=UserRole.CX_MANAGER,
            active=True,
        )
        db.add(compte)
        db.flush()
        cache[organisation_id] = compte
    return cache[organisation_id]


# Forfait de test SANS LIMITE : mêmes fonctionnalités que le Gratuit des tests (aucune ligne plan_features), quotas vides
# (illimités). Pour les tests qui créent plusieurs agences ou comptes CX sans porter sur les quotas (tests/test_quotas_forfait.py).
PLAN_SANS_LIMITE_ID = uuid.UUID("6f1a0000-0000-4000-8000-0000000000ff")


def forfait_sans_limite(db: Session) -> uuid.UUID:
    """Crée (une seule fois par base) le forfait de test sans limite et renvoie son identifiant."""
    from app.models.plan import Plan

    if db.get(Plan, PLAN_SANS_LIMITE_ID) is None:
        db.add(Plan(id=PLAN_SANS_LIMITE_ID, code="test-sans-limite", nom="Sans limite (test)", ordre=99,
                    max_cx_managers=None, max_agences=None, max_feedbacks_mois=None))
        db.flush()
    return PLAN_SANS_LIMITE_ID
