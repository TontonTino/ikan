"""
IA-07 — synthèse hebdomadaire par e-mail, chaque lundi à 7 h (heure de Ouagadougou = UTC), sur la semaine écoulée.

Destinataires (comptes actifs, synthèse non désactivée dans leur profil) :
- chef d'agence : la synthèse de SON agence ;
- CX Manager : celle du réseau de son organisation (totaux + une ligne par agence).

Contenu : volume d'avis, satisfaction (part des notes 4 et 5, comme l'indicateur CSAT du tableau de bord) et son évolution sur la
semaine précédente, thèmes les plus cités, points d'attention. AUCUN texte de client, aucun nom de client, aucune coordonnée :
l'e-mail ne contient que des nombres, des noms d'agence et des thèmes.

Envoi sûr :
- une ligne réservée par (destinataire, semaine) AVANT l'envoi (contrainte d'unicité) : jamais deux envois, même si plusieurs
  processus exécutent la tâche ; supprimée si l'envoi échoue, pour un nouvel essai au passage suivant (lundi 10 h) ;
- un destinataire ou une organisation en erreur n'empêche jamais les suivants.
"""
from __future__ import annotations

import html
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable, Optional
from uuid import UUID

from sqlalchemy import and_, delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.agence import Agence
from app.models.analyse_ia import AnalyseIA
from app.models.categorie import Categorie
from app.models.enums import CriticiteType, UserRole
from app.models.feedback import Feedback
from app.models.organisation import Organisation
from app.models.qr_code import QRCode
from app.models.synthese_hebdo_envoi import STATUT_ENVOYEE, STATUT_EN_COURS, SyntheseHebdoEnvoi
from app.models.utilisateur import Utilisateur
from app.services.dashboard_helpers import est_negatif, est_nouveau
from app.services.email_service import envoyer_email

logger = logging.getLogger(__name__)

NB_THEMES = 3
NB_AGENCES_RESEAU = 12            # au-delà, « et N autres agences » : l'e-mail reste lisible sur téléphone
BAISSE_NOTABLE = 5.0              # points de satisfaction perdus d'une semaine à l'autre → point d'attention
MOIS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")

# Palette IKAN AI (e-mail : couleurs en dur, les variables CSS n'existent pas dans un client de messagerie).
VERT, VERT_FONCE, CORAIL, CARMIN, ENCRE, GRIS, FOND, TRAIT = (
    "#3C7830", "#0E3B2E", "#C54825", "#A11A3B", "#0F2A22", "#5B6B64", "#F6F5EF", "#E3E1D8")


# ─────────────────────────── période ───────────────────────────

def semaine_ecoulee(maintenant: Optional[datetime] = None) -> tuple[date, datetime, datetime]:
    """(lundi, début, fin) de la dernière semaine COMPLÈTE, du lundi 0 h au lundi suivant 0 h (UTC = heure de Ouagadougou)."""
    maintenant = maintenant or datetime.now(timezone.utc)
    lundi_courant = maintenant.date() - timedelta(days=maintenant.weekday())
    lundi = lundi_courant - timedelta(days=7)
    debut = datetime.combine(lundi, time.min, tzinfo=timezone.utc)
    return lundi, debut, debut + timedelta(days=7)


def libelle_semaine(lundi: date) -> str:
    dimanche = lundi + timedelta(days=6)
    if lundi.month == dimanche.month:
        return f"du {lundi.day} au {dimanche.day} {MOIS[dimanche.month - 1]} {dimanche.year}"
    fin = f"{dimanche.day} {MOIS[dimanche.month - 1]} {dimanche.year}"
    debut = f"{lundi.day} {MOIS[lundi.month - 1]}" + (f" {lundi.year}" if lundi.year != dimanche.year else "")
    return f"du {debut} au {fin}"


# ─────────────────────────── calcul ───────────────────────────

@dataclass
class Semaine:
    """Chiffres d'une agence (ou du réseau) sur une semaine. Que des nombres et des thèmes."""
    avis: int = 0
    satisfaits: int = 0
    avis_precedente: int = 0
    satisfaits_precedente: int = 0
    themes: list[tuple[str, int]] = field(default_factory=list)
    graves_non_pris: int = 0           # criticité élevée ou critique, encore « nouveau »
    negatifs: int = 0
    discordances: int = 0
    theme_negatif: Optional[tuple[str, int]] = None

    @property
    def satisfaction(self) -> Optional[float]:
        return round(self.satisfaits / self.avis * 100, 1) if self.avis else None

    @property
    def satisfaction_precedente(self) -> Optional[float]:
        return round(self.satisfaits_precedente / self.avis_precedente * 100, 1) if self.avis_precedente else None

    @property
    def evolution(self) -> Optional[float]:
        a, b = self.satisfaction, self.satisfaction_precedente
        return round(a - b, 1) if a is not None and b is not None else None


def _lignes(db: Session, agence_ids: list[UUID], debut: datetime, fin: datetime):
    if not agence_ids:
        return []
    return db.execute(
        select(Feedback, AnalyseIA, Categorie.nom, QRCode.agence_id)
        .join(QRCode, QRCode.id == Feedback.qr_code_id)
        .outerjoin(AnalyseIA, AnalyseIA.feedback_id == Feedback.id)
        .outerjoin(Categorie, Categorie.id == Feedback.categorie_id)
        .where(QRCode.agence_id.in_(agence_ids), Feedback.date_soumission >= debut, Feedback.date_soumission < fin)
    ).all()


def calculer(db: Session, agence_ids: list[UUID], debut: datetime, fin: datetime) -> dict[UUID, Semaine]:
    """Chiffres de la semaine [debut, fin) et satisfaction de la précédente, par agence."""
    resultats = {a: Semaine() for a in agence_ids}
    themes: dict[UUID, Counter] = {a: Counter() for a in agence_ids}
    themes_negatifs: dict[UUID, Counter] = {a: Counter() for a in agence_ids}
    for fb, analyse, theme, agence_id in _lignes(db, agence_ids, debut, fin):
        s = resultats[agence_id]
        s.avis += 1
        s.satisfaits += fb.note >= 4
        if theme:
            themes[agence_id][theme] += 1
        if est_negatif(fb, analyse):
            s.negatifs += 1
            if theme:
                themes_negatifs[agence_id][theme] += 1
        if analyse is not None:
            s.discordances += bool(analyse.discordance_detectee)
            if analyse.criticite in (CriticiteType.ELEVEE, CriticiteType.CRITIQUE) and est_nouveau(fb):
                s.graves_non_pris += 1
    for fb, _a, _t, agence_id in _lignes(db, agence_ids, debut - timedelta(days=7), debut):
        resultats[agence_id].avis_precedente += 1
        resultats[agence_id].satisfaits_precedente += fb.note >= 4
    for a in agence_ids:
        resultats[a].themes = themes[a].most_common(NB_THEMES)
        resultats[a].theme_negatif = (themes_negatifs[a].most_common(1) or [None])[0]
    return resultats


def cumuler(semaines: Iterable[Semaine]) -> Semaine:
    total, themes, negatifs = Semaine(), Counter(), Counter()
    for s in semaines:
        total.avis += s.avis
        total.satisfaits += s.satisfaits
        total.avis_precedente += s.avis_precedente
        total.satisfaits_precedente += s.satisfaits_precedente
        total.graves_non_pris += s.graves_non_pris
        total.negatifs += s.negatifs
        total.discordances += s.discordances
        themes.update(dict(s.themes))
        if s.theme_negatif:
            negatifs[s.theme_negatif[0]] += s.theme_negatif[1]
    total.themes = themes.most_common(NB_THEMES)
    total.theme_negatif = (negatifs.most_common(1) or [None])[0]
    return total


def points_d_attention(s: Semaine) -> list[str]:
    """Phrases courtes, du plus urgent au moins urgent. Jamais de texte de client."""
    if s.avis == 0:
        return ["Aucun avis cette semaine : vérifiez que le QR code est bien visible et accessible aux clients."]
    points = []
    if s.graves_non_pris:
        points.append(f"{_n(s.graves_non_pris, 'avis grave attend', 'avis graves attendent')} encore une prise en charge.")
    if s.evolution is not None and s.evolution <= -BAISSE_NOTABLE:
        points.append(f"La satisfaction a baissé de {_pts(-s.evolution)} par rapport à la semaine précédente.")
    if s.theme_negatif and s.theme_negatif[1] >= 2:
        points.append(f"Thème le plus cité dans les avis négatifs : {s.theme_negatif[0]} ({_n(s.theme_negatif[1], 'avis', 'avis')}).")
    if s.discordances:
        points.append(f"{_n(s.discordances, 'avis a', 'avis ont')} une bonne note mais un commentaire négatif, ou l’inverse : à relire.")
    return points or ["Rien d’urgent cette semaine."]


def _n(n: int, singulier: str, pluriel: str) -> str:
    return f"{n} {singulier if n == 1 else pluriel}"


def _pct(v: Optional[float]) -> str:
    return "—" if v is None else f"{v:.0f} %".replace(".", ",") if float(v).is_integer() else f"{v:.1f} %".replace(".", ",")


def _pts(v: float) -> str:
    texte = f"{v:.0f}" if float(v).is_integer() else f"{v:.1f}".replace(".", ",")
    return f"{texte} point" + ("" if abs(v) <= 1 else "s")


# ─────────────────────────── rendu ───────────────────────────

def _evolution_html(s: Semaine) -> str:
    if s.evolution is None:
        return f'<span style="color:{GRIS}">pas de comparaison possible</span>'
    if s.evolution == 0:
        return f'<span style="color:{GRIS}">stable</span>'
    couleur, signe = (VERT, "+") if s.evolution > 0 else (CARMIN, "−")
    return f'<span style="color:{couleur};font-weight:600">{signe}{_pts(abs(s.evolution))}</span> <span style="color:{GRIS}">vs semaine précédente</span>'


def _tuile(valeur: str, libelle: str, detail: str = "") -> str:
    return (
        f'<td style="width:48%;padding:16px;background:{FOND};border-radius:12px;vertical-align:top">'
        f'<div style="font-size:12px;color:{GRIS};text-transform:uppercase;letter-spacing:.04em">{libelle}</div>'
        f'<div style="font-size:28px;font-weight:700;color:{ENCRE};margin-top:4px">{valeur}</div>'
        + (f'<div style="font-size:13px;margin-top:4px">{detail}</div>' if detail else "")
        + "</td>"
    )


def _section(titre: str, contenu: str) -> str:
    return (f'<h2 style="font-size:15px;color:{ENCRE};margin:28px 0 10px">{titre}</h2>{contenu}')


def _liste(points: list[str], couleur: str) -> str:
    items = "".join(
        f'<tr><td style="width:14px;vertical-align:top;padding:6px 0"><div style="width:8px;height:8px;border-radius:4px;'
        f'background:{couleur};margin-top:6px"></div></td><td style="padding:4px 0 4px 6px;font-size:14px;line-height:1.5;color:{ENCRE}">'
        f"{html.escape(p)}</td></tr>"
        for p in points
    )
    return f'<table role="presentation" style="width:100%;border-collapse:collapse">{items}</table>'


def _themes_html(s: Semaine) -> str:
    if not s.themes:
        return f'<p style="font-size:14px;color:{GRIS};margin:0">Aucun thème choisi par les clients cette semaine.</p>'
    return _liste([f"{t} — {_n(n, 'avis', 'avis')}" for t, n in s.themes], VERT)


def _gabarit(titre: str, sous_titre: str, corps: str) -> str:
    lien = html.escape(settings.PUBLIC_DASHBOARD_URL.rstrip("/"), quote=True)
    return f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{html.escape(titre)}</title></head>
<body style="margin:0;padding:0;background:{FOND};font-family:Poppins,Segoe UI,Arial,sans-serif">
<table role="presentation" style="width:100%;border-collapse:collapse;background:{FOND}"><tr><td style="padding:24px 12px">
<table role="presentation" style="width:100%;max-width:600px;margin:0 auto;border-collapse:collapse;background:#FFFFFF;border-radius:16px;overflow:hidden">
<tr><td style="background:{VERT_FONCE};padding:20px 28px;color:#FFFFFF;font-size:18px;font-weight:700;letter-spacing:.02em">IKAN AI</td></tr>
<tr><td style="padding:28px">
<h1 style="font-size:22px;line-height:1.3;color:{ENCRE};margin:0">{html.escape(titre)}</h1>
<p style="font-size:14px;color:{GRIS};margin:6px 0 0">{html.escape(sous_titre)}</p>
{corps}
<table role="presentation" style="margin:32px 0 0;border-collapse:collapse"><tr><td style="background:{CORAIL};border-radius:12px">
<a href="{lien}" style="display:inline-block;padding:14px 22px;color:#FFFFFF;font-size:15px;font-weight:600;text-decoration:none">Ouvrir le tableau de bord</a>
</td></tr></table>
</td></tr>
<tr><td style="padding:18px 28px;border-top:1px solid {TRAIT};font-size:12px;line-height:1.6;color:{GRIS}">
Vous recevez cette synthèse chaque lundi. Pour ne plus la recevoir : Paramètres, puis « Synthèse hebdomadaire », dans IKAN AI.
</td></tr></table></td></tr></table></body></html>"""


def _tuiles(s: Semaine) -> str:
    return (
        '<table role="presentation" style="width:100%;border-collapse:collapse;margin:20px 0 0"><tr>'
        + _tuile(str(s.avis), "Avis reçus", f'<span style="color:{GRIS}">{s.avis_precedente} la semaine précédente</span>')
        + '<td style="width:12px;font-size:0;line-height:0">&nbsp;</td>'
        + _tuile(_pct(s.satisfaction), "Satisfaction", _evolution_html(s))
        + "</tr></table>"
    )


def email_agence(nom_agence: str, lundi: date, s: Semaine) -> tuple[str, str]:
    """(sujet, corps HTML) de la synthèse d'une agence."""
    periode = libelle_semaine(lundi)
    corps = (_tuiles(s) + _section("Points d’attention", _liste(points_d_attention(s), CORAIL))
             + _section("Thèmes les plus cités", _themes_html(s)))
    return (f"IKAN AI — {nom_agence} : votre semaine {periode}",
            _gabarit(f"Votre semaine à {nom_agence}", f"Avis reçus {periode}", corps))


def email_reseau(nom_organisation: str, lundi: date, total: Semaine, agences: list[tuple[str, Semaine]]) -> tuple[str, str]:
    """(sujet, corps HTML) de la synthèse du réseau : totaux + une ligne par agence, les moins satisfaites d'abord."""
    periode = libelle_semaine(lundi)
    triees = sorted(agences, key=lambda a: (a[1].satisfaction is None, a[1].satisfaction if a[1].satisfaction is not None else 0, a[0]))
    lignes = "".join(
        f'<tr><td style="padding:10px 8px;border-top:1px solid {TRAIT};font-size:14px;color:{ENCRE}">{html.escape(nom)}</td>'
        f'<td style="padding:10px 8px;border-top:1px solid {TRAIT};font-size:14px;text-align:right">{s.avis}</td>'
        f'<td style="padding:10px 8px;border-top:1px solid {TRAIT};font-size:14px;text-align:right">{_pct(s.satisfaction)}</td>'
        f'<td style="padding:10px 8px;border-top:1px solid {TRAIT};font-size:14px;text-align:right;'
        f'color:{CORAIL if s.graves_non_pris else GRIS};font-weight:{600 if s.graves_non_pris else 400}">{s.graves_non_pris}</td></tr>'
        for nom, s in triees[:NB_AGENCES_RESEAU]
    )
    reste = len(triees) - NB_AGENCES_RESEAU
    entete = "".join(
        f'<th style="padding:6px 8px;font-size:12px;font-weight:600;color:{GRIS};text-align:{al}">{t}</th>'
        for t, al in (("Agence", "left"), ("Avis", "right"), ("Satisfaction", "right"), ("À prendre en charge", "right")))
    tableau = (f'<table role="presentation" style="width:100%;border-collapse:collapse"><tr>{entete}</tr>{lignes}</table>'
               + (f'<p style="font-size:13px;color:{GRIS};margin:8px 0 0">et {_n(reste, "autre agence", "autres agences")} '
                  "dans le tableau de bord.</p>" if reste > 0 else ""))
    points = points_d_attention(total)
    sans_avis = [nom for nom, s in agences if s.avis == 0]
    if total.avis and sans_avis:
        points.append(f"{_n(len(sans_avis), 'agence n’a reçu', 'agences n’ont reçu')} aucun avis : "
                      + ", ".join(sorted(sans_avis)[:5]) + ("…" if len(sans_avis) > 5 else "") + ".")
    corps = (_tuiles(total) + _section("Points d’attention", _liste(points, CORAIL))
             + _section("Agences, les moins satisfaites d’abord", tableau) + _section("Thèmes les plus cités", _themes_html(total)))
    return (f"IKAN AI — {nom_organisation} : la semaine du réseau {periode}",
            _gabarit(f"La semaine du réseau {nom_organisation}", f"Avis reçus {periode}, {_n(len(agences), 'agence', 'agences')}", corps))


# ─────────────────────────── envoi ───────────────────────────

@dataclass
class Bilan:
    envoyees: int = 0
    deja_envoyees: int = 0
    echecs: int = 0


def _reserver(db: Session, utilisateur_id: UUID, lundi: date) -> bool:
    db.add(SyntheseHebdoEnvoi(utilisateur_id=utilisateur_id, semaine=lundi, statut=STATUT_EN_COURS))
    try:
        db.commit()
        return True
    except IntegrityError:
        db.rollback()
        return False


def _confirmer(db: Session, utilisateur_id: UUID, lundi: date, envoyee: bool) -> None:
    condition = and_(SyntheseHebdoEnvoi.utilisateur_id == utilisateur_id, SyntheseHebdoEnvoi.semaine == lundi)
    if envoyee:
        db.query(SyntheseHebdoEnvoi).filter(condition).update({"statut": STATUT_ENVOYEE})
    else:
        db.execute(delete(SyntheseHebdoEnvoi).where(condition))      # nouvel essai au passage suivant
    db.commit()


def _envoyer(db: Session, bilan: Bilan, destinataire: Utilisateur, lundi: date, sujet: str, corps: str) -> None:
    if not _reserver(db, destinataire.id, lundi):
        bilan.deja_envoyees += 1
        return
    ok = envoyer_email(destinataire.email, sujet, corps)
    _confirmer(db, destinataire.id, lundi, ok)
    if ok:
        bilan.envoyees += 1
    else:
        bilan.echecs += 1


def _destinataires(db: Session, role: UserRole, organisation_id: UUID) -> list[Utilisateur]:
    return db.query(Utilisateur).filter(
        Utilisateur.organisation_id == organisation_id, Utilisateur.role == role, Utilisateur.active.is_(True),
        Utilisateur.synthese_hebdo_active.is_(True),
    ).order_by(Utilisateur.email).all()


def envoyer_syntheses(db: Session, maintenant: Optional[datetime] = None) -> Bilan:
    """Envoie les synthèses de la semaine écoulée à tous les destinataires qui ne l'ont pas encore reçue."""
    lundi, debut, fin = semaine_ecoulee(maintenant)
    bilan = Bilan()
    for organisation in db.query(Organisation).filter(Organisation.active.is_(True)).order_by(Organisation.nom).all():
        try:
            agences = db.query(Agence).filter(Agence.organisation_id == organisation.id, Agence.active.is_(True)).order_by(Agence.nom).all()
            if not agences:
                continue
            chiffres = calculer(db, [a.id for a in agences], debut, fin)
            par_id = {a.id: a for a in agences}
            for chef in _destinataires(db, UserRole.AGENCY_MANAGER, organisation.id):
                if chef.agence_id in par_id:
                    _envoyer(db, bilan, chef, lundi, *email_agence(par_id[chef.agence_id].nom, lundi, chiffres[chef.agence_id]))
            cx = _destinataires(db, UserRole.CX_MANAGER, organisation.id)
            if cx:
                sujet, corps = email_reseau(organisation.nom, lundi, cumuler(chiffres.values()), [(a.nom, chiffres[a.id]) for a in agences])
                for destinataire in cx:
                    _envoyer(db, bilan, destinataire, lundi, sujet, corps)
        except Exception:  # noqa: BLE001 — une organisation en erreur n'empêche pas les suivantes
            db.rollback()
            logger.exception("Synthèse hebdomadaire impossible pour une organisation (id=%s)", organisation.id)
            bilan.echecs += 1
    logger.info("Synthèses hebdomadaires (semaine du %s) : %d envoyée(s), %d déjà envoyée(s), %d échec(s)",
                lundi, bilan.envoyees, bilan.deja_envoyees, bilan.echecs)
    return bilan


def executer_syntheses_planifiees() -> None:
    """Point d'entrée du planificateur (lundi 7 h, nouvel essai à 10 h)."""
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        envoyer_syntheses(db)
    finally:
        db.close()
