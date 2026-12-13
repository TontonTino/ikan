"""
Données de démonstration du MODE ÉQUIPE — Orange Burkina Faso.

Crée, pour l'organisation de démonstration, les unités d'écoute (siège, boutiques, service client, technique), six mois de réponses
au baromètre, la boîte à idées, le plan d'action et les retours aux employés. Toutes les données sont FICTIVES.

Les réponses sont écrites comme le ferait le formulaire employé : semaine seulement, texte libre masqué (noms, numéros) avant
l'enregistrement, aucun identifiant.

Option --avec-avis-clients : ajoute des avis clients fictifs, répartis sur les mêmes six mois, dans les agences rattachées aux
unités de boutiques, pour que le croisement employés × clients ait une courbe complète. Ces avis portent une clé d'idempotence
« demo-equipe-… » : le script les retrouve et les remplace à chaque exécution, sans toucher aux autres avis.

Usage (base de DÉVELOPPEMENT ou de DÉMONSTRATION uniquement, jamais la production) :
    cd apps/api
    python scripts/seed_equipe_demo.py                       # mode Équipe seul
    python scripts/seed_equipe_demo.py --avec-avis-clients   # + avis clients fictifs pour le croisement
"""
import argparse
import io
import os
import random
import sys
import uuid
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from statistics import mean

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

from app.core.config import settings  # noqa: E402
from app.core.garde_production import refuser_si_production  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
import app.models  # noqa: E402,F401
from app.models.agence import Agence  # noqa: E402
from app.models.analyse_ia import AnalyseIA  # noqa: E402
from app.models.enums import CriticiteType, SentimentType  # noqa: E402
from app.models.equipe import EquipeAction, EquipeIdee, EquipeReponse, EquipeRetour, EquipeUnite  # noqa: E402
from app.models.feedback import Feedback  # noqa: E402
from app.models.organisation import Organisation  # noqa: E402
from app.models.qr_code import QRCode  # noqa: E402
from app.services.equipe_anonymat import masquer_texte, semaine_de, theme_du_texte  # noqa: E402

ORGANISATION_NOM = "Orange Burkina Faso"
PREFIXE_AVIS = "demo-equipe-"
rnd = random.Random(2026)

# (nom, groupe, métier, effectif, série de moral sur 6 mois, satisfaction client sur 6 mois ou None, agences rattachées)
UNITES = [
    ("Direction commerciale et marketing", "Siège", "siege", 38, [3.8, 3.8, 3.7, 3.8, 3.7, 3.7], None, []),
    ("Direction technique et réseau", "Siège", "siege", 52, [3.5, 3.5, 3.4, 3.5, 3.4, 3.4], None, []),
    ("Finance et achats", "Siège", "siege", 24, [3.9, 3.9, 4.0, 3.9, 4.0, 4.0], None, []),
    ("RH et juridique", "Siège", "siege", 16, [4.0, 4.1, 4.0, 4.1, 4.1, 4.2], None, []),
    ("Systèmes d'information et digital", "Siège", "siege", 30, [3.6, 3.7, 3.7, 3.6, 3.7, 3.8], None, []),
    ("Boutiques Ouaga Centre", "Boutiques", "premiere_ligne", 28, [3.9, 3.9, 3.8, 3.9, 3.9, 3.9],
     [4.2, 4.2, 4.1, 4.2, 4.2, 4.3], ["Agence Orange Siège (Koulouba)", "Agence Orange Tanghin"]),
    ("Boutiques Ouaga Sud", "Boutiques", "premiere_ligne", 22, [3.9, 3.8, 3.8, 3.8, 3.4, 3.1],
     [4.1, 4.1, 4.0, 4.1, 4.0, 4.0], ["Agence Premium Centre Commercial Ouaga 2000", "Agence Premium Super U Zad"]),
    ("Boutiques Ouaga Ouest et Est", "Boutiques", "premiere_ligne", 18, [3.6, 3.7, 3.7, 3.8, 3.8, 3.9],
     [3.7, 3.8, 3.8, 3.9, 4.0, 4.0], ["Agence Orange Pissy", "Agence Orange Saaba"]),
    ("Boutiques Bobo-Dioulasso", "Boutiques", "premiere_ligne", 24, [3.2, 3.1, 3.1, 3.0, 3.0, 2.9],
     [3.5, 3.4, 3.3, 3.2, 3.1, 3.0], ["Agence Orange Bobo-Dioulasso"]),
    ("Boutiques Est et Centre-Est", "Boutiques", "premiere_ligne", 14, [3.8, 3.8, 3.9, 3.8, 3.9, 3.9],
     [3.3, 3.3, 3.2, 3.2, 3.1, 3.1], ["Agence Orange Koupéla"]),
    ("Boutiques Nord et Sahel", "Boutiques", "premiere_ligne", 12, [3.7, 3.6, 3.6, 3.7, 3.6, 3.6],
     [3.6, 3.6, 3.5, 3.6, 3.6, 3.5], ["Agence Ouahigouya"]),
    ("Service client, plateau A", "Service client", "premiere_ligne", 40, [3.4, 3.4, 3.3, 3.3, 3.2, 3.3], None, []),
    ("Service client, plateau B", "Service client", "premiere_ligne", 36, [3.6, 3.6, 3.7, 3.6, 3.7, 3.7], None, []),
    ("Technique, région Centre", "Technique", "technique", 30, [3.5, 3.5, 3.5, 3.4, 3.5, 3.5], None, []),
    ("Technique, région Ouest", "Technique", "technique", 24, [3.3, 3.3, 3.2, 3.2, 3.1, 3.2], None, []),
    ("Technique, régions Nord et Est", "Technique", "technique", 17, [3.0, 3.1, 3.0, 2.9, 3.0, 3.0], None, []),
]
# Sous-unité : la boutique de Ouaga 2000, dans la zone Ouaga Sud. Trop peu de réponses pour s'afficher seule : elle compte dans sa zone.
SOUS_UNITE = ("Boutique de Ouaga 2000", "Boutiques Ouaga Sud", 6, ["Agence Orange Ouaga 2000"])

COMMENTAIRES = {
    "Boutiques Bobo-Dioulasso": ["La plateforme Orange Money est lente ou en panne, les clients s'énervent contre nous.",
                                 "Transactions Orange Money bloquées plusieurs fois par semaine.",
                                 "Quand le système plante, on n'a personne à appeler."],
    "Boutiques Ouaga Sud": ["Depuis le départ d'un collègue non remplacé, on est seuls avec une longue file.",
                            "Trop de monde l'après-midi, l'effectif ne suit pas.",
                            "Les objectifs de décembre sont trop élevés pour l'effectif actuel."],
    "Boutiques Est et Centre-Est": ["Le réseau coupe pendant les ventes, on perd les clients.",
                                    "Coupures de connexion presque tous les jours."],
    "Service client, plateau A": ["Les pauses sont trop courtes avec le rythme des appels.", "Rythme des appels intenable en fin de mois."],
    "Technique, régions Nord et Est": ["Pas de véhicule disponible pour les interventions éloignées.", "On attend les pièces trop longtemps.",
                                       "Les déplacements sur certains sites posent un problème de sécurité."],
}
COMMENTAIRES_GENERAUX = ["Les nouvelles offres arrivent avant la formation.", "Un merci de temps en temps ferait du bien.",
                         "Il fait très chaud dans l'arrière-boutique, pas de ventilateur.", "L'application de vente est lente le matin.",
                         "RAS, l'équipe est soudée.", "Merci à M. Ouédraogo pour son soutien pendant la panne."]

IDEES = [
    ("Outils", "Un numéro interne direct pour signaler une panne Orange Money à la supervision, au lieu de passer par le 121."),
    ("Outils", "Que l'historique des transactions s'affiche plus vite sur la tablette de vente."),
    ("Formation", "Être formés aux nouvelles offres avant leur lancement, pas le lendemain."),
    ("Formation", "Une courte vidéo sur WhatsApp pour chaque nouvelle offre."),
    ("Conditions de travail", "Un ventilateur et un point d'eau dans l'arrière-boutique."),
    ("Conditions de travail", "Une salle de pause au plateau B, même petite."),
    ("Reconnaissance", "Merci à Issouf qui a tenu la boutique seul pendant la panne."),
    ("Reconnaissance", "Afficher chaque mois les équipes les mieux notées par les clients."),
    ("Clients", "Afficher en boutique le temps d'attente estimé pour calmer les clients."),
    ("Clients", "Un guichet rapide pour les retraits Orange Money aux heures de pointe."),
    ("Organisation", "Revoir le planning pour avoir deux personnes en caisse entre 12 h et 14 h."),
    ("Organisation", "Un point d'équipe de 10 minutes le lundi matin."),
]

ACTIONS = [
    ("Revoir les objectifs de décembre de la zone Ouaga Sud", "Boutiques Ouaga Sud : moral 3,1, objectifs jugés irréalisables",
     "Direction commerciale", 7, "en_cours"),
    ("Ligne directe boutiques vers la supervision Orange Money", "Outils : score le plus bas en première ligne ; Bobo-Dioulasso",
     "Direction technique", 33, "en_cours"),
    ("Remplacer le poste vacant de la zone Ouaga Sud", "Boutiques Ouaga Sud : départ non remplacé", "RH", 28, "a_faire"),
    ("Véhicule partagé pour les interventions éloignées", "Technique, régions Nord et Est : matériel et déplacements",
     "Direction technique", 45, "a_faire"),
    ("Former aux nouvelles offres 48 h avant chaque lancement", "Formation aux offres", "RH et Direction marketing", None, "fait"),
]

RETOURS = [
    ("Les objectifs de décembre sont trop élevés.", "La Direction commerciale les revoit avant le 20 décembre.", "En cours"),
    ("Les pannes Orange Money nous mettent face à des clients en colère.", "Une ligne directe vers la supervision est en préparation.",
     "En cours"),
    ("On découvre les offres en même temps que les clients.", "Formation 48 h avant chaque lancement.", "Fait depuis novembre"),
]

AVIS_CLIENTS = {
    "Boutiques Bobo-Dioulasso": ("application_mobile", "Transaction Orange Money échouée, j'ai dû revenir."),
    "Boutiques Ouaga Sud": ("attente", "Longue attente en boutique aujourd'hui."),
    "Boutiques Est et Centre-Est": ("reseau", "Le réseau coupe souvent dans le quartier."),
}


def mois_glissants(aujourd_hui: date, nombre: int = 6) -> list[tuple[int, int]]:
    annee, mois, res = aujourd_hui.year, aujourd_hui.month, []
    for _ in range(nombre):
        res.append((annee, mois))
        mois -= 1
        if mois == 0:
            annee, mois = annee - 1, 12
    return list(reversed(res))


def lundis(annee: int, mois: int, aujourd_hui: date) -> list[date]:
    premier, dernier = date(annee, mois, 1), date(annee, mois, monthrange(annee, mois)[1])
    jour = premier + timedelta(days=(7 - premier.weekday()) % 7)
    res = []
    while jour <= min(dernier, aujourd_hui):
        res.append(jour)
        jour += timedelta(days=7)
    return res or [semaine_de(min(dernier, aujourd_hui))]


def borne(v):
    return max(1, min(5, v))


def generer_mois(cible: float, n: int, metier: str) -> list[dict]:
    """n réponses dont l'indice de moral (moyenne de q1, q2, q3) vaut `cible` à 0,03 près."""
    decalage_outils = -0.4 if metier == "premiere_ligne" else 0.0
    reps = []
    for _ in range(n):
        q = {"q1": borne(round(rnd.gauss(cible + 0.2, 0.7))), "q2": borne(round(rnd.gauss(cible + decalage_outils, 0.7))),
             "q3": borne(round(rnd.gauss(cible + 0.2, 0.7)))}
        q.update({"q4": borne(round(rnd.gauss(cible - 0.3, 0.7))), "q5": borne(round(rnd.gauss(cible - 0.1, 0.7))),
                  "q6": borne(round(rnd.gauss(cible + 0.1, 0.7)))})
        reps.append(q)
    for _ in range(2000):
        m = mean((r["q1"] + r["q2"] + r["q3"]) / 3 for r in reps)
        if abs(m - cible) < 0.03:
            break
        r = rnd.choice(reps)
        cle = rnd.choice(["q1", "q2", "q3"])
        r[cle] = borne(r[cle] + (1 if m < cible else -1))
    return reps


def enps_tire() -> int:
    x = rnd.random()
    return rnd.choice([9, 10]) if x < 0.40 else rnd.choice([7, 8]) if x < 0.78 else rnd.choice([3, 4, 5, 6])


def main(argv=None) -> int:
    # La garde passe AVANT tout le reste : aucune option ne doit pouvoir la contourner.
    refuser_si_production(settings.DATABASE_URL, "seed des données de démonstration du mode Équipe")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--avec-avis-clients", action="store_true", help="ajoute des avis clients fictifs pour le croisement")
    args = parser.parse_args(argv)

    db = SessionLocal()
    try:
        org = db.query(Organisation).filter(Organisation.nom == ORGANISATION_NOM).first()
        if org is None:
            print(f"Organisation « {ORGANISATION_NOM} » introuvable : lancez d'abord scripts/seed_feedbacks_demo.py.")
            return 1
        agences = {a.nom: a for a in db.query(Agence).filter(Agence.organisation_id == org.id).all()}

        # Remise à zéro du mode Équipe de cette organisation (les cascades suppriment réponses et idées).
        db.query(EquipeUnite).filter(EquipeUnite.organisation_id == org.id, EquipeUnite.parent_id.isnot(None)).delete()
        db.query(EquipeUnite).filter(EquipeUnite.organisation_id == org.id).delete()
        db.query(EquipeAction).filter(EquipeAction.organisation_id == org.id).delete()
        db.query(EquipeRetour).filter(EquipeRetour.organisation_id == org.id).delete()
        db.flush()

        aujourd_hui = date.today()
        mois = mois_glissants(aujourd_hui)
        unites, cibles = {}, {}
        for ordre, (nom, groupe, metier, effectif, serie, satisfaction, noms_agences) in enumerate(UNITES):
            u = EquipeUnite(organisation_id=org.id, nom=nom, groupe=groupe, metier=metier, effectif=effectif, ordre=ordre,
                            code=f"EQ-{uuid.uuid4().hex[:10].upper()}")
            u.agences = [agences[n] for n in noms_agences if n in agences]
            db.add(u)
            unites[nom] = u
            cibles[nom] = (serie, satisfaction, metier)
        nom_sous, nom_parent, effectif_sous, agences_sous = SOUS_UNITE
        sous = EquipeUnite(organisation_id=org.id, nom=nom_sous, groupe="Boutiques", metier="premiere_ligne", effectif=effectif_sous,
                           ordre=len(UNITES), code=f"EQ-{uuid.uuid4().hex[:10].upper()}")
        db.add(sous)
        db.flush()
        sous.parent_id = unites[nom_parent].id
        unites[nom_parent].agences = unites[nom_parent].agences + [agences[n] for n in agences_sous if n in agences]
        db.flush()

        total = 0
        for nom, u in unites.items():
            serie, _, metier = cibles[nom]
            for i, (annee, m) in enumerate(mois):
                n = max(5, round(u.effectif * rnd.uniform(0.66, 0.8)))
                if nom == nom_parent:
                    n_sous = 4
                    n -= n_sous
                reps = generer_mois(serie[i], n + (4 if nom == nom_parent else 0), metier)
                semaines = lundis(annee, m, aujourd_hui)
                for k, r in enumerate(reps):
                    texte = None
                    if rnd.random() < 0.35:
                        texte = rnd.choice(COMMENTAIRES.get(nom, COMMENTAIRES_GENERAUX) if rnd.random() < 0.75 else COMMENTAIRES_GENERAUX)
                    texte = masquer_texte(texte)
                    cible_unite = sous if (nom == nom_parent and k < 4) else u
                    db.add(EquipeReponse(unite_id=cible_unite.id, semaine=rnd.choice(semaines), metier=metier, **r,
                                         enps=enps_tire() if i >= 3 else None, commentaire=texte,
                                         theme_commentaire=theme_du_texte(texte)))
                    total += 1

        recents = [lundis(a, m, aujourd_hui) for a, m in mois[-2:]]
        semaines_recentes = [s for liste in recents for s in liste]
        boutiques = [u for u in unites.values() if u.groupe in ("Boutiques", "Service client")]
        for theme, texte in IDEES:
            db.add(EquipeIdee(unite_id=rnd.choice(boutiques).id, semaine=rnd.choice(semaines_recentes), theme=theme,
                              texte=masquer_texte(texte)))
        for titre, origine, responsable, jours, statut in ACTIONS:
            db.add(EquipeAction(organisation_id=org.id, titre=titre, origine=origine, responsable=responsable, statut=statut,
                                echeance=aujourd_hui + timedelta(days=jours) if jours is not None else None))
        for ordre, (dit, faisons, etat) in enumerate(RETOURS):
            db.add(EquipeRetour(organisation_id=org.id, vous_avez_dit=dit, nous_faisons=faisons, etat=etat, ordre=ordre))

        avis = 0
        if args.avec_avis_clients:
            qr_ids = [q.id for q in db.query(QRCode).join(Agence).filter(Agence.organisation_id == org.id).all()]
            anciens = db.query(Feedback).filter(Feedback.qr_code_id.in_(qr_ids), Feedback.cle_idempotence.like(f"{PREFIXE_AVIS}%")).all()
            for f in anciens:
                db.delete(f)
            db.flush()
            maintenant = datetime.now(timezone.utc)
            for nom, u in unites.items():
                serie_sat = cibles[nom][1]
                if not serie_sat:
                    continue
                theme_dominant = AVIS_CLIENTS.get(nom)
                for agence in u.agences:
                    qr = db.query(QRCode).filter(QRCode.agence_id == agence.id).first()
                    if qr is None:
                        continue
                    for i, (annee, m) in enumerate(mois):
                        dernier = min(date(annee, m, monthrange(annee, m)[1]), aujourd_hui)
                        notes = [max(1, min(5, round(rnd.gauss(serie_sat[i], 0.9)))) for _ in range(rnd.randint(8, 12))]
                        for _ in range(500):
                            moy = mean(notes)
                            if abs(moy - serie_sat[i]) < 0.05:
                                break
                            j = rnd.randrange(len(notes))
                            notes[j] = max(1, min(5, notes[j] + (1 if moy < serie_sat[i] else -1)))
                        for note in notes:
                            jour = date(annee, m, rnd.randint(1, dernier.day))
                            quand = datetime(jour.year, jour.month, jour.day, rnd.randint(8, 18), rnd.randint(0, 59), tzinfo=timezone.utc)
                            quand = min(quand, maintenant - timedelta(minutes=5))
                            theme, texte = (theme_dominant if theme_dominant and rnd.random() < (0.7 if note <= 3 else 0.35)
                                            else (rnd.choice(["accueil", "attente", "tarifs"]), "Avis de démonstration."))
                            fid = uuid.uuid4()
                            db.add(Feedback(id=fid, qr_code_id=qr.id, note=note, commentaire=texte, statut_traitement="traite",
                                            date_soumission=quand, cle_idempotence=f"{PREFIXE_AVIS}{fid.hex[:40]}"))
                            db.flush()
                            sentiment = SentimentType.NEGATIF if note <= 2 else SentimentType.NEUTRE if note == 3 else SentimentType.POSITIF
                            db.add(AnalyseIA(feedback_id=fid, sentiment=sentiment, theme_principal=theme,
                                             criticite=CriticiteType.ELEVEE if note == 1 else CriticiteType.FAIBLE))
                            avis += 1
        db.commit()
        print(f"Mode Équipe : {len(unites) + 1} unités, {total} réponses sur 6 mois, {len(IDEES)} idées, {len(ACTIONS)} actions, "
              f"{len(RETOURS)} retours." + (f" Avis clients fictifs : {avis}." if args.avec_avis_clients else ""))
        for u in list(unites.values()) + [sous]:
            print(f"  {u.nom:40s} lien du formulaire : /equipe/{u.code}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
