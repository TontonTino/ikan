"""
AD-04 — un mot de passe défini par un AUTRE compte (création, réinitialisation) est temporaire : le compte ne peut que lire son profil
et choisir son propre mot de passe ; l'accès complet revient dès qu'il l'a fait. Le refus attendu n'est pas un « Accès refusé ».

Réutilise le contexte des tests du journal des mots de passe (vrai routeur, vrai JWT, SQLite jetable).
"""
from app.core.journal_acces import installer_journal_acces
from app.models.utilisateur import Utilisateur
from app.services import journal_audit as journal
from tests.test_mot_de_passe_audit import ACTUEL, NOUVEAU, _ecriture_synchrone, changer, ctx, lignes, patch  # noqa: F401

AUTRE = "Mot-de-passe-choisi-99"


def drapeau(ctx, uid):
    db = ctx.Session()
    try:
        return db.get(Utilisateur, uid).doit_changer_mot_de_passe
    finally:
        db.close()


def test_par_defaut_aucun_compte_n_a_de_mot_de_passe_a_changer(ctx):
    assert drapeau(ctx, ctx.ids.cx_x) is False
    r = ctx.client.get("/auth/me", headers=ctx.H(ctx.ids.cx_x))
    assert r.status_code == 200 and r.json()["doit_changer_mot_de_passe"] is False


def test_reinitialisation_par_un_tiers_pose_le_drapeau_sans_ligne_de_journal_supplementaire(ctx):
    assert patch(ctx, ctx.ids.cx_x, {"password": NOUVEAU}, ctx.ids.admin).status_code == 200
    assert drapeau(ctx, ctx.ids.cx_x) is True
    (ligne,) = lignes(ctx)                                   # toujours UNE ligne, le drapeau n'est pas un « champ modifié »
    assert ligne.action == journal.COMPTE_MOT_DE_PASSE_REINITIALISE and ligne.details == {"changement": "oui"}


def test_modification_sans_mot_de_passe_ne_pose_pas_le_drapeau(ctx):
    assert patch(ctx, ctx.ids.am_x1, {"nom": "Autre"}, ctx.ids.cx_x).status_code == 200
    assert drapeau(ctx, ctx.ids.am_x1) is False


def test_creation_par_un_tiers_pose_le_drapeau(ctx):
    r = ctx.client.post("/utilisateurs/", headers=ctx.H(ctx.ids.cx_x), json={
        "nom": "Neuf", "prenom": "Compte", "email": "neuf@t.io", "password": NOUVEAU, "role": "agency_manager", "agence_id": str(ctx.ids.ag_x1)})
    assert r.status_code in (200, 201), r.text
    db = ctx.Session()
    try:
        assert db.query(Utilisateur).filter(Utilisateur.email == "neuf@t.io").one().doit_changer_mot_de_passe is True
    finally:
        db.close()


def test_tant_que_le_mot_de_passe_n_est_pas_change_seuls_le_profil_et_le_changement_passent(ctx):
    patch(ctx, ctx.ids.cx_x, {"password": NOUVEAU}, ctx.ids.admin)
    h = ctx.H(ctx.ids.cx_x)
    profil = ctx.client.get("/auth/me", headers=h)
    assert profil.status_code == 200 and profil.json()["doit_changer_mot_de_passe"] is True
    for methode, route in (("get", "/utilisateurs/"), ("get", "/auth/agent-token"), ("patch", "/auth/me")):
        r = getattr(ctx.client, methode)(route, headers=h, **({"json": {"nom": "X"}} if methode == "patch" else {}))
        assert r.status_code == 403 and r.json()["detail"] == "Choisissez votre nouveau mot de passe pour continuer.", route


def test_choisir_son_mot_de_passe_retire_le_drapeau_et_rend_l_acces(ctx):
    patch(ctx, ctx.ids.cx_x, {"password": NOUVEAU}, ctx.ids.admin)
    assert changer(ctx, ctx.ids.cx_x, NOUVEAU, AUTRE).status_code == 200
    assert drapeau(ctx, ctx.ids.cx_x) is False
    assert ctx.client.get("/utilisateurs/", headers=ctx.H(ctx.ids.cx_x)).status_code == 200


def test_l_ancien_mot_de_passe_ne_permet_pas_de_lever_le_drapeau(ctx):
    patch(ctx, ctx.ids.cx_x, {"password": NOUVEAU}, ctx.ids.admin)
    assert changer(ctx, ctx.ids.cx_x, ACTUEL, AUTRE).status_code == 400      # l'ancien est invalide dès la réinitialisation
    assert drapeau(ctx, ctx.ids.cx_x) is True


def test_reprendre_le_mot_de_passe_temporaire_est_refuse(ctx):
    patch(ctx, ctx.ids.cx_x, {"password": NOUVEAU}, ctx.ids.admin)
    assert changer(ctx, ctx.ids.cx_x, NOUVEAU, NOUVEAU).status_code == 422
    assert drapeau(ctx, ctx.ids.cx_x) is True


def test_le_refus_attendu_n_est_pas_journalise_comme_acces_refuse(ctx):
    installer_journal_acces(ctx.client.app)
    patch(ctx, ctx.ids.cx_x, {"password": NOUVEAU}, ctx.ids.admin)
    for _ in range(6):                                       # au-delà du seuil d'alerte (5) : ni ligne, ni alerte
        assert ctx.client.get("/utilisateurs/", headers=ctx.H(ctx.ids.cx_x)).status_code == 403
    assert lignes(ctx, journal.ACCES_REFUSE, journal.REFUS_REPETES) == []
