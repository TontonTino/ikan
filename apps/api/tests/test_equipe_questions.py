"""
RH-07 : résultats du baromètre question par question, avec leur évolution, au même seuil d'anonymat que le reste du mode Équipe.

Le contexte (organisations, comptes, unités) vient de test_mode_equipe : la zone Sud et sa boutique, la direction finance (dirigée
par le chef d'unité) et la direction juridique, toutes rattachées à l'organisation A.
"""
from app.core.rate_limit import limiteur
from app.services.equipe_resultats import _repartition
from tests.test_mode_equipe import H, ctx  # noqa: F401  (ctx est une fixture pytest)


def envoyer(ctx, code, n, metier="premiere_ligne", communes=4, metier_valeur=3):
    for _ in range(n):
        limiteur.reinitialiser()
        corps = {"metier": metier, "q1": communes, "q2": communes, "q3": communes,
                 "q4": metier_valeur, "q5": metier_valeur, "q6": metier_valeur, "enps": 8}
        r = ctx.client.post(f"/equipe/public/{code}/reponses", json=corps)
        assert r.status_code == 201, r.text


def test_repartition_toujours_egale_a_100():
    assert _repartition([1, 3, 4, 5, 5, 5, 2]) == {"favorable": 57, "neutre": 14, "defavorable": 29}
    assert sum(_repartition([1, 2, 3]).values()) == 100
    assert _repartition([5, 5, 5, 5, 5]) == {"favorable": 100, "neutre": 0, "defavorable": 0}


def test_chaque_question_avec_son_evolution_et_sa_repartition(ctx):
    envoyer(ctx, ctx.zone, 12, communes=4, metier_valeur=3)
    r = ctx.client.get("/equipe/questions", headers=H(ctx.ids.rh_a))
    assert r.status_code == 200, r.text
    v = r.json()
    assert v["perimetre"] == "organisation" and v["reponses"] == 12 and len(v["mois"]) == 6
    assert [q["cle"] for q in v["communes"]] == ["q1", "q2", "q3"]
    q1 = v["communes"][0]
    assert q1["score"] == 4.0 and q1["serie"][-1] == 4.0 and q1["serie"][:-1] == [None] * 5
    assert q1["ecart"] is None                                   # pas de mois précédent affichable
    assert q1["repartition"] == {"favorable": 100, "neutre": 0, "defavorable": 0}
    assert q1["texte"] and q1["theme"]
    [metier] = v["metiers"]
    assert metier["metier"] == "premiere_ligne" and metier["reponses"] == 12
    assert [q["cle"] for q in metier["questions"]] == ["q4", "q5", "q6"]
    assert metier["questions"][0]["score"] == 3.0 and metier["questions"][0]["repartition"]["neutre"] == 100


def test_rien_sous_le_seuil(ctx):
    envoyer(ctx, ctx.zone, 4)
    v = ctx.client.get("/equipe/questions", headers=H(ctx.ids.rh_a)).json()
    assert v["reponses"] is None and v["communes"] == [] and v["metiers"] == []


def test_un_metier_n_est_jamais_deductible_par_soustraction(ctx):
    # 10 réponses « première ligne » et 3 « siège » : le siège est sous le seuil. Montrer la première ligne permettrait de retrouver
    # le siège (13 - 10 = 3) : aucun métier n'est donc détaillé, seules les questions communes à tous restent visibles.
    envoyer(ctx, ctx.zone, 10, metier="premiere_ligne")
    envoyer(ctx, ctx.siege, 3, metier="siege", metier_valeur=1)
    v = ctx.client.get("/equipe/questions", headers=H(ctx.ids.rh_a)).json()
    assert v["reponses"] == 13 and len(v["communes"]) == 3
    assert v["metiers"] == []
    # La même règle protège désormais les thèmes de la vue d'ensemble.
    assert ctx.client.get("/equipe/vue-ensemble", headers=H(ctx.ids.rh_a)).json()["themes"] == []


def test_deux_metiers_au_dessus_du_seuil_sont_detailles(ctx):
    envoyer(ctx, ctx.zone, 8, metier="premiere_ligne")
    envoyer(ctx, ctx.siege, 6, metier="siege", metier_valeur=2)
    v = ctx.client.get("/equipe/questions", headers=H(ctx.ids.rh_a)).json()
    assert [m["metier"] for m in v["metiers"]] == ["premiere_ligne", "siege"]
    siege = v["metiers"][1]
    assert siege["libelle"] == "Siège" and siege["questions"][0]["repartition"]["defavorable"] == 100


def test_une_seule_equipe_et_perimetre_du_chef(ctx):
    envoyer(ctx, ctx.zone, 8)
    envoyer(ctx, ctx.siege, 6, metier="siege", communes=5)
    # Le RH peut zoomer sur une équipe visible.
    v = ctx.client.get(f"/equipe/questions?unite_id={ctx.siege_id}", headers=H(ctx.ids.rh_a)).json()
    assert v["perimetre"] == "unite" and v["unite"]["nom"] == "Direction finance" and v["reponses"] == 6
    assert v["communes"][0]["score"] == 5.0
    # Une sous-unité n'est pas une équipe zoomable : ses réponses comptent dans sa zone.
    assert ctx.client.get(f"/equipe/questions?unite_id={ctx.boutique_id}", headers=H(ctx.ids.rh_a)).status_code == 404
    # Le chef d'unité ne voit que la direction finance, même s'il demande la zone Sud.
    chef = ctx.client.get("/equipe/questions", headers=H(ctx.ids.chef_a)).json()
    assert chef["perimetre"] == "unites" and chef["reponses"] == 6 and chef["communes"][0]["score"] == 5.0
    assert ctx.client.get(f"/equipe/questions?unite_id={ctx.zone_id}", headers=H(ctx.ids.chef_a)).status_code == 404


def test_une_equipe_masquee_reste_masquee_au_zoom(ctx):
    envoyer(ctx, ctx.zone, 8)
    envoyer(ctx, ctx.siege, 3, metier="siege")      # sous le seuil : jamais affichée seule
    v = ctx.client.get(f"/equipe/questions?unite_id={ctx.siege_id}", headers=H(ctx.ids.rh_a)).json()
    assert v["reponses"] is None and v["communes"] == []


def test_roles_et_isolation(ctx):
    envoyer(ctx, ctx.zone, 8)
    for role in ("dg_a", "cx_a", "am_a"):
        assert ctx.client.get("/equipe/questions", headers=H(getattr(ctx.ids, role))).status_code == 403, role
    autre = ctx.client.get("/equipe/questions", headers=H(ctx.ids.rh_b)).json()
    assert autre["reponses"] is None and autre["communes"] == []
    assert ctx.client.get(f"/equipe/questions?unite_id={ctx.zone_id}", headers=H(ctx.ids.rh_b)).status_code == 404
