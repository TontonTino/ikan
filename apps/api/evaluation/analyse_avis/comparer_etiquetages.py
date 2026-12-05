"""
Compare les feuilles de deux annotateurs (mêmes avis, étiquetés sans se concerter) et prépare le jeu de référence.

  python -m evaluation.analyse_avis.comparer_etiquetages etiquetage-lionel.csv etiquetage-rasmata.csv
  python -m evaluation.analyse_avis.comparer_etiquetages L.csv R.csv --arbitrages a-trancher.csv   # après discussion

Produit, dans le dossier des feuilles :
  - a-trancher.csv : avis où les deux annotateurs divergent, à décider ENSEMBLE (colonnes « final_… » à remplir) ;
  - consensus.csv  : avis tranchés, au format de evaluation/analyse_avis/evaluer.py (--jeu consensus.csv).

Accord mesuré par le kappa de Cohen : 1 = accord parfait, 0 = pas mieux que le hasard. Repère usuel : au-dessus de 0,6
l'étiquetage est fiable ; en dessous, c'est le GUIDE d'annotation qu'il faut préciser avant de mesurer quoi que ce soit.
"""
from __future__ import annotations

import argparse
import csv
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from evaluation.analyse_avis.evaluer import CRITICITES, SENTIMENTS

SEPARATEUR = ";"  # celui qu'Excel et LibreOffice en français ouvrent directement en colonnes
COLONNES_FEUILLE = ["id", "note", "texte", "sentiment", "criticite", "remarque"]
_ALIAS = {
    "pos": "positif", "positive": "positif", "neg": "negatif", "negative": "negatif", "neu": "neutre", "neutral": "neutre",
    "moy": "moyenne", "elev": "elevee", "eleve": "elevee", "crit": "critique",
}


def normaliser_etiquette(saisie: str | None) -> str | None:
    """« Élevée », « CRITIQUE », « neg »… → valeur canonique ; None si la saisie n'est pas reconnue."""
    if not saisie:
        return None
    brut = unicodedata.normalize("NFD", saisie.strip().lower())
    brut = "".join(c for c in brut if unicodedata.category(c) != "Mn")
    brut = _ALIAS.get(brut, brut)
    return brut if brut in (*SENTIMENTS, *CRITICITES) else None


def kappa_cohen(a: Sequence[str], b: Sequence[str]) -> float:
    """Accord entre deux annotateurs, corrigé de l'accord attendu par hasard (1 si accord parfait et une seule classe)."""
    n = len(a)
    if n == 0:
        return 0.0
    observe = sum(x == y for x, y in zip(a, b)) / n
    marges_a, marges_b = Counter(a), Counter(b)
    hasard = sum(marges_a[c] * marges_b[c] for c in set(a) | set(b)) / (n * n)
    return 1.0 if hasard == 1 else (observe - hasard) / (1 - hasard)


@dataclass(frozen=True)
class Ligne:
    id: str
    note: int
    texte: str
    sentiment: str | None
    criticite: str | None
    remarque: str


@dataclass(frozen=True)
class Desaccord:
    id: str
    note: int
    texte: str
    sentiment: tuple[str | None, str | None]
    criticite: tuple[str | None, str | None]
    remarques: str


@dataclass
class Resultat:
    nb: int
    kappa_sentiment: float
    kappa_criticite: float
    accord_sentiment: float
    accord_criticite: float
    consensus: list[Ligne]
    desaccords: list[Desaccord]
    invalides: list[str]


def lire_feuille(chemin: Path) -> dict[str, Ligne]:
    with chemin.open(encoding="utf-8-sig", newline="") as f:
        lecteur = csv.DictReader(f, delimiter=SEPARATEUR)
        return {
            ligne["id"].strip(): Ligne(
                id=ligne["id"].strip(), note=int(ligne["note"]), texte=ligne["texte"],
                sentiment=normaliser_etiquette(ligne.get("sentiment")),
                criticite=normaliser_etiquette(ligne.get("criticite")), remarque=(ligne.get("remarque") or "").strip(),
            )
            for ligne in lecteur if (ligne.get("id") or "").strip()
        }


def comparer(chemin_a: Path, chemin_b: Path, nom_a: str, nom_b: str) -> Resultat:
    a, b = lire_feuille(chemin_a), lire_feuille(chemin_b)
    if set(a) != set(b):
        raise ValueError("Les deux feuilles ne portent pas sur les mêmes avis : comparez des feuilles issues de la même extraction.")
    invalides = [
        f"{qui} — {ligne.id} : {champ} manquant ou non reconnu"
        for qui, feuille in ((nom_a, a), (nom_b, b)) for ligne in feuille.values()
        for champ, valeur, permis in (("sentiment", ligne.sentiment, SENTIMENTS), ("criticité", ligne.criticite, CRITICITES))
        if valeur not in permis
    ]
    ids = sorted(a)
    valides = [i for i in ids if a[i].sentiment in SENTIMENTS and b[i].sentiment in SENTIMENTS
               and a[i].criticite in CRITICITES and b[i].criticite in CRITICITES]
    sa, sb = [a[i].sentiment or "" for i in valides], [b[i].sentiment or "" for i in valides]
    ca, cb = [a[i].criticite or "" for i in valides], [b[i].criticite or "" for i in valides]
    consensus = [a[i] for i in valides if a[i].sentiment == b[i].sentiment and a[i].criticite == b[i].criticite]
    desaccords = [
        Desaccord(i, a[i].note, a[i].texte, (a[i].sentiment, b[i].sentiment), (a[i].criticite, b[i].criticite),
                  " / ".join(r for r in (a[i].remarque, b[i].remarque) if r))
        for i in valides if not (a[i].sentiment == b[i].sentiment and a[i].criticite == b[i].criticite)
    ]
    n = len(valides)
    return Resultat(
        nb=n, kappa_sentiment=kappa_cohen(sa, sb), kappa_criticite=kappa_cohen(ca, cb),
        accord_sentiment=sum(x == y for x, y in zip(sa, sb)) / n if n else 0.0,
        accord_criticite=sum(x == y for x, y in zip(ca, cb)) / n if n else 0.0,
        consensus=consensus, desaccords=desaccords, invalides=invalides,
    )


def ecrire_a_trancher(desaccords: Sequence[Desaccord], chemin: Path, nom_a: str, nom_b: str) -> None:
    with chemin.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=SEPARATEUR)
        w.writerow(["id", "note", "texte", f"sentiment_{nom_a}", f"sentiment_{nom_b}", f"criticite_{nom_a}",
                    f"criticite_{nom_b}", "remarques", "final_sentiment", "final_criticite"])
        for d in desaccords:
            w.writerow([d.id, d.note, d.texte, *d.sentiment, *d.criticite, d.remarques, "", ""])


def lire_arbitrages(chemin: Path) -> dict[str, tuple[str, str]]:
    """id → (sentiment, criticité) décidés ensemble ; les lignes incomplètes sont ignorées (et signalées par main)."""
    with chemin.open(encoding="utf-8-sig", newline="") as f:
        arbitrages = {}
        for ligne in csv.DictReader(f, delimiter=SEPARATEUR):
            s, c = normaliser_etiquette(ligne.get("final_sentiment")), normaliser_etiquette(ligne.get("final_criticite"))
            if s in SENTIMENTS and c in CRITICITES:
                arbitrages[ligne["id"].strip()] = (s, c)
        return arbitrages


def ecrire_consensus(lignes: Sequence[Ligne], chemin: Path, secteur: str) -> None:
    """Format de evaluer.charger_jeu (séparateur virgule), pour mesurer le moteur sur ces avis."""
    with chemin.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "note", "texte", "sentiment_attendu", "criticite_attendue", "difficultes", "secteur"])
        for ligne in lignes:
            w.writerow([ligne.id, ligne.note, ligne.texte, ligne.sentiment, ligne.criticite, "", secteur])


def main(arguments: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("feuille_a", type=Path)
    p.add_argument("feuille_b", type=Path)
    p.add_argument("--noms", default="lionel,rasmata", help="noms des deux annotateurs, dans l'ordre des feuilles")
    p.add_argument("--arbitrages", type=Path, help="a-trancher.csv rempli ensemble (colonnes final_…)")
    p.add_argument("--secteur", default="telecom")
    o = p.parse_args(arguments)
    nom_a, nom_b = o.noms.split(",")
    r = comparer(o.feuille_a, o.feuille_b, nom_a, nom_b)

    print(f"{r.nb} avis comparés.")
    if r.invalides:
        print(f"\n{len(r.invalides)} saisie(s) à corriger avant de conclure (ces avis sont écartés) :")
        for message in r.invalides:
            print(f"  - {message}")
    print(f"\nSentiment : accord {r.accord_sentiment:.0%}, kappa {r.kappa_sentiment:.2f}")
    print(f"Criticité : accord {r.accord_criticite:.0%}, kappa {r.kappa_criticite:.2f}")
    if min(r.kappa_sentiment, r.kappa_criticite) < 0.6:
        print("→ Kappa < 0,6 : l'étiquetage n'est pas encore fiable. Discutez les désaccords et précisez le GUIDE.")

    dossier = o.feuille_a.parent
    lignes = list(r.consensus)
    if o.arbitrages:
        arbitres = lire_arbitrages(o.arbitrages)
        restants = [d.id for d in r.desaccords if d.id not in arbitres]
        lignes += [Ligne(d.id, d.note, d.texte, *arbitres[d.id], "") for d in r.desaccords if d.id in arbitres]
        if restants:
            print(f"\n{len(restants)} désaccord(s) encore sans décision : {', '.join(restants)}")
    else:
        ecrire_a_trancher(r.desaccords, dossier / "a-trancher.csv", nom_a, nom_b)
        print(f"\n{len(r.desaccords)} désaccord(s) écrits dans {dossier / 'a-trancher.csv'} : décidez-les ensemble, puis relancez "
              "avec --arbitrages.")
    ecrire_consensus(sorted(lignes, key=lambda l: l.id), dossier / "consensus.csv", o.secteur)
    print(f"{len(lignes)} avis dans {dossier / 'consensus.csv'} → "
          f"python -m evaluation.analyse_avis.evaluer --jeu {dossier / 'consensus.csv'}")
    return 1 if r.invalides else 0


if __name__ == "__main__":
    raise SystemExit(main())
