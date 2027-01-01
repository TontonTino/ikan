"""
Mode Équipe — anonymat garanti par le serveur.

Vrai routeur, vrai JWT, SQLite en mémoire (ou PostgreSQL jetable si TEST_DATABASE_URL). Vérifie :
 - masquage des noms, numéros et e-mails AVANT l'enregistrement ; semaine seulement, jamais la date ni l'heure ;
 - schéma d'une réponse : aucune colonne d'IP, d'heure, d'identifiant d'appareil ou de lien vers une autre table que l'unité ;
 - seuil de 5 réponses, sous-unités comptées dans leur unité, et AUCUNE déduction par soustraction ;
 - isolation entre organisations, et rôles (seul le CX Manager lit les résultats).
"""
from datetime import date, datetime, time, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.api.v1.endpoints import direction, equipe
from app.core.rate_limit import limiteur
from app.core.security import create_access_token
from app.db.session import Base, get_db
from app.models.agence import Agence
from app.models.analyse_ia import AnalyseIA
from app.models.enums import CriticiteType, SentimentType, UserRole
from app.models.equipe import EquipeAction, EquipeReponse, EquipeUnite, equipe_unite_chefs
from app.models.feedback import Feedback
from app.models.organisation import Organisation
from app.models.qr_code import QRCode
from app.models.utilisateur import Utilisateur
from app.services.equipe_anonymat import masquer_texte, semaine_de
from app.services.equipe_resultats import choisir_visibles
from tests.base_de_test import creer_moteur_de_test
from tests.fabriques import forfait_sans_limite

AUJOURD_HUI = date.today()
# Avis clients datés DANS la semaine du baromètre : le mois « courant » du mode Équipe est celui de la semaine de référence
# (dates arrondies au lundi, pour l'anonymat). Un avis daté « maintenant » tombait dans le mois suivant les premiers jours
# d'un mois commencé en milieu de semaine (échec du 1er janvier 2027).
DANS_LA_SEMAINE = datetime.combine(semaine_de(AUJOURD_HUI), time(12, 0), tzinfo=timezone.utc)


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
    app.include_router(direction.router, prefix="/direction")
    app.dependency_overrides[get_db] = base
    db = Session()
    plan = forfait_sans_limite(db)
    org_a, org_b = (Organisation(id=uuid4(), nom=n, active=True, plan_id=plan) for n in ("Org A", "Org B"))
    db.add_all([org_a, org_b]); db.flush()
    agence = Agence(id=uuid4(), organisation_id=org_a.id, nom="Agence Sud", ville="Ouaga", active=True, seuil_alerte=70)
    db.add(agence); db.flush()
    qr = QRCode(id=uuid4(), agence_id=agence.id, code="QR-SUD", url="http://t/QR-SUD", actif=True)
    db.add(qr)

    def compte(role, org, agence_id=None, secondaire=None):
        u = Utilisateur(id=uuid4(), organisation_id=org.id, agence_id=agence_id, nom="N", prenom="P", email=f"{uuid4().hex[:8]}@t.io",
                        mot_de_passe_hash="x", role=role, role_secondaire=secondaire, active=True)
        db.add(u); db.flush()
        return u.id

    ids = SimpleNamespace(cx_a=compte(UserRole.CX_MANAGER, org_a), rh_a=compte(UserRole.RH, org_a), rh_b=compte(UserRole.RH, org_b),
                          dg_a=compte(UserRole.DIRECTION, org_a), chef_a=compte(UserRole.CHEF_UNITE, org_a),
                          am_a=compte(UserRole.AGENCY_MANAGER, org_a, agence.id),
                          amchef_a=compte(UserRole.AGENCY_MANAGER, org_a, agence.id, secondaire=UserRole.CHEF_UNITE))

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
    db.flush()
    # Le chef d'unité dirige la direction finance ; le responsable de boutique (compte cumulé) dirige la zone Sud.
    db.execute(equipe_unite_chefs.insert(), [{"unite_id": siege.id, "utilisateur_id": ids.chef_a},
                                             {"unite_id": zone.id, "utilisateur_id": ids.amchef_a}])
    db.commit()
    c = SimpleNamespace(Session=Session, client=TestClient(app), org_a=org_a.id, org_b=org_b.id, ids=ids, qr=qr.id,
                        agence=agence.id, zone_id=zone.id, boutique_id=boutique.id, siege_id=siege.id, zone=zone.code, boutique=boutique.code, siege=siege.code, petite=petite.code)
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
    r = ctx.client.get("/equipe/vue-ensemble", headers=H(ctx.ids.rh_a))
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
                        date_soumission=DANS_LA_SEMAINE))
    db.commit()
    v = ctx.client.get("/equipe/croisement", headers=H(ctx.ids.dg_a)).json()
    zone = v["unites"][0]
    assert zone["satisfaction"][-1] is None                      # 4 avis : pas assez
    assert zone["employes"]["theme"] == "Outils et systèmes" and zone["employes"]["mentions"] == 6
    db.add(Feedback(id=uuid4(), qr_code_id=ctx.qr, note=4, commentaire="ok", statut_traitement="nouveau",
                    date_soumission=DANS_LA_SEMAINE))
    db.commit(); db.close()
    zone = ctx.client.get("/equipe/croisement", headers=H(ctx.ids.dg_a)).json()["unites"][0]
    assert zone["satisfaction"][-1] == 2.4


def test_roles_et_isolation(ctx):
    repondre(ctx, ctx.siege, 6)
    assert ctx.client.get("/equipe/vue-ensemble", headers=H(ctx.ids.am_a)).status_code == 403
    assert ctx.client.get("/equipe/vue-ensemble", headers=H(ctx.ids.cx_a)).status_code == 403   # le CX ne voit que les clients
    assert ctx.client.get("/equipe/vue-ensemble").status_code == 401
    autre = ctx.client.get("/equipe/vue-ensemble", headers=H(ctx.ids.rh_b)).json()
    assert autre["unites"] == [] and autre["reponses"] is None
    a = ctx.client.post("/equipe/actions", headers=H(ctx.ids.rh_a),
                        json={"titre": "Revoir les objectifs", "origine": "Zone Sud : moral 3,1", "responsable": "Direction commerciale"})
    assert a.status_code == 201
    assert ctx.client.patch(f"/equipe/actions/{a.json()['id']}", headers=H(ctx.ids.rh_b), json={"statut": "fait"}).status_code == 404
    assert ctx.client.patch(f"/equipe/actions/{a.json()['id']}", headers=H(ctx.ids.rh_a), json={"statut": "fait"}).json()["statut"] == "fait"


def test_idees_masquees_et_unite_cachee_sous_le_seuil(ctx):
    r = ctx.client.post(f"/equipe/public/{ctx.zone}/idees", json={"theme": "Reconnaissance", "texte": "merci à Issouf pour hier"})
    assert r.status_code == 201 and "Issouf" not in r.json()["texte_masque"]
    idees = ctx.client.get("/equipe/idees", headers=H(ctx.ids.rh_a)).json()
    assert idees[0]["idees"][0]["unite"] == "Plusieurs équipes"           # une seule idée de cette unité : pas de nom d'unité
    assert "Issouf" not in str(idees)


def test_les_envois_publics_sont_limites_par_adresse(ctx):
    corps = {"metier": "siege", "q1": 3, "q2": 3, "q3": 3, "q4": 3, "q5": 3, "q6": 3}
    statuts = [ctx.client.post(f"/equipe/public/{ctx.siege}/reponses", json=corps).status_code for _ in range(12)]
    assert statuts.count(201) == 10 and statuts[-1] == 429


def test_la_direction_cree_ses_equipes_et_leurs_affiches(ctx):
    c = ctx.client
    r = c.post("/equipe/unites", headers=H(ctx.ids.rh_a), json={
        "nom": "  Boutique Kwamé N'Krumah ", "groupe": "Boutiques", "metier": "premiere_ligne", "effectif": 9,
        "parent_id": str(ctx.zone_id), "agence_ids": [str(ctx.agence)]})
    assert r.status_code == 201, r.text
    u = r.json()
    assert u["nom"] == "Boutique Kwamé N'Krumah" and u["agences"][0]["nom"] == "Agence Sud"
    assert u["code"].startswith("EQ-") and len(u["code"]) == 15 and u["lien"].endswith(f"/equipe/{u['code']}")
    # Le formulaire public de la nouvelle équipe fonctionne aussitôt.
    assert c.get(f"/equipe/public/{u['code']}").json()["unite"] == "Boutique Kwamé N'Krumah"

    # Modification, puis nouveau code : l'ancien lien cesse de fonctionner.
    r = c.patch(f"/equipe/unites/{u['id']}", headers=H(ctx.ids.rh_a), json={"effectif": 11, "agence_ids": []})
    assert r.json()["effectif"] == 11 and r.json()["agences"] == []
    nouveau = c.post(f"/equipe/unites/{u['id']}/nouveau-code", headers=H(ctx.ids.rh_a)).json()["code"]
    assert nouveau != u["code"]
    assert c.get(f"/equipe/public/{u['code']}").status_code == 404
    assert c.get(f"/equipe/public/{nouveau}").status_code == 200


def test_creation_d_equipe_controlee(ctx):
    c = ctx.client
    base = {"nom": "Equipe", "groupe": "Siège", "metier": "siege", "effectif": 5}
    # Un seul niveau de sous-équipe (la règle anti-soustraction raisonne parent → sous-unités).
    r = c.post("/equipe/unites", headers=H(ctx.ids.rh_a), json={**base, "parent_id": str(ctx.boutique_id)})
    assert r.status_code == 422
    # Pas d'agence ni d'équipe d'une autre organisation.
    assert c.post("/equipe/unites", headers=H(ctx.ids.rh_b), json={**base, "agence_ids": [str(ctx.agence)]}).status_code == 422
    assert c.post("/equipe/unites", headers=H(ctx.ids.rh_b), json={**base, "parent_id": str(ctx.zone_id)}).status_code == 404
    assert c.patch(f"/equipe/unites/{ctx.zone_id}", headers=H(ctx.ids.rh_b), json={"effectif": 1}).status_code == 404
    assert c.post(f"/equipe/unites/{ctx.zone_id}/nouveau-code", headers=H(ctx.ids.rh_b)).status_code == 404
    # Ni un manager d'agence, ni des champs inattendus.
    assert c.post("/equipe/unites", headers=H(ctx.ids.am_a), json=base).status_code == 403
    assert c.post("/equipe/unites", headers=H(ctx.ids.rh_a), json={**base, "code": "EQ-CHOISI"}).status_code == 422
    assert c.post("/equipe/unites", headers=H(ctx.ids.rh_a), json={**base, "effectif": -1}).status_code == 422


# ─────────── Rôles : RH, chef d'unité (seul ou cumulé), direction ───────────

def test_le_chef_d_unite_ne_voit_que_ses_unites_sans_idees_ni_croisement(ctx):
    repondre(ctx, ctx.zone, 8, valeur=4)
    repondre(ctx, ctx.siege, 6, valeur=5)
    repondre(ctx, ctx.petite, 5, valeur=2)          # visible pour le RH, mais pas une unité de ce chef
    v = ctx.client.get("/equipe/vue-ensemble", headers=H(ctx.ids.chef_a)).json()
    assert v["perimetre"] == "unites"
    assert [u["nom"] for u in v["unites"]] == ["Direction finance"]
    assert v["reponses"] == 6 and v["effectif_total"] == 12 and v["moral"] == 5.0
    assert "serie_organisation" in v                                   # repère agrégé de l'organisation
    assert "Direction juridique" not in str(v) and "Zone Sud" not in str(v)    # rien des autres unités
    for route in ("/equipe/idees", "/equipe/croisement", "/equipe/retours", "/equipe/chefs"):
        assert ctx.client.get(route, headers=H(ctx.ids.chef_a)).status_code == 403, route
    assert ctx.client.post("/equipe/unites", headers=H(ctx.ids.chef_a),
                           json={"nom": "X", "groupe": "Siège", "metier": "siege", "effectif": 5}).status_code == 403
    # Les affiches de ses unités seulement.
    assert [u["nom"] for u in ctx.client.get("/equipe/unites", headers=H(ctx.ids.chef_a)).json()] == ["Direction finance"]


def test_le_compte_cumule_voit_sa_zone_et_ses_sous_unites(ctx):
    repondre(ctx, ctx.zone, 8, valeur=4)
    v = ctx.client.get("/equipe/vue-ensemble", headers=H(ctx.ids.amchef_a)).json()
    assert [u["nom"] for u in v["unites"]] == ["Zone Sud"]
    noms = {u["nom"] for u in ctx.client.get("/equipe/unites", headers=H(ctx.ids.amchef_a)).json()}
    assert noms == {"Zone Sud", "Boutique Ouaga 2000"}


def test_un_chef_sans_unite_ne_voit_rien(ctx):
    db = ctx.Session()
    seul = Utilisateur(id=uuid4(), organisation_id=ctx.org_a, nom="N", prenom="P", email="seul@t.io", mot_de_passe_hash="x",
                       role=UserRole.CHEF_UNITE, active=True)
    db.add(seul); db.commit(); seul_id = seul.id; db.close()
    repondre(ctx, ctx.zone, 8)
    v = ctx.client.get("/equipe/vue-ensemble", headers=H(seul_id)).json()
    assert v["unites"] == [] and v["reponses"] is None and v["moral"] is None
    assert ctx.client.get("/equipe/unites", headers=H(seul_id)).json() == []
    assert ctx.client.get("/equipe/actions", headers=H(seul_id)).json() == []


def test_actions_du_chef_limitees_a_ses_unites(ctx):
    c = ctx.client
    base = {"titre": "Réparer la caisse", "origine": "Outils en baisse", "responsable": "Chef de service"}
    assert c.post("/equipe/actions", headers=H(ctx.ids.chef_a), json=base).status_code == 403                    # sans unité
    assert c.post("/equipe/actions", headers=H(ctx.ids.chef_a), json={**base, "unite_id": str(ctx.zone_id)}).status_code == 403
    mienne = c.post("/equipe/actions", headers=H(ctx.ids.chef_a), json={**base, "unite_id": str(ctx.siege_id)})
    assert mienne.status_code == 201 and mienne.json()["unite"] == "Direction finance"
    autre = c.post("/equipe/actions", headers=H(ctx.ids.rh_a), json={**base, "unite_id": str(ctx.zone_id)}).json()
    assert [a["id"] for a in c.get("/equipe/actions", headers=H(ctx.ids.chef_a)).json()] == [mienne.json()["id"]]
    assert len(c.get("/equipe/actions", headers=H(ctx.ids.rh_a)).json()) == 2
    assert c.patch(f"/equipe/actions/{autre['id']}", headers=H(ctx.ids.chef_a), json={"statut": "fait"}).status_code == 404
    assert c.patch(f"/equipe/actions/{mienne.json()['id']}", headers=H(ctx.ids.chef_a), json={"statut": "en_cours"}).json()["statut"] == "en_cours"


def test_le_rh_gere_les_chefs_d_unite(ctx):
    c = ctx.client
    corps = {"nom": "Ouédraogo", "prenom": "Awa", "email": "Awa.O@Orange.test", "password": "Un-Mot-De-Passe-Solide-2026",
             "unite_ids": [str(ctx.zone_id)]}
    r = c.post("/equipe/chefs", headers=H(ctx.ids.rh_a), json=corps)
    assert r.status_code == 201, r.text
    chef = r.json()
    assert chef["email"] == "awa.o@orange.test" and chef["cumul"] is False and chef["unites"][0]["nom"] == "Zone Sud"
    assert c.post("/equipe/chefs", headers=H(ctx.ids.rh_a), json=corps).status_code == 400                     # e-mail déjà pris
    # Une sous-unité, une unité d'une autre organisation ou aucune unité : refusé.
    assert c.post("/equipe/chefs", headers=H(ctx.ids.rh_a), json={**corps, "email": "b@t.io", "unite_ids": [str(ctx.boutique_id)]}).status_code == 422
    assert c.post("/equipe/chefs", headers=H(ctx.ids.rh_b), json={**corps, "email": "c@t.io"}).status_code == 422
    assert c.post("/equipe/chefs", headers=H(ctx.ids.rh_a), json={**corps, "email": "d@t.io", "unite_ids": []}).status_code == 422
    # Changer ses unités, puis lui retirer ses droits : son compte (chef seul) est suspendu.
    assert c.patch(f"/equipe/chefs/{chef['id']}", headers=H(ctx.ids.rh_a), json={"unite_ids": [str(ctx.siege_id)]}).json()["unites"][0]["nom"] == "Direction finance"
    assert c.patch(f"/equipe/chefs/{chef['id']}", headers=H(ctx.ids.rh_b), json={"unite_ids": [str(ctx.siege_id)]}).status_code == 404
    assert c.delete(f"/equipe/chefs/{chef['id']}", headers=H(ctx.ids.rh_a)).status_code == 204
    db = ctx.Session()
    assert db.get(Utilisateur, UUID(chef["id"])).active is False
    db.close()


def test_cumul_d_un_responsable_d_agence(ctx):
    c = ctx.client
    candidats = c.get("/equipe/chefs/candidats", headers=H(ctx.ids.rh_a)).json()
    assert [x["id"] for x in candidats] == [str(ctx.ids.am_a)]                 # le compte déjà cumulé n'est plus candidat
    r = c.post("/equipe/chefs/cumul", headers=H(ctx.ids.rh_a), json={"utilisateur_id": str(ctx.ids.am_a), "unite_ids": [str(ctx.siege_id)]})
    assert r.status_code == 200 and r.json()["cumul"] is True
    assert c.get("/equipe/vue-ensemble", headers=H(ctx.ids.am_a)).status_code == 200      # le menu Équipe s'ouvre pour lui
    assert c.post("/equipe/chefs/cumul", headers=H(ctx.ids.rh_a),
                  json={"utilisateur_id": str(ctx.ids.cx_a), "unite_ids": [str(ctx.siege_id)]}).status_code == 404   # un CX : non
    # Retrait : il redevient simple responsable d'agence, son compte reste actif.
    assert c.delete(f"/equipe/chefs/{ctx.ids.am_a}", headers=H(ctx.ids.rh_a)).status_code == 204
    db = ctx.Session()
    compte = db.get(Utilisateur, ctx.ids.am_a)
    assert compte.active is True and compte.role_secondaire is None
    db.close()
    assert c.get("/equipe/vue-ensemble", headers=H(ctx.ids.am_a)).status_code == 403


def test_le_masquage_de_l_organisation_s_impose_au_chef(ctx):
    """Anti-soustraction calculée sur l'organisation entière : réduire le périmètre ne rend jamais visible une unité masquée."""
    repondre(ctx, ctx.zone, 8)
    repondre(ctx, ctx.siege, 6)
    repondre(ctx, ctx.petite, 2)            # 16 - 8 - 6 = 2 révélerait la direction juridique : la direction finance est masquée
    rh = {u["nom"]: u for u in ctx.client.get("/equipe/vue-ensemble", headers=H(ctx.ids.rh_a)).json()["unites"]}
    chef = ctx.client.get("/equipe/vue-ensemble", headers=H(ctx.ids.chef_a)).json()
    assert rh["Direction finance"]["visible"] is False
    assert chef["unites"][0]["visible"] is False and chef["reponses"] is None and chef["moral"] is None


def test_tableau_de_direction_cinq_blocs_et_synthese(ctx):
    repondre(ctx, ctx.zone, 8, valeur=2, commentaire="Le système de caisse plante tout le temps")
    repondre(ctx, ctx.siege, 6, valeur=4)
    db = ctx.Session()
    for i in range(6):
        fid = uuid4()
        db.add(Feedback(id=fid, qr_code_id=ctx.qr, note=2, commentaire="trop d'attente", statut_traitement="nouveau",
                        date_soumission=DANS_LA_SEMAINE))
        db.flush()
        db.add(AnalyseIA(id=uuid4(), feedback_id=fid, sentiment=SentimentType.NEGATIF, criticite=CriticiteType.ELEVEE, theme_principal="attente"))
    db.add(EquipeAction(organisation_id=ctx.org_a, titre="Réparer la caisse", origine="Outils", responsable="DSI", statut="fait"))
    db.add(EquipeAction(organisation_id=ctx.org_a, titre="Former", origine="Moral", responsable="RH", statut="a_faire",
                        echeance=date(2020, 1, 1)))
    db.commit(); db.close()

    assert ctx.client.get("/direction/tableau", headers=H(ctx.ids.rh_a)).status_code == 403
    assert ctx.client.get("/direction/tableau", headers=H(ctx.ids.cx_a)).status_code == 403
    r = ctx.client.get("/direction/tableau", headers=H(ctx.ids.dg_a))
    assert r.status_code == 200, r.text
    t = r.json()
    # 1. Santé : clients (6 avis ce mois, note 2) et équipes.
    assert t["sante"]["clients"]["note"] == 2.0 and t["sante"]["clients"]["avis_mois"] == 6
    assert t["sante"]["equipes"]["moral"] is not None
    # 2-3. La zone Sud est prioritaire, avec ses deux causes.
    assert t["zones"][0]["quadrant"] == "priorite"
    p = t["priorites"][0]
    assert p["nom"] == "Zone Sud" and p["cause_employes"] == "Outils et systèmes" and p["cause_clients"] == "Attente & délais"
    # 4. Actions : 1 faite sur 2, 1 en retard.
    assert t["actions"]["equipes"] == {"total": 2, "faites": 1, "en_cours": 0, "a_faire": 1, "en_retard": 1}
    # 5. Fiabilité : 14 réponses pour 46 personnes.
    assert t["fiabilite"]["participation"] == 30 and t["fiabilite"]["niveau"] == "moyenne"
    texte = " ".join(t["synthese"])
    assert "Zone Sud" in texte and "« Outils et systèmes »" in texte and "« Attente & délais »" in texte and "1 en retard" in texte
    # Aucune donnée individuelle : ni commentaire d'employé, ni avis client.
    assert "caisse plante" not in r.text and "trop d'attente" not in r.text
