"""
Direction — le tableau de bord du dirigeant : une page, cinq questions, une synthèse du mois (voir app/services/direction_tableau.py).
Réservé au rôle Direction ; uniquement des chiffres agrégés, jamais un avis ni un commentaire.
"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import RequireRole, get_db
from app.models.enums import UserRole
from app.models.utilisateur import Utilisateur
from app.services.direction_tableau import tableau_direction

router = APIRouter()
dirigeants = RequireRole(UserRole.DIRECTION)


@router.get("/tableau")
def lire_tableau(user: Utilisateur = Depends(dirigeants), db: Session = Depends(get_db)):
    return tableau_direction(db, user.organisation_id)
