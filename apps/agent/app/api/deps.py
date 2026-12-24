"""
Dépendances FastAPI — authentification et RBAC.

Ce service ne fait AUCUNE émission de token (pas de /login ici) : il se
contente de VÉRIFIER les tokens JWT émis par le backend principal au login,
en utilisant la même SECRET_KEY / ALGORITHM (voir .env.example). Le rôle de
l'utilisateur est relu depuis la table `utilisateurs` (modèle readonly),
exactement comme le fait apps/api/app/api/deps.py côté backend principal.
"""
import logging
from typing import Optional
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config.settings import settings
from app.db.session import get_db
from app.models.enums import UserRole
from app.models.readonly import Organisation, Utilisateur

security_scheme = HTTPBearer(auto_error=False)
logger = logging.getLogger(__name__)


def decode_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except JWTError:
        return None


def get_current_user(
    request: Request,
    auth_header: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
    db: Session = Depends(get_db),
) -> Utilisateur:
    """Extrait l'utilisateur courant : en-tête Authorization Bearer en priorité,
    sinon cookie 'access_token' (posé par le backend principal au login)."""
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Non authentifié",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if auth_header:
        token = auth_header.credentials
    else:
        token = request.cookies.get("access_token")

    if not token:
        raise credentials_exception

    payload = decode_token(token)
    if payload is None or payload.get("type") != "access":
        raise credentials_exception

    user_id: str = payload.get("sub")
    if not user_id:
        raise credentials_exception

    # Compte actif ET organisation active (même règle que apps/api : une organisation désactivée n'a plus aucun accès, YAM compris).
    user = (
        db.query(Utilisateur)
        .filter(
            Utilisateur.id == UUID(user_id),
            Utilisateur.active == True,  # noqa: E712
            Utilisateur.organisation_id.not_in(select(Organisation.id).where(Organisation.active.is_(False))),
        )
        .first()
    )
    if not user:
        raise credentials_exception

    return user


MESSAGE_YAM_RESERVE = "L'assistant YAM est réservé aux CX Managers et Agency Managers."

# Rôles admis sur /agent/* : EXACTEMENT ceux de apps/api (get_cx_or_agency_manager et GET /auth/agent-token).
# L'Admin en est exclu : il ne voit jamais les données clients. Refuser seulement la délivrance du jeton d'agent ne
# suffit pas, car son jeton de session a le même format et la même signature ; c'est donc ici que l'accès se ferme.
ROLES_AGENT: frozenset[UserRole] = frozenset({UserRole.CX_MANAGER, UserRole.AGENCY_MANAGER})


def require_agent_access(current_user: Utilisateur = Depends(get_current_user)) -> Utilisateur:
    if current_user.role not in ROLES_AGENT:
        # Le rôle est journalisé (utile pour repérer un client mal configuré) ; ni e-mail ni jeton.
        logger.warning("Accès YAM refusé : rôle %s non autorisé (utilisateur %s)", current_user.role.value, current_user.id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=MESSAGE_YAM_RESERVE)
    return current_user


MESSAGE_YAM_DIRECTION = "Cet espace de YAM est réservé à la Direction."


def require_direction(current_user: Utilisateur = Depends(get_current_user)) -> Utilisateur:
    """YAM Direction : rôle Direction en rôle principal ou cumulé. Les autres routes de YAM restent fermées à la Direction
    (ROLES_AGENT) : elle n'interroge jamais les avis un par un, seulement les chiffres agrégés."""
    roles = {current_user.role, getattr(current_user, "role_secondaire", None)}
    if UserRole.DIRECTION not in roles:
        logger.warning("Accès YAM Direction refusé : rôle %s (utilisateur %s)", current_user.role.value, current_user.id)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=MESSAGE_YAM_DIRECTION)
    return current_user


def jeton_brut(request: Request, auth_header: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme)) -> str:
    """Le jeton présenté par l'appelant (même lecture que get_current_user), pour le transmettre à l'API principale."""
    return auth_header.credentials if auth_header else (request.cookies.get("access_token") or "")
