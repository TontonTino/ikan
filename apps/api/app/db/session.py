"""
Configuration de la session SQLAlchemy et connexion à PostgreSQL.
"""
import logging
from collections.abc import Iterator
from urllib.parse import urlparse

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings

logger = logging.getLogger(__name__)

db_url = settings.DATABASE_URL.strip()
if db_url.startswith("postgres://"):
    db_url = db_url.replace("postgres://", "postgresql://", 1)

# Garde-fou : un hôte Supabase connu (direct "*.supabase.co" ou pooler Supavisor
# "*.pooler.supabase.com") est une base de développement partagée, jamais la prod.
# La confondre avec la prod a déjà eu lieu dans l'autre sens (create_all() exécuté
# dessus par erreur, voir app/main.py) — ce garde empêche qu'un futur
# APP_ENV=production réglé par erreur EN LOCAL, toujours pointé sur cette même
# base, active des comportements de prod (Stripe live, etc.) sur une base partagée.
# Neutralisé par défaut (ENFORCE_DB_ISOLATION=False) : la production utilise encore
# Supabase au 29/09/2026 ; à activer lors du basculement vers une base dédiée.
_HOTE_DB = (urlparse(db_url).hostname or "").lower()
if (
    settings.ENFORCE_DB_ISOLATION
    and settings.APP_ENV != "development"
    and ("supabase.co" in _HOTE_DB or "supabase.com" in _HOTE_DB)
):
    raise RuntimeError(
        f"Configuration dangereuse : APP_ENV='{settings.APP_ENV}' (différent de "
        f"'development') mais DATABASE_URL pointe vers un hôte Supabase connu ({_HOTE_DB}). "
        "Cette base est une base de développement partagée, jamais la production. "
        "Vérifiez DATABASE_URL et APP_ENV avant de redémarrer."
    )

# sslmode=require systématique sur toutes les bases distantes (Render PostgreSQL)
if "localhost" not in db_url and "127.0.0.1" not in db_url and "sslmode" not in db_url:
    separator = "&" if "?" in db_url else "?"
    db_url = f"{db_url}{separator}sslmode=require"

engine = create_engine(
    db_url,
    pool_pre_ping=True,           # Vérification de la connexion avant utilisation
    pool_size=5,                   # Taille du pool de connexions
    max_overflow=10,              # Connexions supplémentaires autorisées
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    """Classe de base pour tous les modèles SQLAlchemy."""
    pass


def get_db() -> Iterator[Session]:
    """
    Dépendance FastAPI : fournit une session de base de données, toujours fermée en fin de requête.

    N'intercepte AUCUNE exception. Une erreur SQLAlchemy (connexion perdue, contrainte violée…) remonte au gestionnaire global
    (app/main.py), qui répond 500 avec un message générique et journalise un message masqué. Ne pas la convertir ici en
    HTTPException : le texte d'une erreur SQLAlchemy contient la requête ET ses paramètres (téléphone, e-mail, texte d'un avis),
    qui finiraient dans la réponse et dans le journal. Les autres exceptions (HTTPException, RequestValidationError) remontent
    elles aussi telles quelles : FastAPI les renvoie dans ce générateur au point du `yield`.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        _fermer(db)


def _fermer(db: Session) -> None:
    """Ferme la session (annule toute transaction non validée). Un échec de fermeture est journalisé mais ne remplace jamais
    l'erreur d'origine de la requête : on n'en garde que le type, son message pouvant lui aussi contenir des paramètres."""
    try:
        db.close()
    except Exception as exc:  # noqa: BLE001 — journalisé ; relancer ici masquerait l'exception d'origine en cours de propagation
        logger.warning("Fermeture de la session de base de données impossible : %s", type(exc).__name__)
