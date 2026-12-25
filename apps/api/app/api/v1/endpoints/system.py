"""
Endpoints Système — Paramètres globaux & Matrice des Rôles/Permissions.
"""
from typing import Dict, Any, List
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_admin_user, get_current_active_user, get_db
from app.models.utilisateur import Utilisateur
from app.services.ai.fiabilite import lire_fiabilite
from app.models.system_settings import SystemSettings
from app.services import journal_audit as journal
from app.schemas.system_settings import SystemSettingsResponse, SystemSettingsUpdate

router = APIRouter()


def _get_or_create_settings(db: Session) -> SystemSettings:
    """Récupère ou initialise les paramètres système s'ils n'existent pas encore."""
    settings_obj = db.query(SystemSettings).first()
    if not settings_obj:
        settings_obj = SystemSettings()
        db.add(settings_obj)
        db.commit()
        db.refresh(settings_obj)
    return settings_obj


@router.get("/settings", response_model=SystemSettingsResponse)
def get_system_settings(
    db: Session = Depends(get_db),
    _: Utilisateur = Depends(get_current_active_user),
):
    """Récupère la configuration actuelle du système (Tout utilisateur connecté)."""
    return _get_or_create_settings(db)


@router.patch("/settings", response_model=SystemSettingsResponse)
def update_system_settings(
    data: SystemSettingsUpdate,
    request: Request = None,
    db: Session = Depends(get_db),
    admin: Utilisateur = Depends(get_admin_user),
):
    """Met à jour la configuration générale de la plateforme (Admin uniquement)."""
    settings_obj = _get_or_create_settings(db)
    
    updates = data.model_dump(exclude_unset=True)
    avant = {champ: getattr(settings_obj, champ, None) for champ in updates}
    for field, value in updates.items():
        setattr(settings_obj, field, value)
    if updates:
        journal.journaliser(
            db, action=journal.PARAMETRES_MODIFIES, acteur=admin, cible_type="parametres", cible_id=settings_obj.id,
            cible_libelle="Paramètres de la plateforme", details={"champs": sorted(updates), "avant": avant, "apres": updates}, requete=request,
        )

    db.commit()
    db.refresh(settings_obj)
    return settings_obj


@router.get("/fiabilite-ia")
def get_fiabilite_ia(_: Utilisateur = Depends(get_current_active_user)) -> Dict[str, Any]:
    """IA-08 — fiabilité mesurée de l'analyse du sentiment et statut d'affichage (« fiable » ou « indicatif »).

    Lue dans le fichier consigné par l'évaluation (nombres agrégés seulement) : aucune donnée d'organisation, même réponse
    pour tous les comptes."""
    return lire_fiabilite().en_dict()


@router.get("/permissions", response_model=List[Dict[str, Any]])
def get_roles_permissions(
    _: Utilisateur = Depends(get_current_active_user),
):
    """
    Retourne la matrice explicite des rôles et permissions de la plateforme IKAN AI.
    """
    return [
        {
            "role": "admin",
            "nom_affichage": "Administrateur",
            "description": "Accès global et configuration complète de la plateforme.",
            "droits": [
                "Créer des organisations, puis modifier, désactiver ou réactiver celles qu'il a créées",
                "Créer, modifier et suspendre les comptes CX Manager (création et modification des responsables d'agence : réservées au CX Manager)",
                "Consulter la facturation et changer manuellement le forfait d'une organisation (changement tracé, avec motif)",
                "Configurer le seuil d'alerte de satisfaction des agences des organisations qu'il a créées (droit prévu par l'API, sans écran dédié dans l'interface actuelle)",
                "Enregistrer les paramètres généraux de la plateforme : la durée de conservation est appliquée (annoncée au client, utilisée par la purge des coordonnées) ; le nom de l'application est enregistré sans être encore repris",
                "Consulter et exporter (fichier JSON) la vue structurelle de la plateforme (organisations, agences, comptes, forfaits) — aucun accès aux données clients ni aux statistiques de satisfaction",
                "Ne gère pas directement les agences ni leurs QR codes : création, modification, désactivation et suppression sont réservées au CX Manager"
            ]
        },
        {
            "role": "cx_manager",
            "nom_affichage": "CX Manager (siège)",
            "description": "Suit l'expérience client de toutes les agences de son organisation.",
            "droits": [
                "Consulter les indicateurs de l'organisation et comparer les agences",
                "Consulter les avis clients de toutes les agences et leur analyse automatique (ton, gravité)",
                "Créer et suivre des problèmes à traiter, définir les actions à mener, fixer le délai de traitement et vérifier qu'un problème est réellement réglé",
                "Consulter les alertes de satisfaction et configurer le seuil d'alerte des agences (droit prévu par l'API, sans écran dédié dans l'interface actuelle)",
                "Consulter les suggestions des clients et mettre à jour leur statut",
                "Consulter les demandes de rappel et enregistrer une réponse au client, ce qui traite la demande",
                "Gérer les agences, leurs QR codes, leurs catégories d'avis et les comptes des responsables d'agence",
                "Consulter la veille des réseaux sociaux"
            ]
        },
        {
            "role": "agency_manager",
            "nom_affichage": "Responsable d'agence",
            "description": "Traite au quotidien les avis clients de son agence.",
            "droits": [
                "Consulter les avis clients de son agence et les prendre en charge",
                "Créer et suivre des problèmes à traiter pour son agence, et terminer les actions dont il est responsable",
                "Consulter les alertes de satisfaction de son agence",
                "Mettre à jour le statut des suggestions de son agence",
                "Traiter les demandes de rappel des clients de son agence",
                "Créer des catégories d'avis pour son agence et modifier celles qu'il a créées",
                "Consulter et exporter (fichier JSON) les statistiques de son agence"
            ]
        }
    ]
