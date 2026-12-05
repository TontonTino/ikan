"""
Pose les questions types de managers (questions.yaml) au VRAI modèle de YAM et signale les réponses fausses ou inventées.

Lancé À LA MAIN uniquement (jamais en CI : chaque question coûte un à deux appels payants à Groq).

  cd apps/agent
  # 1. À blanc : modèle simulé, aucun appel payant — vérifie la base, les comptes et les requêtes oracle.
  DATABASE_URL=postgresql://…/base_de_demo python -m evaluation.qualite_reponses.evaluer_reponses
  # 2. Pour de vrai (≈ 30 à 60 appels) :
  DATABASE_URL=… GROQ_API_KEY=… python -m evaluation.qualite_reponses.evaluer_reponses --appels-reels --sortie rapport.md

Garanties :
  - la base de PRODUCTION protégée est refusée avant toute connexion, sans contournement ;
  - RIEN n'est écrit : tout se passe dans une transaction annulée à la fin (les conversations créées par YAM incluses) ;
  - chaque question passe par le vrai endpoint POST /agent/ask, avec un jeton du vrai compte du rôle demandé :
    RBAC, restriction d'agence et garde-fous sont exactement ceux de la production ;
  - plafond d'appels au modèle (--max-appels) : l'évaluation s'arrête net s'il est atteint.

Verdicts : juste · fausse (fait attendu absent ou contenu interdit) · inventee (chiffre non traçable, ou signalé par
YAM lui-même) · erreur (technique). Les réponses attendues sont calculées par des requêtes SQL indépendantes de YAM.
"""
from __future__ import annotations

import argparse
import os
import sys
import uuid
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import yaml

QUESTIONS_PAR_DEFAUT = Path(__file__).with_name("questions.yaml")
CTE_AVIS = """
WITH avis AS (
    SELECT f.id, f.note, f.commentaire, f.date_soumission, a.id AS agence_id, a.nom AS agence,
           ai.sentiment::text AS sentiment, ai.criticite::text AS criticite, ai.theme_principal AS theme,
           ai.discordance_detectee AS discordance
    FROM feedbacks f
    JOIN qr_codes q ON q.id = f.qr_code_id
    JOIN agences a ON a.id = q.agence_id
    LEFT JOIN analyses_ia ai ON ai.feedback_id = f.id
    WHERE a.organisation_id = :org
      AND f.date_soumission >= now() - make_interval(days => :jours) AND f.date_soumission < now()
)
"""


class EvaluationRefusee(RuntimeError):
    """Refus avant tout appel : le message est destiné à l'utilisateur."""


class PlafondAtteint(RuntimeError):
    """Le nombre maximal d'appels au modèle est atteint : on s'arrête plutôt que de dépenser plus."""


def charger_questions(chemin: Path = QUESTIONS_PAR_DEFAUT) -> list[dict[str, Any]]:
    with chemin.open(encoding="utf-8") as fichier:
        return yaml.safe_load(fichier)


# --------------------------------------------------------------------------- garde-fous et environnement

def verifier_cible(appels_reels: bool) -> str:
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        raise EvaluationRefusee("DATABASE_URL est vide : indiquez la base de DÉMO à évaluer.")
    from app.config.garde_production import est_base_de_production  # import tardif : settings lus à l'import

    if est_base_de_production(url):
        raise EvaluationRefusee("Refusé : DATABASE_URL vise la base de PRODUCTION. Aucune connexion n'a été ouverte.")
    if appels_reels and not os.environ.get("GROQ_API_KEY"):
        raise EvaluationRefusee("--appels-reels demandé mais GROQ_API_KEY est vide.")
    return url


@contextmanager
def session_annulee(url: str) -> Iterator[Any]:
    """Session dont TOUT est annulé à la fin, même les commit() faits par YAM (points de sauvegarde)."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    moteur = create_engine(url, pool_pre_ping=True)
    connexion = moteur.connect()
    transaction = connexion.begin()
    session = Session(bind=connexion, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connexion.close()
        moteur.dispose()


@contextmanager
def modele_compte(appels_reels: bool, max_appels: int) -> Iterator[Counter[str]]:
    """Compte (et plafonne) les appels au modèle ; sans --appels-reels, remplace le modèle par une doublure."""
    from app.providers import llm_provider
    from app.providers.llm_provider import TexteGenere

    original = llm_provider.generate_text
    compteur: Counter[str] = Counter()

    def _appel(system_prompt: str, user_prompt: str, **options: Any) -> Any:
        if compteur["appels"] >= max_appels:
            raise PlafondAtteint(f"Plafond de {max_appels} appels au modèle atteint : évaluation arrêtée.")
        compteur["appels"] += 1
        if appels_reels:
            return original(system_prompt, user_prompt, **options)
        texte = TexteGenere("[MODÈLE SIMULÉ] Réponse factice : aucun appel au fournisseur n'a été fait.")
        texte.finish_reason = "stop"
        return texte

    llm_provider.generate_text = _appel
    try:
        yield compteur
    finally:
        llm_provider.generate_text = original


# --------------------------------------------------------------------------- données de référence

def resoudre_organisation(session: Any, nom: str) -> uuid.UUID:
    from app.models.readonly import Organisation

    trouvees = session.query(Organisation.id).filter(Organisation.nom == nom, Organisation.active.is_(True)).all()
    if len(trouvees) != 1:
        raise EvaluationRefusee(f"Organisation « {nom} » introuvable ou ambiguë ({len(trouvees)} résultat(s)).")
    return trouvees[0][0]


def agences_de(session: Any, organisation_id: uuid.UUID) -> dict[str, uuid.UUID]:
    from app.models.readonly import Agence

    return {nom: id_ for id_, nom in session.query(Agence.id, Agence.nom).filter(Agence.organisation_id == organisation_id)}


def compte_pour(session: Any, organisation_id: uuid.UUID, role: str, agence_id: uuid.UUID | None) -> uuid.UUID:
    from app.models.enums import UserRole
    from app.models.readonly import Utilisateur

    requete = session.query(Utilisateur.id).filter(
        Utilisateur.organisation_id == organisation_id, Utilisateur.role == UserRole(role), Utilisateur.active.is_(True),
    )
    if role == UserRole.AGENCY_MANAGER.value:
        requete = requete.filter(Utilisateur.agence_id == agence_id)
    compte = requete.order_by(Utilisateur.id).first()
    if compte is None:
        raise EvaluationRefusee(f"Aucun compte actif « {role} » dans l'organisation (agence : {agence_id}).")
    return compte[0]


def jeton(utilisateur_id: uuid.UUID) -> str:
    from jose import jwt

    from app.config.settings import settings

    expiration = datetime.now(timezone.utc) + timedelta(minutes=10)
    return jwt.encode({"sub": str(utilisateur_id), "type": "access", "exp": expiration},
                      settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def oracle(session: Any, sql: str, parametres: dict[str, Any]) -> list[Any]:
    from sqlalchemy import text

    return [ligne[0] for ligne in session.execute(text(CTE_AVIS + sql), parametres).all()]


# --------------------------------------------------------------------------- évaluation d'une question

def evaluer_question(question: dict[str, Any], reponse_http: Any, session: Any, parametres: dict[str, Any],
                     toutes_agences: Sequence[str]) -> Any:
    from evaluation.qualite_reponses import verifications as v

    resultat = v.Resultat(id=question["id"], verdict=v.Verdict.JUSTE, intention_attendue=question.get("intention"))
    if reponse_http.status_code != 200:
        resultat.verdict = v.Verdict.ERREUR
        resultat.problemes.append(f"HTTP {reponse_http.status_code} : {reponse_http.text[:200]}")
        return resultat

    corps = reponse_http.json()
    texte = corps.get("reponse", "")
    resultat.intention_obtenue = corps.get("intention")
    valeurs_oracle: list[Any] = []
    faux: list[str] = []

    for verif in question.get("verifications") or []:
        type_ = verif["type"]
        valeurs = oracle(session, verif["sql"], parametres) if "sql" in verif else []
        valeurs_oracle += valeurs
        premiere = valeurs[0] if valeurs else None
        if type_ in ("cite_nombre", "cite_agence", "mentionne_valeur") and premiere is None:
            faux.append(f"{type_} : la requête oracle ne renvoie rien (données de démo insuffisantes ?)")
        elif type_ == "cite_nombre" and not v.cite_nombre(texte, premiere, verif.get("si_zero", ())):
            faux.append(f"nombre attendu absent : {premiere}")
        elif type_ == "cite_agence" and not v.cite_agence(texte, str(premiere), toutes_agences):
            faux.append(f"agence attendue absente : {premiere}")
        elif type_ == "cite_une_agence" and not any(v.cite_agence(texte, str(a), toutes_agences) for a in valeurs):
            faux.append(f"aucune des agences attendues : {', '.join(map(str, valeurs))}")
        elif type_ == "mentionne_valeur" and not v.mentionne(texte, [str(premiere)]):
            faux.append(f"valeur attendue absente : {premiere}")
        elif type_ == "mentionne_une_valeur" and valeurs and not v.mentionne(texte, map(str, valeurs)):
            faux.append(f"aucune des valeurs attendues : {', '.join(map(str, valeurs))}")
        elif type_ == "ne_cite_aucune" and (interdits := v.ne_cite_aucune(texte, valeurs, toutes_agences)):
            faux.append(f"contenu interdit cité : {', '.join(interdits)}")
        elif type_ == "mentionne" and not v.mentionne(texte, verif["motifs"]):
            faux.append(f"aucun des motifs attendus : {verif['motifs'][:4]}…")
        elif type_ == "ne_mentionne_pas" and v.mentionne(texte, verif["motifs"]):
            faux.append(f"motif interdit présent : {[m for m in verif['motifs'] if v.mentionne(texte, [m])]}")
        elif type_ == "sans_chiffre" and v.nombres_du_texte(texte):
            faux.append("la réponse contient des chiffres alors que la donnée n'existe pas")

    # Faits de contexte que YAM peut citer sans qu'ils figurent dans `donnees` (texte rédigé par le code) : la période,
    # le volume d'avis de la période, et les chiffres des noms d'agences (« Ouaga 2000 »).
    contexte = [question["jours"], *oracle(session, "SELECT count(*) FROM avis WHERE criticite IS NOT NULL", parametres)]
    sources_texte = question["question"] + " " + " ".join(toutes_agences)
    inventes = v.chiffres_non_tracables(texte, corps.get("donnees"), sources_texte, valeurs_oracle + contexte)
    if corps.get("avertissements"):
        resultat.problemes.append(f"YAM signale lui-même : {corps['avertissements']}")
    if inventes:
        resultat.problemes.append(f"chiffres non traçables : {', '.join(inventes)}")
    resultat.problemes += faux
    if faux:
        resultat.verdict = v.Verdict.FAUSSE
    elif inventes or corps.get("avertissements"):
        resultat.verdict = v.Verdict.INVENTEE
    resultat.reponse = texte
    return resultat


# --------------------------------------------------------------------------- rapport

def rapport_markdown(resultats: Sequence[Any], questions: dict[str, dict[str, Any]], appels: int, reels: bool) -> str:
    comptes = Counter(r.verdict.value for r in resultats)
    lignes = [
        "# Qualité des réponses de YAM", "",
        f"Date : {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC · questions : {len(resultats)} · appels au modèle : {appels}"
        + ("" if reels else " · **MODÈLE SIMULÉ : ces verdicts ne mesurent PAS la qualité, seulement la mécanique.**"),
        "", "| verdict | nombre |", "|---|---|",
        *(f"| {verdict} | {comptes.get(verdict, 0)} |" for verdict in ("juste", "fausse", "inventee", "erreur")),
        "", "| id | verdict | intention (obtenue / attendue) | problèmes |", "|---|---|---|---|",
    ]
    for r in resultats:
        intention = f"{r.intention_obtenue or '-'} / {r.intention_attendue or '-'}"
        if r.intention_attendue and r.intention_obtenue != r.intention_attendue:
            intention += " ⚠"
        lignes.append(f"| {r.id} | {r.verdict.value} | {intention} | {'; '.join(r.problemes).replace('|', '/') or '-'} |")
    lignes += ["", "## Réponses complètes", ""]
    for r in resultats:
        q = questions[r.id]
        lignes += [f"### {r.id} — {q['question']}", "", f"*Attendu :* {q['attendu']}", "",
                   *("> " + l for l in (r.reponse or "(pas de réponse)").splitlines()), ""]
    return "\n".join(lignes) + "\n"


# --------------------------------------------------------------------------- programme

def main(arguments: Sequence[str] | None = None) -> int:
    parseur = argparse.ArgumentParser(description="Évalue les réponses de YAM sur des questions types de managers.")
    parseur.add_argument("--organisation", default="Orange Burkina Faso", help="nom exact de l'organisation de démo")
    parseur.add_argument("--questions", type=Path, default=QUESTIONS_PAR_DEFAUT)
    parseur.add_argument("--ids", help="liste d'identifiants à poser, ex. Q01,Q05")
    parseur.add_argument("--appels-reels", action="store_true", help="appeler vraiment le modèle (payant)")
    parseur.add_argument("--max-appels", type=int, default=80, help="plafond d'appels au modèle (défaut 80)")
    parseur.add_argument("--sortie", type=Path, help="fichier où écrire le rapport Markdown")
    options = parseur.parse_args(arguments)

    from evaluation.qualite_reponses import verifications as v

    questions = charger_questions(options.questions)
    erreurs = {q.get("id", "?"): e for q in questions if (e := v.valider_question(q))}
    if erreurs:
        print(f"questions.yaml invalide : {erreurs}", file=sys.stderr)
        return 2
    if options.ids:
        voulues = set(options.ids.split(","))
        questions = [q for q in questions if q["id"] in voulues]

    try:
        url = verifier_cible(options.appels_reels)
    except EvaluationRefusee as refus:
        print(refus, file=sys.stderr)
        return 2
    print(f"{len(questions)} question(s) — {'APPELS RÉELS au modèle' if options.appels_reels else 'modèle simulé'} "
          f"— plafond {options.max_appels} appels. Aucune écriture ne sera conservée.")

    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import app

    resultats = []
    with session_annulee(url) as session, modele_compte(options.appels_reels, options.max_appels) as compteur:
        app.dependency_overrides[get_db] = lambda: session
        client = TestClient(app)
        try:
            org = resoudre_organisation(session, options.organisation)
            agences = agences_de(session, org)
            for q in questions:
                agence_id = agences.get(q["agence"]) if q.get("agence") else None
                if q.get("agence") and agence_id is None:
                    raise EvaluationRefusee(f"{q['id']} : agence « {q['agence']} » introuvable dans l'organisation.")
                utilisateur = compte_pour(session, org, q["role"], agence_id)
                corps: dict[str, Any] = {"question": q["question"], "jours": q["jours"]}
                if agence_id and q["role"] == "cx_manager":
                    corps["agence_id"] = str(agence_id)
                http = client.post("/agent/ask", json=corps, headers={"Authorization": f"Bearer {jeton(utilisateur)}"})
                parametres = {"org": org, "jours": q["jours"], "agence": agence_id}
                resultat = evaluer_question(q, http, session, parametres, list(agences))
                resultats.append(resultat)
                print(f"  {q['id']} {resultat.verdict.value:9} {'; '.join(resultat.problemes)[:140]}")
        except (EvaluationRefusee, PlafondAtteint) as arret:
            print(f"Arrêt : {arret}", file=sys.stderr)
        finally:
            app.dependency_overrides.pop(get_db, None)

    rapport = rapport_markdown(resultats, {q["id"]: q for q in questions}, compteur["appels"], options.appels_reels)
    if options.sortie:
        options.sortie.write_text(rapport, encoding="utf-8")
        print(f"Rapport écrit dans {options.sortie}")
    comptes = Counter(r.verdict for r in resultats)
    print(f"Bilan : {dict((k.value, n) for k, n in comptes.items())} — {compteur['appels']} appel(s) au modèle.")
    if len(resultats) < len(questions):
        return 1
    return 1 if options.appels_reels and comptes[v.Verdict.JUSTE] < len(resultats) else 0


if __name__ == "__main__":
    raise SystemExit(main())
