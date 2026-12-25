"""
Mesure de l'analyse automatique des avis (sentiment et criticité) sur un jeu d'évaluation étiqueté à la main.

Le script appelle EXACTEMENT les mêmes fonctions que le pipeline de production (analyse_service.analyser_feedback) :
`analyser_sentiment(texte, note)` puis `compute_criticite(note, sentiment, texte)`. Il ne modifie aucune règle et ne
touche à aucune base ; il ne fait que mesurer.

  cd apps/api
  python -m evaluation.analyse_avis.evaluer                 # rapport Markdown sur la sortie standard
  python -m evaluation.analyse_avis.evaluer --erreurs 0     # métriques seules
  python -m evaluation.analyse_avis.evaluer --jeu consensus.csv --source reels --consigner
                                                            # mesure officielle (IA-08), voir app/services/ai/fiabilite.py

Périmètre : avis AVEC commentaire. Sans texte, le pipeline déduit le sentiment de la seule note : il n'y a rien à
mesurer côté compréhension du texte.
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import date
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from app.models.enums import SentimentType
from app.services.ai.classification_service import compute_criticite
from app.services.ai.fiabilite import (
    AVIS_MINIMUM, CIBLE_SENTIMENT, FICHIER_MESURE, SOURCE_REELS, SOURCE_SYNTHETIQUE, evaluer_fiabilite,
)
from app.services.ai.sentiment import analyser_sentiment

JEU_PAR_DEFAUT = Path(__file__).with_name("jeu_evaluation.csv")
SENTIMENTS: tuple[str, ...] = ("positif", "neutre", "negatif")
CRITICITES: tuple[str, ...] = ("faible", "moyenne", "elevee", "critique")
DIFFICULTES: dict[str, str] = {
    "F": "fautes d'orthographe", "A": "abréviations SMS", "N": "négation", "I": "ironie",
    "L": "expression ou langue locale", "D": "discordance note/texte", "M": "avis mitigé",
    "P": "préjudice (argent, sécurité)", "U": "urgence", "C": "très court",
}
# Le pipeline manipule des libellés anglais pour le sentiment ; on les traduit une seule fois ici.
_LIBELLE_PIPELINE: dict[SentimentType, str] = {
    SentimentType.POSITIF: "positive", SentimentType.NEUTRE: "neutral", SentimentType.NEGATIF: "negative",
}


@dataclass(frozen=True)
class Avis:
    id: str
    note: int
    texte: str
    sentiment_attendu: str
    criticite_attendue: str
    difficultes: frozenset[str]
    secteur: str


@dataclass(frozen=True)
class Prediction:
    avis: Avis
    sentiment: str
    criticite: str

    @property
    def sentiment_juste(self) -> bool:
        return self.sentiment == self.avis.sentiment_attendu

    @property
    def criticite_juste(self) -> bool:
        return self.criticite == self.avis.criticite_attendue

    @property
    def ecart_criticite(self) -> int:
        """Écart en nombre de niveaux : >0 = surestimée, <0 = sous-estimée."""
        return CRITICITES.index(self.criticite) - CRITICITES.index(self.avis.criticite_attendue)


def charger_jeu(chemin: Path = JEU_PAR_DEFAUT) -> list[Avis]:
    with chemin.open(encoding="utf-8", newline="") as fichier:
        return [
            Avis(
                id=ligne["id"], note=int(ligne["note"]), texte=ligne["texte"],
                sentiment_attendu=ligne["sentiment_attendu"], criticite_attendue=ligne["criticite_attendue"],
                difficultes=frozenset(ligne["difficultes"].split()), secteur=ligne["secteur"],
            )
            for ligne in csv.DictReader(fichier)
        ]


def predire(avis: Avis) -> Prediction:
    sentiment, _score = analyser_sentiment(avis.texte, avis.note)
    criticite = compute_criticite(avis.note, _LIBELLE_PIPELINE[sentiment], avis.texte)
    return Prediction(avis=avis, sentiment=sentiment.value, criticite=criticite)


# --------------------------------------------------------------------------- métriques

def exactitude(predictions: Sequence[Prediction], champ: str) -> float:
    if not predictions:
        return 0.0
    return sum(getattr(p, f"{champ}_juste") for p in predictions) / len(predictions)


def matrice_confusion(predictions: Sequence[Prediction], champ: str) -> dict[tuple[str, str], int]:
    """Clé (attendu, prédit) → effectif."""
    return dict(Counter((getattr(p.avis, f"{champ}_attendu" if champ == "sentiment" else "criticite_attendue"),
                         getattr(p, champ)) for p in predictions))


def precision_rappel_f1(predictions: Sequence[Prediction], champ: str, classes: Sequence[str]) -> dict[str, tuple[float, float, float, int]]:
    """Par classe : (précision, rappel, F1, effectif attendu)."""
    matrice = matrice_confusion(predictions, champ)
    resultats: dict[str, tuple[float, float, float, int]] = {}
    for classe in classes:
        vrais_positifs = matrice.get((classe, classe), 0)
        predits = sum(n for (_, predit), n in matrice.items() if predit == classe)
        attendus = sum(n for (attendu, _), n in matrice.items() if attendu == classe)
        precision = vrais_positifs / predits if predits else 0.0
        rappel = vrais_positifs / attendus if attendus else 0.0
        f1 = 2 * precision * rappel / (precision + rappel) if precision + rappel else 0.0
        resultats[classe] = (precision, rappel, f1, attendus)
    return resultats


def f1_macro(predictions: Sequence[Prediction], champ: str, classes: Sequence[str]) -> float:
    scores = precision_rappel_f1(predictions, champ, classes)
    return sum(f1 for _, _, f1, _ in scores.values()) / len(classes)


# --------------------------------------------------------------------------- rapport

def _pct(valeur: float) -> str:
    return f"{valeur * 100:.1f} %"


def _tableau_confusion(predictions: Sequence[Prediction], champ: str, classes: Sequence[str]) -> list[str]:
    matrice = matrice_confusion(predictions, champ)
    lignes = ["| attendu ↓ / prédit → | " + " | ".join(classes) + " |", "|---|" + "---|" * len(classes)]
    for attendu in classes:
        lignes.append(f"| **{attendu}** | " + " | ".join(str(matrice.get((attendu, p), 0)) for p in classes) + " |")
    return lignes


def _tableau_par_classe(predictions: Sequence[Prediction], champ: str, classes: Sequence[str]) -> list[str]:
    lignes = ["| classe | précision | rappel | F1 | effectif |", "|---|---|---|---|---|"]
    for classe, (precision, rappel, f1, n) in precision_rappel_f1(predictions, champ, classes).items():
        lignes.append(f"| {classe} | {_pct(precision)} | {_pct(rappel)} | {_pct(f1)} | {n} |")
    return lignes


def rapport_markdown(predictions: Sequence[Prediction], nb_erreurs: int = 15) -> str:
    n = len(predictions)
    sous_estimees = [p for p in predictions if p.ecart_criticite < 0]
    sur_estimees = [p for p in predictions if p.ecart_criticite > 0]
    critiques_manquees = [p for p in predictions if p.avis.criticite_attendue == "critique" and p.criticite != "critique"]

    lignes = [
        f"# Mesure de l'analyse des avis — {n} avis", "",
        "## Synthèse", "",
        "| | exactitude | F1 macro |", "|---|---|---|",
        f"| Sentiment | {_pct(exactitude(predictions, 'sentiment'))} | {_pct(f1_macro(predictions, 'sentiment', SENTIMENTS))} |",
        f"| Criticité | {_pct(exactitude(predictions, 'criticite'))} | {_pct(f1_macro(predictions, 'criticite', CRITICITES))} |",
        "",
        f"Criticité sous-estimée : **{len(sous_estimees)}** avis ; surestimée : {len(sur_estimees)} ; "
        f"avis critiques non classés critiques : **{len(critiques_manquees)}** sur "
        f"{sum(p.avis.criticite_attendue == 'critique' for p in predictions)}.", "",
        "## Sentiment", "", *_tableau_par_classe(predictions, "sentiment", SENTIMENTS), "",
        *_tableau_confusion(predictions, "sentiment", SENTIMENTS), "",
        "## Criticité", "", *_tableau_par_classe(predictions, "criticite", CRITICITES), "",
        *_tableau_confusion(predictions, "criticite", CRITICITES), "",
        "## Exactitude par difficulté", "",
        "| difficulté | avis | sentiment | criticité |", "|---|---|---|---|",
    ]
    par_difficulte: dict[str, list[Prediction]] = defaultdict(list)
    for p in predictions:
        for d in p.avis.difficultes or {"-"}:
            par_difficulte[d].append(p)
    for code in [*DIFFICULTES, "-"]:
        groupe = par_difficulte.get(code, [])
        if groupe:
            libelle = DIFFICULTES.get(code, "aucune difficulté particulière")
            lignes.append(f"| {code} — {libelle} | {len(groupe)} | {_pct(exactitude(groupe, 'sentiment'))} | "
                          f"{_pct(exactitude(groupe, 'criticite'))} |")

    if nb_erreurs:
        erreurs = sorted((p for p in predictions if not (p.sentiment_juste and p.criticite_juste)),
                         key=lambda p: (p.ecart_criticite, p.avis.id))
        lignes += ["", f"## Erreurs (les {min(nb_erreurs, len(erreurs))} plus graves sur {len(erreurs)}, "
                       "criticité la plus sous-estimée d'abord)", "",
                   "| id | note | texte | sentiment att./prédit | criticité att./prédite | difficultés |",
                   "|---|---|---|---|---|---|"]
        for p in erreurs[:nb_erreurs]:
            texte = p.avis.texte.replace("|", "/")
            lignes.append(f"| {p.avis.id} | {p.avis.note} | {texte} | {p.avis.sentiment_attendu} / {p.sentiment} | "
                          f"{p.avis.criticite_attendue} / {p.criticite} | {' '.join(sorted(p.avis.difficultes))} |")
    return "\n".join(lignes) + "\n"


def mesure(predictions: Sequence[Prediction], source: str, date_mesure: str) -> dict:
    """Nombres agrégés consignés (IA-08) : aucun texte d'avis, aucun identifiant."""
    return {
        "date": date_mesure, "source": source, "avis": len(predictions),
        "exactitude_sentiment": round(exactitude(predictions, "sentiment"), 4),
        "exactitude_criticite": round(exactitude(predictions, "criticite"), 4),
        "cible_sentiment": CIBLE_SENTIMENT,
    }


def verdict_markdown(m: dict) -> str:
    """Comparaison à la cible de la MOA, et ce qu'elle autorise à afficher dans IKAN AI."""
    f = evaluer_fiabilite(m)
    atteinte = "atteinte" if m["exactitude_sentiment"] >= CIBLE_SENTIMENT else "NON atteinte"
    return (f"\n## Cible de la MOA (IA-08)\n\nAu moins {round(CIBLE_SENTIMENT * 100)} % de sentiments corrects, sur au moins {AVIS_MINIMUM} "
            f"vrais avis annotés : **{atteinte}** sur ce jeu ({_pct(m['exactitude_sentiment'])}, {m['avis']} avis, source « {m['source']} »).\n"
            f"Affichage dans IKAN AI si cette mesure était consignée : **{f.statut}** — {f.raison}\n")


def main(arguments: Sequence[str] | None = None) -> None:
    parseur = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parseur.add_argument("--jeu", type=Path, default=JEU_PAR_DEFAUT, help="fichier CSV étiqueté")
    parseur.add_argument("--erreurs", type=int, default=15, help="nombre d'erreurs listées (0 pour aucune)")
    parseur.add_argument("--source", choices=(SOURCE_SYNTHETIQUE, SOURCE_REELS), default=None,
                         help="origine du jeu : « reels » pour de vrais avis annotés par deux personnes (par défaut : synthetique "
                              "pour le jeu fourni, sinon obligatoire avec --consigner)")
    parseur.add_argument("--consigner", action="store_true",
                         help=f"écrit la mesure officielle dans {FICHIER_MESURE.name} (nombres seulement), lue par l'API")
    options = parseur.parse_args(arguments)
    source = options.source or (SOURCE_SYNTHETIQUE if options.jeu == JEU_PAR_DEFAUT else None)
    if options.consigner and source is None:
        parseur.error("précisez --source reels (vrais avis annotés) ou --source synthetique")
    predictions = [predire(a) for a in charger_jeu(options.jeu)]
    m = mesure(predictions, source or "inconnue", date.today().isoformat())
    print(rapport_markdown(predictions, options.erreurs) + verdict_markdown(m))
    if options.consigner:
        FICHIER_MESURE.write_text(json.dumps(m, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
        print(f"Mesure consignée dans {FICHIER_MESURE} : versez ce fichier dans le dépôt pour que l'API l'affiche.")


if __name__ == "__main__":
    main()
