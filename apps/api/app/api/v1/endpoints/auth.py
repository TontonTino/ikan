"""
Endpoints d'authentification — login, logout, refresh, profil courant.
"""
from datetime import timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_current_active_user, get_utilisateur_mot_de_passe_a_changer_tolere
from app.core import demo
from app.core.config import settings
from app.core.login_throttle import noter_echec, noter_succes, verifier_avant_connexion
from app.core.security import (
    create_access_token,
    create_refresh_token,
    get_password_hash,
    verify_password,
    decode_token,
)
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.utilisateur import Utilisateur
from app.schemas.mot_de_passe import MESSAGE_MOT_DE_PASSE_IDENTIQUE, exiger_mot_de_passe_acceptable
from app.services import journal_audit as journal
from app.services.comptes import requete_comptes_utilisables
from app.schemas.auth import (
    AgentTokenResponse, ChangerMotDePasseRequest, DemoInfo, EntreeDemoRequest, LoginRequest, TokenResponse,
    UpdateMeRequest, UserPublic,
)

router = APIRouter()

COOKIE_SECURE = settings.APP_ENV == "production"
COOKIE_SAMESITE = "none" if COOKIE_SECURE else "lax"


def _journaliser_connexion(db: Session, request: Request, email: str, action: str) -> None:
    """Journal d'audit d'un échec ou d'une limitation de connexion : au plus UNE ligne par (adresse tronquée, compte) et par fenêtre de
    15 minutes, écrite dans un fil séparé. NE LÈVE JAMAIS et ne retarde jamais la réponse 401/429. L'e-mail saisi n'est enregistré QUE
    s'il correspond à un compte existant ; sinon seule la mention « compte inconnu » l'est (ni la valeur saisie, ni son hachage)."""
    try:
        journal.journaliser_independant(
            db, action=action, acteur=None, resultat="refus", requete=request, dedoublonner_fenetre=True, differe=True,
            email_a_resoudre=email,
        )
    except Exception:  # noqa: BLE001 — déjà sans exception par construction ; ceinture et bretelles
        pass


@router.post("/login", response_model=TokenResponse)
def login(
    credentials: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """
    Authentification par email/mot de passe.
    Retourne les tokens dans le corps de réponse JSON ET dans des cookies HTTP-only.
    """
    email = (credentials.email or "").strip().lower()
    pwd = (credentials.password or credentials.mot_de_passe or "").strip()

    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="L'email est requis",
        )

    if not pwd:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Le mot de passe est requis",
        )

    # Trop d'échecs récents pour ce couple (IP, e-mail) ou cette IP : 429 avant toute vérification (aucune fuite d'existence).
    try:
        verifier_avant_connexion(request, email)
    except HTTPException as limite:
        if limite.status_code == status.HTTP_429_TOO_MANY_REQUESTS:
            _journaliser_connexion(db, request, email, journal.CONNEXION_LIMITEE)
        raise

    # Compte désactivé OU organisation désactivée : même réponse qu'un mauvais mot de passe (rien n'est révélé).
    user = requete_comptes_utilisables(db).filter(
        func.lower(Utilisateur.email) == email,  # égalité sans casse ; `ilike` traitait « _ » et « % » comme des jokers
    ).first()

    if not user or not verify_password(pwd, user.mot_de_passe_hash):
        noter_echec(request, email)
        _journaliser_connexion(db, request, email, journal.CONNEXION_ECHOUEE)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email ou mot de passe incorrect",
        )

    noter_succes(request, email)
    return _ouvrir_session(response, user, "Connexion réussie")


def _ouvrir_session(response: Response, user: Utilisateur, message: str) -> TokenResponse:
    """Jetons d'accès et de rafraîchissement, posés en cookies HTTP-only et renvoyés dans le corps (connexion et entrée démo)."""
    access_token = create_access_token(subject=str(user.id))
    refresh_token = create_refresh_token(subject=str(user.id))

    # Cookies HTTP-only (optionnel / fallback)
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 3600,
    )

    return TokenResponse(
        message=message,
        user=UserPublic.model_validate(user),
        access_token=access_token,
        refresh_token=refresh_token,
        token_type="bearer",
    )


# ── Démonstration publique (app/core/demo.py) ──────────────────────────────────────────────────────────────────────────────────
# Hors démo, les deux routes répondent 404 et n'ouvrent rien (le dashboard de production ne les appelle jamais).

def _exiger_demo() -> None:
    if not demo.demo_active():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not Found")


@router.get("/demo", response_model=DemoInfo)
def infos_demo():
    """Rôles proposés à l'entrée de la démonstration (le dashboard affiche un bouton par rôle)."""
    _exiger_demo()
    return DemoInfo(roles=[role.value for role in demo.comptes_demo()])


@router.post("/demo", response_model=TokenResponse)
def entrer_dans_la_demo(data: EntreeDemoRequest, response: Response, db: Session = Depends(get_db)):
    """Entrée sans mot de passe dans la démonstration, sur le compte d'entrée du rôle choisi."""
    _exiger_demo()
    email = demo.comptes_demo().get(data.role)
    if not email:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ce rôle n'est pas proposé dans la démonstration.")
    user = requete_comptes_utilisables(db).filter(func.lower(Utilisateur.email) == email, Utilisateur.role == data.role).first()
    if not user:
        # Base pas encore remplie, ou compte d'entrée retiré : la remise à zéro de la nuit le restaure.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La démonstration est en cours de préparation. Réessayez dans quelques minutes.",
        )
    return _ouvrir_session(response, user, "Bienvenue dans la démonstration")


@router.post("/logout")
def logout(response: Response):
    """Déconnexion — supprime les cookies d'authentification.

    Mêmes attributs qu'à la pose (Secure, SameSite) : sans eux, un navigateur peut ignorer la suppression d'un cookie SameSite=None.
    """
    for nom in ("access_token", "refresh_token"):
        response.delete_cookie(nom, httponly=True, secure=COOKIE_SECURE, samesite=COOKIE_SAMESITE)
    return {"message": "Déconnexion réussie"}


@router.post("/refresh", response_model=TokenResponse)
def refresh_token(
    request: Request,
    response: Response,
    refresh_token: str | None = None,
    db: Session = Depends(get_db),
):
    """Rafraîchit le token d'accès depuis le refresh token.

    Le dashboard n'a jamais accès au jeton (cookie HttpOnly) : il est lu dans le cookie « refresh_token » posé à la connexion.
    Le paramètre de requête reste accepté pour les clients qui transmettent le jeton eux-mêmes (tests, outils).
    Avant cette correction, seul le paramètre était lu : le dashboard ne pouvait jamais prolonger la session.
    """
    refresh_token = request.cookies.get("refresh_token") or refresh_token

    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Token de rafraîchissement invalide ou expiré",
    )

    if not refresh_token:
        raise credentials_exception

    payload = decode_token(refresh_token)
    if payload is None or payload.get("type") != "refresh":
        raise credentials_exception

    try:
        identifiant = UUID(str(payload.get("sub")))
    except ValueError:
        raise credentials_exception from None
    user = requete_comptes_utilisables(db).filter(Utilisateur.id == identifiant).first()

    if not user:
        raise credentials_exception

    new_access_token = create_access_token(subject=str(user.id))
    response.set_cookie(
        key="access_token",
        value=new_access_token,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite=COOKIE_SAMESITE,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )

    return TokenResponse(
        message="Token rafraîchi",
        user=UserPublic.model_validate(user),
        access_token=new_access_token,
        refresh_token=refresh_token,
        token_type="bearer",
    )


@router.get("/me", response_model=UserPublic)
def get_me(current_user: Utilisateur = Depends(get_utilisateur_mot_de_passe_a_changer_tolere)):
    """Retourne le profil de l'utilisateur connecté."""
    return UserPublic.model_validate(current_user)


@router.patch("/me", response_model=UserPublic)
def update_me(
    data: UpdateMeRequest,
    db: Session = Depends(get_db),
    current_user: Utilisateur = Depends(get_current_active_user),
):
    """
    Modifie SON PROPRE nom/prénom/email — accessible à tout utilisateur authentifié
    (CX Manager, Agency Manager, Admin). role/organisation_id/agence_id n'existent
    pas dans UpdateMeRequest : impossibles à modifier via cet endpoint, même en
    les ajoutant manuellement au payload (Pydantic les ignore silencieusement).

    Le JWT encode l'identité par id (jamais par email, voir create_access_token) :
    changer son email ne casse donc jamais la session en cours.
    """
    updates = data.model_dump(exclude_unset=True)

    if "delai_alerte_negatif_heures" in updates and current_user.role != UserRole.CX_MANAGER:
        # Refus explicite (et non ignoré en silence) : un formulaire qui croit enregistrer ne doit pas échouer sans le dire.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Le délai d'alerte des avis négatifs est réservé au CX Manager.",
        )

    if "synthese_hebdo_active" in updates and current_user.role not in (UserRole.AGENCY_MANAGER, UserRole.CX_MANAGER):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La synthèse hebdomadaire est envoyée aux chefs d'agence et aux CX Managers seulement.",
        )

    if updates.get("email"):
        nouvel_email = updates["email"].strip().lower()
        if nouvel_email != current_user.email.lower():
            demo.refuser_si_compte_demo(current_user)   # sinon le bouton d'entrée de la démo ne trouverait plus le compte
        if nouvel_email != current_user.email.lower():
            existing = db.query(Utilisateur).filter(
                Utilisateur.email.ilike(nouvel_email),
                Utilisateur.id != current_user.id,
            ).first()
            if existing:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Cet email est déjà utilisé par un autre compte.",
                )
        updates["email"] = nouvel_email

    for field, value in updates.items():
        setattr(current_user, field, value)

    db.commit()
    db.refresh(current_user)
    return UserPublic.model_validate(current_user)


@router.post("/me/mot-de-passe")
def changer_mot_de_passe(
    data: ChangerMotDePasseRequest,
    request: Request = None,
    db: Session = Depends(get_db),
    current_user: Utilisateur = Depends(get_utilisateur_mot_de_passe_a_changer_tolere),
):
    """Change son propre mot de passe — exige l'ancien mot de passe."""
    demo.refuser_si_compte_demo(current_user)
    exiger_mot_de_passe_acceptable(data.nouveau_mot_de_passe, current_user.email)
    if not verify_password(data.ancien_mot_de_passe, current_user.mot_de_passe_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ancien mot de passe incorrect.",
        )

    # Après la vérification de l'ancien mot de passe (sinon la réponse servirait à deviner le mot de passe actuel) ; comparaison sur le
    # HACHAGE existant, valeur déjà normalisée (espaces de bord retirés, comme à la connexion).
    if verify_password(data.nouveau_mot_de_passe, current_user.mot_de_passe_hash):
        raise HTTPException(status_code=422, detail=MESSAGE_MOT_DE_PASSE_IDENTIQUE)

    current_user.mot_de_passe_hash = get_password_hash(data.nouveau_mot_de_passe)
    current_user.doit_changer_mot_de_passe = False   # AD-04 : le compte a choisi SON mot de passe, accès complet rétabli
    journal.journaliser(     # même transaction que le changement ; aucune valeur, seulement « changement : oui »
        db, action=journal.COMPTE_MOT_DE_PASSE_MODIFIE, acteur=current_user, cible_type="utilisateur", cible_id=current_user.id,
        cible_libelle=current_user.email, organisation_id=current_user.organisation_id, details={"changement": "oui"}, requete=request,
    )
    db.commit()
    return {"message": "Mot de passe mis à jour."}


@router.get("/agent-token", response_model=AgentTokenResponse)
def get_agent_token(current_user: Utilisateur = Depends(get_current_active_user)):
    """
    Jeton d'accès court pour l'agent IA YAM (service séparé, autre domaine).

    Le cookie de session HTTP-only n'est pas envoyé à l'agent (autre site) et
    n'est pas lisible par le JavaScript du dashboard : le dashboard demande donc
    ici, session cookie à l'appui, un jeton d'accès qu'il garde UNIQUEMENT en
    mémoire et présente en Bearer à l'agent. Même format, même durée de vie
    (ACCESS_TOKEN_EXPIRE_MINUTES) et même contrôle d'organisation que le jeton
    de session. Réservé aux rôles qui ont accès à YAM : CX Manager et Agency Manager (questions sur les avis), Direction
    (questions sur les seuls chiffres agrégés, route /agent/direction/ask ; l'agent lui ferme toutes les autres routes).
    """
    roles = {current_user.role, getattr(current_user, "role_secondaire", None)}
    if not roles & {UserRole.CX_MANAGER, UserRole.AGENCY_MANAGER, UserRole.DIRECTION}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="L'assistant YAM est réservé aux CX Managers, aux Agency Managers et à la Direction.",
        )
    return AgentTokenResponse(
        access_token=create_access_token(subject=str(current_user.id)),
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )
