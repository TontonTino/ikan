"""
Mode Équipe — anonymat garanti par le serveur.

Vrai routeur, vrai JWT, SQLite en mémoire (ou PostgreSQL jetable si TEST_DATABASE_URL). Vérifie :
 - masquage des noms, numéros et e-mails AVANT l'enregistrement ; semaine seulement, jamais la date ni l'heure ;
 - schéma d'une réponse : aucune colonne d'IP, d'heure, d'identifiant d'appareil ou de lien vers une autre table que l'unité ;
 - seuil de 5 réponses, sous-unités comptées dans leur unité, et AUCUNE déduction par soustraction ;
 - isolation entre organisations, et rôles (seul le CX Manager lit les résultats).
"""
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.api.v1.endpoints import equipe
from app.core.rate_limit import limiteur
from app.core.security import create_access_token
from app.db.session import Base, get_db
from app.models.agence import Agence
from app.models.enums import UserRole
from app.models.equipe import EquipeReponse, EquipeUnite
from app.models.feedback import Feedback
from app.models.organisation import Organisation
from app.models.qr_code import QRCode
from app.models.utilisateur import Utilisateur
from app.services.equipe_anonymat import masquer_texte, semaine_de
from app.services.equipe_resultats import choisir_visibles
from tests.base_de_test import creer_moteur_de_test
from tests.fabriques import forfait_sans_limite

AUJOURD_HUI = date.today()


# ───────────────────────── Fonctions pures ─────────────────────────

@pytest.mark.parametrize("texte, absent", [
    ("Appelez-moi au 70 12 34 56 svp", "70 12 34 56"),
    ("mon numéro +226 76123456", "76123456"),
    ("ou 0022670123456", "70123456"),
    ("écrivez à awa.ouedraogo@exemple.bf", "awa.ouedraogo"),
    ("M. Sawadogo nous crie dessus", "Sawadogo"),
    ("Madame Kaboré Aminata est super", "Kaboré"),
    ("merci à Issouf pour la panne", "Issouf"),
    ("voir @salif.k sur facebook", "salif.k"),
])
def test_masquage_avant_enregistrement(texte, absent):
    resultat = masquer_texte(texte)
    assert absent not in resultat


def test_masquage_garde_le_sens_et_les_textes_vides():
    assert masquer_texte("La plateforme Orange Money est lente") == "La plateforme Orange Money est lente"
    assert masquer_texte("   ") is None and masquer_texte(None) is None


def test_semaine_est_toujours_un_lundi():
    for i in range(14):
        jour = date(2026, 12, 1) + timedelta(days=i)
        assert semaine_de(jour).weekday() == 0 and 0 <= (jour - semaine_de(jour)).days <= 6


def test_choisir_visibles_empeche_la_soustraction():
    # 3 parties de 10, 10 et 3 réponses sur un total affiché de 23 : la partie de 3 est masquée, et 23 - 10 - 10 = 3 la révélerait.
    # Une partie de 10 doit donc être masquée aussi : la part cachée (13) atteint le seuil.
    visibles = choisir_visibles(23, {"a": 10, "b": 10, "c": 3})
    assert "c" not in visibles and len(visibles) == 1
    assert choisir_visibles(20, {"a": 10, "b": 10}) == {"a", "b"}
    assert choisir_visibles(14, {"a": 10, "b": 4}) == set()        # tout masquer plutôt que révéler 4
    assert choisir_visibles(15, {"a": 10, "b": 5}) == {"a", "b"}


def test_le_schema_d_une_reponse_ne_peut_pas_identifier_quelqu_un():
    colonnes = set(EquipeReponse.__table__.c.keys())
    assert colonnes == {"id", "unite_id", "semaine", "metier", "q1", "q2", "q3", "q4", "q5", "q6", "enps", "commentaire",
                        "theme_commentaire"}
    cles_etrangeres = {fk.column.table.name for fk in EquipeReponse.__table__.foreign_keys}
    assert cles_etrangeres == {"equipe_unites"}


# ───────────────────────── Routes ─────────────────────────

@pytest.fixture()
def ctx():
    moteur = creer_moteur_de_test()
    for table in Base.metadata.sorted_tables:
        try:
            table.create(moteur, checkfirst=True)
        except Exception:  # noqa: BLE001
            pass
    Session = sessionmaker(bind=moteur)

    def base():
        d = Session()
        try:
            yield d
        finally:
            d.close()

    app = FastAPI()
    app.include_router(equipe.router, prefix="/equipe")
    app.dependency_overrides[get_db] = base
    db = Session()
    plan = forfait_sans_limite(db)
    org_a, org_b = (Organisation(id=uuid4(), nom=n, active=True, plan_id=plan) for n in ("Org A", "Org B"))
    db.add_all([org_a, org_b]); db.flush()
    agence = Agence(id=uuid4(), organisation_id=org_a.id, nom="Agence Sud", ville="Ouaga", active=True, seuil_alerte=70)
    db.add(agence); db.flush()
    qr = QRCode(id=uuid4(), agence_id=agence.id, code="QR-SUD", url="http://t/QR-SUD", actif=True)
    db.add(qr)

    def compte(role, org, agence_id=None):
        u = Utilisateur(id=uuid4(), organisation_id=org.id, agence_id=agence_id, nom="N", prenom="P", email=f"{uuid4().hex[:8]}@t.io",
                        mot_de_passe_hash="x", role=role, active=True)
        db.add(u); db.flush()
        return u.id

    ids = SimpleNamespace(cx_a=compte(UserRole.CX_MANAGER, org_a), cx_b=compte(UserRole.CX_MANAGER, org_b),
                          am_a=compte(UserRole.AGENCY_MANAGER, org_a, agence.id))

    def unite(nom, effectif, parent=None, ordre=0):
        u = EquipeUnite(id=uuid4(), organisation_id=org_a.id, parent_id=parent, nom=nom, groupe="Boutiques", metier="premiere_ligne",
                        effectif=effectif, ordre=ordre, code=f"EQ-{uuid4().hex[:10]}")
        db.add(u); db.flush()
        return u

    zone = unite("Zone Sud", 30, ordre=1)
    boutique = unite("Boutique Ouaga 2000", 5, parent=zone.id, ordre=2)
    siege = unite("Direction finance", 12, ordre=3)
    petite = unite("Direction juridique", 4, ordre=4)
    zone.agences.append(agence)
    db.commit()
    c = SimpleNamespace(Session=Session, client=TestClient(app), org_a=org_a.id, org_b=org_b.id, ids=ids, qr=qr.id,
                        agence=agence.id, zone_id=zone.id, boutique_id=boutique.id, zone=zone.code, boutique=boutique.code, siege=siege.code, petite=petite.code)
    db.close()
    return c


def H(uid):
    return {"Authorization": f"Bearer {create_access_token(str(uid))}"}


def repondre(ctx, code, n, valeur=4, commentaire=None):
    for _ in range(n):
        limiteur.reinitialiser()      # la limite par adresse (10 par minute) n'est pas le sujet de ces tests
        r = ctx.client.post(f"/equipe/public/{code}/reponses", json={"metier": "premiere_ligne", "q1": valeur, "q2": valeur,
                                                                      "q3": valeur, "q4": 3, "q5": 3, "q6": 3, "enps": 9,
                                                                      "commentaire": commentaire})
        assert r.status_code == 201, r.text


def test_formulaire_public_et_envoi_anonyme(ctx):
    r = ctx.client.get(f"/equipe/public/{ctx.zone}")
    assert r.status_code == 200 and r.json()["unite"] == "Zone Sud" and len(r.json()["questions_communes"]) == 3
    r = ctx.client.post(f"/equipe/public/{ctx.zone}/reponses", json={"metier": "premiere_ligne", "q1": 2, "q2": 1, "q3": 3, "q4": 2,
                                                                      "q5": 2, "q6": 4, "commentaire": "Appelez M. Kaboré au 70123456"})
    assert r.status_code == 201
    assert set(r.json()) == {"enregistre", "commentaire_masque"}           # ni identifiant ni date renvoyés
    db = ctx.Session()
    rep = db.query(EquipeReponse).one()
    assert rep.semaine == semaine_de(AUJOURD_HUI)
    assert "70123456" not in rep.commentaire and "Kaboré" not in rep.commentaire
    db.close()


def test_envoi_refuse_les_champs_inattendus_et_les_codes_inconnus(ctx):
    corps = {"metier": "siege", "q1": 3, "q2": 3, "q3": 3, "q4": 3, "q5": 3, "q6": 3}
    assert ctx.client.post(f"/equipe/public/{ctx.zone}/reponses", json={**corps, "telephone": "70123456"}).status_code == 422
    assert ctx.client.post(f"/equipe/public/{ctx.zone}/reponses", json={**corps, "q1": 9}).status_code == 422
    assert ctx.client.post("/equipe/public/INCONNU/reponses", json=corps).status_code == 404
    assert ctx.client.get("/equipe/public/INCONNU").status_code == 404


def test_seuil_sous_unite_et_absence_de_soustraction(ctx):
    repondre(ctx, ctx.zone, 8, valeur=4)
    repondre(ctx, ctx.boutique, 3, valeur=1)      # 3 réponses : masquée, comptée dans la zone
    repondre(ctx, ctx.siege, 6, valeur=5)
    repondre(ctx, ctx.petite, 2, valeur=2)        # 2 réponses : masquée ; 19 - 11 - 6 = 2 la révélerait → une autre unité masquée
    r = ctx.client.get("/equipe/vue-ensemble", headers=H(ctx.ids.cx_a))
    assert r.status_code == 200, r.text
    v = r.json()
    par_nom = {u["nom"]: u for u in v["unites"]}
    assert v["reponses"] == 19
    zone = par_nom["Zone Sud"]
    assert zone["visible"] and zone["reponses"] == 11            # 8 propres + 3 de la boutique
    assert zone["sous_unites"][0]["visible"] is False and zone["sous_unites"][0]["moral"] is None
    assert par_nom["Direction juridique"]["visible"] is False and par_nom["Direction juridique"]["moral"] is None
    # La part cachée de l'organisation est nulle ou atteint le seuil : impossible de retrouver la direction juridique.
    cachees = v["reponses"] - sum(u["reponses"] for u in v["unites"] if u["visible"])
    assert cachees == 0 or cachees >= v["seuil"]
    # Aucune valeur individuelle dans toute la réponse : 1 (la note de la boutique) n'apparaît comme moral nulle part.
    assert all(u["moral"] in (None,) or u["moral"] >= 2 for u in v["unites"])


def test_croisement_avec_les_avis_clients_a_partir_de_5_avis(ctx):
    repondre(ctx, ctx.zone, 6, valeur=3, commentaire="La plateforme Orange Money est en panne")
    db = ctx.Session()
    for i in range(4):
        db.add(Feedback(id=uuid4(), qr_code_id=ctx.qr, note=2, commentaire="lent", statut_traitement="nouveau",
                        date_soumission=datetime.now(timezone.utc)))
    db.commit()
    v = ctx.client.get("/equipe/croisement", headers=H(ctx.ids.cx_a)).json()
    zone = v["unites"][0]
    assert zone["satisfaction"][-1] is None                      # 4 avis : pas assez
    assert zone["employes"]["theme"] == "Outils et systèmes" and zone["employes"]["mentions"] == 6
    db.add(Feedback(id=uuid4(), qr_code_id=ctx.qr, note=4, commentaire="ok", statut_traitement="nouveau",
                    date_soumission=datetime.now(timezone.utc)))
    db.commit(); db.close()
    zone = ctx.client.get("/equipe/croisement", headers=H(ctx.ids.cx_a)).json()["unites"][0]
    assert zone["satisfaction"][-1] == 2.4


def test_roles_et_isolation(ctx):
    repondre(ctx, ctx.siege, 6)
    assert ctx.client.get("/equipe/vue-ensemble", headers=H(ctx.ids.am_a)).status_code == 403
    assert ctx.client.get("/equipe/vue-ensemble").status_code == 401
    autre = ctx.client.get("/equipe/vue-ensemble", headers=H(ctx.ids.cx_b)).json()
    assert autre["unites"] == [] and autre["reponses"] is None
    a = ctx.client.post("/equipe/actions", headers=H(ctx.ids.cx_a),
                        json={"titre": "Revoir les objectifs", "origine": "Zone Sud : moral 3,1", "responsable": "Direction commerciale"})
    assert a.status_code == 201
    assert ctx.client.patch(f"/equipe/actions/{a.json()['id']}", headers=H(ctx.ids.cx_b), json={"statut": "fait"}).status_code == 404
    assert ctx.client.patch(f"/equipe/actions/{a.json()['id']}", headers=H(ctx.ids.cx_a), json={"statut": "fait"}).json()["statut"] == "fait"


def test_idees_masquees_et_unite_cachee_sous_le_seuil(ctx):
    r = ctx.client.post(f"/equipe/public/{ctx.zone}/idees", json={"theme": "Reconnaissance", "texte": "merci à Issouf pour hier"})
    assert r.status_code == 201 and "Issouf" not in r.json()["texte_masque"]
    idees = ctx.client.get("/equipe/idees", headers=H(ctx.ids.cx_a)).json()
    assert idees[0]["idees"][0]["unite"] == "Plusieurs équipes"           # une seule idée de cette unité : pas de nom d'unité
    assert "Issouf" not in str(idees)


def test_les_envois_publics_sont_limites_par_adresse(ctx):
    corps = {"metier": "siege", "q1": 3, "q2": 3, "q3": 3, "q4": 3, "q5": 3, "q6": 3}
    statuts = [ctx.client.post(f"/equipe/public/{ctx.siege}/reponses", json=corps).status_code for _ in range(12)]
    assert statuts.count(201) == 10 and statuts[-1] == 429


def test_la_direction_cree_ses_equipes_et_leurs_affiches(ctx):
    c = ctx.client
    r = c.post("/equipe/unites", headers=H(ctx.ids.cx_a), json={
        "nom": "  Boutique Kwamé N'Krumah ", "groupe": "Boutiques", "metier": "premiere_ligne", "effectif": 9,
        "parent_id": str(ctx.zone_id), "agence_ids": [str(ctx.agence)]})
    assert r.status_code == 201, r.text
    u = r.json()
    assert u["nom"] == "Boutique Kwamé N'Krumah" and u["agences"][0]["nom"] == "Agence Sud"
    assert u["code"].startswith("EQ-") and len(u["code"]) == 15 and u["lien"].endswith(f"/equipe/{u['code']}")
    # Le formulaire public de la nouvelle équipe fonctionne aussitôt.
    assert c.get(f"/equipe/public/{u['code']}").json()["unite"] == "Boutique Kwamé N'Krumah"

    # Modification, puis nouveau code : l'ancien lien cesse de fonctionner.
    r = c.patch(f"/equipe/unites/{u['id']}", headers=H(ctx.ids.cx_a), json={"effectif": 11, "agence_ids": []})
    assert r.json()["effectif"] == 11 and r.json()["agences"] == []
    nouveau = c.post(f"/equipe/unites/{u['id']}/nouveau-code", headers=H(ctx.ids.cx_a)).json()["code"]
    assert nouveau != u["code"]
    assert c.get(f"/equipe/public/{u['code']}").status_code == 404
    assert c.get(f"/equipe/public/{nouveau}").status_code == 200


def test_creation_d_equipe_controlee(ctx):
    c = ctx.client
    base = {"nom": "Equipe", "groupe": "Siège", "metier": "siege", "effectif": 5}
    # Un seul niveau de sous-équipe (la règle anti-soustraction raisonne parent → sous-unités).
    r = c.post("/equipe/unites", headers=H(ctx.ids.cx_a), json={**base, "parent_id": str(ctx.boutique_id)})
    assert r.status_code == 422
    # Pas d'agence ni d'équipe d'une autre organisation.
    assert c.post("/equipe/unites", headers=H(ctx.ids.cx_b), json={**base, "agence_ids": [str(ctx.agence)]}).status_code == 422
    assert c.post("/equipe/unites", headers=H(ctx.ids.cx_b), json={**base, "parent_id": str(ctx.zone_id)}).status_code == 404
    assert c.patch(f"/equipe/unites/{ctx.zone_id}", headers=H(ctx.ids.cx_b), json={"effectif": 1}).status_code == 404
    assert c.post(f"/equipe/unites/{ctx.zone_id}/nouveau-code", headers=H(ctx.ids.cx_b)).status_code == 404
    # Ni un manager d'agence, ni des champs inattendus.
    assert c.post("/equipe/unites", headers=H(ctx.ids.am_a), json=base).status_code == 403
    assert c.post("/equipe/unites", headers=H(ctx.ids.cx_a), json={**base, "code": "EQ-CHOISI"}).status_code == 422
    assert c.post("/equipe/unites", headers=H(ctx.ids.cx_a), json={**base, "effectif": -1}).status_code == 422
