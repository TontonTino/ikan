"""
Page « Rôles & permissions » (GET /system/permissions) : le texte doit dire ce que l'API fait vraiment (tâche 5).

Chaque test relie une phrase du texte à la règle réelle de la route concernée : la dépendance de rôle de sa fonction, lue par
FastAPI lui-même (get_dependant), et l'existence de la route dans le contrat OpenAPI. Si l'un change sans l'autre, le test échoue : le texte ne peut plus promettre un droit que l'API refuse, ni taire
un droit qu'elle accorde.

Les QR codes (CX Manager) et le seuil de l'Admin (organisations qu'il gère) sont couverts par leurs propres tests :
test_qr_codes_gestion_cx.py et test_seuil_admin_perimetre.py.
"""
from fastapi.dependencies.utils import get_dependant

from app.api import deps
from app.api.v1.endpoints import agences, alertes, feedbacks, issues, suggestions
from app.api.v1.endpoints.system import get_roles_permissions
from app.main import app

V1 = "/api/v1"


def droits(role: str) -> str:
    """Tous les droits d'un rôle, en un seul texte en minuscules."""
    entree = next(e for e in get_roles_permissions(None) if e["role"] == role)
    return " ".join(entree["droits"]).lower()


def route_existe(methode: str, chemin: str) -> bool:
    return methode.lower() in app.openapi()["paths"].get(chemin, {})


def dependances(fonction) -> set:  # type: ignore[no-untyped-def]
    """Toutes les dépendances (directes et imbriquées) de la fonction d'une route."""
    trouvees, a_visiter = set(), list(get_dependant(path="", call=fonction).dependencies)
    while a_visiter:
        d = a_visiter.pop()
        trouvees.add(d.call)
        a_visiter.extend(d.dependencies)
    return trouvees


def test_une_organisation_se_desactive_et_ne_se_supprime_pas():
    assert route_existe("PATCH", f"{V1}/organisations/{{org_id}}")
    assert not route_existe("DELETE", f"{V1}/organisations/{{org_id}}")
    texte = droits("admin")
    assert "supprim" not in texte
    assert "désactiver" in texte


def test_seul_le_cx_definit_une_action_et_le_responsable_termine_les_siennes():
    assert deps.get_cx_manager in dependances(issues.creer_action_corrective)
    assert deps.get_cx_or_agency_manager in dependances(issues.terminer_action_corrective)
    assert "actions à mener pour son agence" not in droits("agency_manager")
    assert "terminer les actions dont il est responsable" in droits("agency_manager")
    assert "définir les actions à mener" in droits("cx_manager")


def test_delai_et_verification_sont_des_droits_du_cx_et_sont_cites():
    assert deps.get_cx_manager in dependances(issues.modifier_delai_recurrence)
    assert deps.get_cx_manager in dependances(issues.verifier_issue)
    texte = droits("cx_manager")
    assert "délai de traitement" in texte and "vérifier" in texte


def test_le_seuil_d_alerte_est_cite_pour_l_admin_et_pour_le_cx():
    assert deps.get_cx_or_admin in dependances(alertes.update_seuil_alerte)
    assert "seuil d'alerte" in droits("admin")
    assert "seuil d'alerte" in droits("cx_manager")


def test_le_cx_met_a_jour_le_statut_des_suggestions():
    assert deps.get_cx_or_agency_manager in dependances(suggestions.update_suggestion_statut)
    assert "statut" in droits("cx_manager") and "suggestions" in droits("cx_manager")


def test_le_cx_traite_une_demande_de_rappel_en_repondant_au_client():
    assert deps.get_cx_or_agency_manager in dependances(feedbacks.envoyer_reponse_client)
    assert "réponse au client" in droits("cx_manager")


def test_l_admin_ne_gere_ni_les_agences_ni_leurs_qr_codes():
    texte = droits("admin")
    assert "ne gère pas directement les agences ni leurs qr codes" in texte
    assert "qr codes" in droits("cx_manager")


def test_l_export_des_statistiques_est_attribue_a_qui_a_le_bouton():
    """Aucune route d'export : l'Admin (vue structurelle) et le responsable d'agence téléchargent un fichier JSON depuis leur page
    Statistiques (StatsAdminView, StatsAgencyView) ; la page du CX Manager (StatsCXView) n'a pas d'export."""
    assert "export" not in droits("cx_manager")
    assert "export" in droits("admin") and "export" in droits("agency_manager")


def test_les_categories_d_avis_sont_citees():
    assert deps.get_current_active_user in dependances(agences.create_categorie)
    assert "catégories" in droits("cx_manager")
    assert "catégories" in droits("agency_manager")


def test_les_parametres_generaux_disent_lequel_est_applique():
    """Seule la durée de conservation est lue par le code (case de consentement et purge des coordonnées, parametres_systeme) :
    le texte ne peut plus dire que TOUS les paramètres sont « pas encore appliqués »."""
    from app.services import parametres_systeme, purge_coordonnees

    assert purge_coordonnees.retention_mois_affichee is parametres_systeme.retention_mois_affichee
    texte = droits("admin")
    assert "valeurs enregistrées, pas encore appliquées" not in texte
    assert "durée de conservation" in texte and "appliquée" in texte
