"""
Préparation de vrais avis pour l'étiquetage humain : anonymisation, exclusion des avis de démonstration, échantillon,
comparaison des deux annotateurs. Aucune base : fonctions pures.
"""
from collections import Counter
from pathlib import Path

import pytest

from evaluation.analyse_avis import anonymisation as anon
from evaluation.analyse_avis import comparer_etiquetages as comp

RACINE_API = Path(__file__).resolve().parents[1]


# --------------------------------------------------------------------------- anonymisation

@pytest.mark.parametrize("texte", [
    "rappelez moi au 70 12 34 56 svp",
    "mon numero 70123456",
    "appelez le +226 70 12 34 56",
    "00226-70-12-34-56 merci",
    "joignable au 70.12.34.56",
])
def test_les_numeros_de_telephone_sont_masques(texte):
    resultat = anon.masquer(texte)
    assert "[TELEPHONE]" in resultat
    assert not any(c.isdigit() for c in resultat.replace("226", "")), resultat


def test_les_montants_et_durees_restent_lisibles():
    """Ce sont des informations utiles à l'étiquetage (préjudice, attente), pas des données personnelles."""
    texte = "débité de 50 000 F et 15000f, attente de 2h, depuis 3 jours"
    assert anon.masquer(texte) == texte


def test_email_masque():
    assert anon.masquer("écrivez à awa.kabore@gmail.com") == "écrivez à [EMAIL]"


def test_noms_connus_masques_sans_tenir_compte_des_accents_ni_de_la_casse():
    texte = "Merci à Awa KABORÉ et à monsieur Ouédraogo, Awa est top"
    resultat = anon.masquer(texte, ["Awa Kaboré", "Issouf Ouedraogo"])
    assert "Awa" not in resultat and "KABOR" not in resultat and "Ouédraogo" not in resultat
    assert resultat.count("[NOM]") >= 3


def test_nom_apres_civilite_ou_presentation_masque_meme_inconnu():
    assert anon.masquer("Je m'appelle Fatimata Zongo et M. Sawadogo m'a aidé") == \
        "Je m'appelle [NOM] et M. [NOM] m'a aidé"


def test_un_nom_court_ne_masque_pas_des_mots_ordinaires():
    assert anon.masquer("le service de la banque", ["De", "La"]) == "le service de la banque"


# --------------------------------------------------------------------------- avis de démonstration

def test_les_commentaires_des_scripts_de_demo_sont_reconnus():
    textes = anon.textes_de_demo(RACINE_API)
    assert anon.est_un_avis_de_demo("Bon accueil, personnel souriant et à l'écoute.", textes)
    assert anon.est_un_avis_de_demo("  BON ACCUEIL, personnel souriant et à l'écoute.  ", textes)  # casse, espaces
    assert not anon.est_un_avis_de_demo("le GAB a avalé ma carte hier soir à Tanghin", textes)


# --------------------------------------------------------------------------- échantillon

def _avis(note, i):
    return anon.AvisBrut(note=note, commentaire=f"avis {note}-{i}", secteur="telecom")


def test_echantillon_equilibre_par_note_et_reproductible():
    stock = [_avis(n, i) for n in range(1, 6) for i in range(30)]
    a = anon.echantillonner(stock, 50, graine=7)
    assert Counter(x.note for x in a) == {1: 10, 2: 10, 3: 10, 4: 10, 5: 10}
    assert a == anon.echantillonner(stock, 50, graine=7)


def test_note_rare_prise_en_entier_et_place_redistribuee():
    stock = [_avis(1, i) for i in range(3)] + [_avis(n, i) for n in (2, 3, 4, 5) for i in range(30)]
    a = anon.echantillonner(stock, 50, graine=1)
    assert len(a) == 50 and Counter(x.note for x in a)[1] == 3


def test_echantillon_plus_petit_si_peu_d_avis():
    assert len(anon.echantillonner([_avis(5, i) for i in range(4)], 50, graine=1)) == 4


# --------------------------------------------------------------------------- comparaison des deux annotateurs

@pytest.mark.parametrize("saisie,attendu", [
    ("Élevée", "elevee"), (" CRITIQUE ", "critique"), ("négatif", "negatif"), ("neg", "negatif"),
    ("pos", "positif"), ("Neutre", "neutre"), ("moy", "moyenne"),
])
def test_les_saisies_courantes_sont_comprises(saisie, attendu):
    assert comp.normaliser_etiquette(saisie) == attendu


def test_une_saisie_invalide_est_signalee():
    assert comp.normaliser_etiquette("grave") is None


def test_kappa_calcule_a_la_main():
    # Accord parfait → 1 ; accord égal au hasard → 0.
    assert comp.kappa_cohen(["a", "b", "a", "b"], ["a", "b", "a", "b"]) == pytest.approx(1.0)
    assert comp.kappa_cohen(["a", "a", "b", "b"], ["a", "b", "a", "b"]) == pytest.approx(0.0)
    # 8 accords sur 10, marges 50/50 et 70/30 : po=0.8, pe=0.5 → kappa=0.6
    a = ["x"] * 5 + ["y"] * 5
    b = ["x"] * 5 + ["y"] * 3 + ["x"] * 2
    assert comp.kappa_cohen(a, b) == pytest.approx((0.8 - 0.5) / 0.5)


def test_comparaison_complete(tmp_path):
    entete = "id;note;texte;sentiment;criticite;remarque\n"
    (tmp_path / "l.csv").write_text(entete + "R001;1;débité deux fois;négatif;critique;\n"
                                    "R002;5;merci;positif;faible;\n"
                                    "R003;2;attente;negatif;élevée;\n", encoding="utf-8-sig")
    (tmp_path / "r.csv").write_text(entete + "R001;1;débité deux fois;negatif;critique;\n"
                                    "R002;5;merci;positif;faible;\n"
                                    "R003;2;attente;negatif;critique;doute\n", encoding="utf-8-sig")
    resultat = comp.comparer(tmp_path / "l.csv", tmp_path / "r.csv", "Lionel", "Rasmata")
    assert resultat.invalides == []
    assert [d.id for d in resultat.desaccords] == ["R003"]
    assert len(resultat.consensus) == 2
    comp.ecrire_consensus(resultat.consensus, tmp_path / "consensus.csv", secteur="telecom")
    from evaluation.analyse_avis import evaluer
    jeu = evaluer.charger_jeu(tmp_path / "consensus.csv")  # directement mesurable par l'évaluateur
    assert [(a.id, a.criticite_attendue) for a in jeu] == [("R001", "critique"), ("R002", "faible")]


def test_feuilles_differentes_refusees(tmp_path):
    entete = "id;note;texte;sentiment;criticite;remarque\n"
    (tmp_path / "l.csv").write_text(entete + "R001;1;a;negatif;critique;\n", encoding="utf-8-sig")
    (tmp_path / "r.csv").write_text(entete + "R009;1;a;negatif;critique;\n", encoding="utf-8-sig")
    with pytest.raises(ValueError, match="mêmes avis"):
        comp.comparer(tmp_path / "l.csv", tmp_path / "r.csv", "Lionel", "Rasmata")
