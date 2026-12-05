"""
Le comparateur readonly.py ↔ schéma de l'API détecte chaque type d'écart qui casserait une lecture de YAM.
Aucune base : le « schéma réel » est construit à partir des modèles puis altéré à la main.

  python -m pytest tests_unit/test_comparaison_schema.py
"""
import os
from dataclasses import replace

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@127.0.0.1:1/ikanai_test_unit")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-comparaison-schema-0123456789")
os.environ.setdefault("WEBHOOK_SECRET", "test-webhook-secret-comparaison-schema")

import pytest

from app.models.readonly import ReadOnlyBase
from tests_couplage.comparaison_schema import TableReelle, comparer, schema_depuis_metadata


def _schema_modifie(table: str, transformation) -> dict[str, TableReelle]:
    schema = schema_depuis_metadata(ReadOnlyBase.metadata)
    schema[table] = transformation(schema[table])
    return schema


def _avec_colonne(table: TableReelle, nom: str, **changements) -> TableReelle:
    colonnes = dict(table.colonnes)
    colonnes[nom] = replace(colonnes[nom], **changements)
    return replace(table, colonnes=colonnes)


def test_modeles_identiques_aucun_ecart():
    assert comparer(ReadOnlyBase.metadata, schema_depuis_metadata(ReadOnlyBase.metadata)) == []


def test_colonne_renommee_dans_l_api_est_detectee():
    def renommer(t: TableReelle) -> TableReelle:
        colonnes = dict(t.colonnes)
        colonnes["commentaire_client"] = colonnes.pop("commentaire")
        return replace(t, colonnes=colonnes)

    ecarts = comparer(ReadOnlyBase.metadata, _schema_modifie("feedbacks", renommer))
    assert [str(e) for e in ecarts] == ["feedbacks.commentaire : colonne absente du schéma de l'API (renommée ou supprimée ?)"]


def test_table_supprimee_est_detectee():
    schema = schema_depuis_metadata(ReadOnlyBase.metadata)
    del schema["demandes_contact"]
    assert [str(e) for e in comparer(ReadOnlyBase.metadata, schema)] == [
        "demandes_contact : table absente du schéma de l'API"
    ]


def test_type_change_est_detecte():
    ecarts = comparer(ReadOnlyBase.metadata, _schema_modifie("feedbacks", lambda t: _avec_colonne(t, "note", famille="reel")))
    assert len(ecarts) == 1 and "type reel dans l'API, entier dans readonly.py" in str(ecarts[0])


def test_valeur_d_enum_ajoutee_dans_l_api_est_detectee():
    """Cas le plus sournois : SQLAlchemy lève LookupError à la PREMIÈRE ligne qui porte la nouvelle valeur."""
    nouvelles = frozenset({"FAIBLE", "MOYENNE", "ELEVEE", "CRITIQUE", "BLOQUANTE"})
    ecarts = comparer(ReadOnlyBase.metadata,
                      _schema_modifie("analyses_ia", lambda t: _avec_colonne(t, "criticite", valeurs_enum=nouvelles)))
    assert len(ecarts) == 1 and "inconnues de YAM=['BLOQUANTE']" in str(ecarts[0])


def test_fuseau_horaire_retire_est_detecte():
    ecarts = comparer(ReadOnlyBase.metadata,
                      _schema_modifie("feedbacks", lambda t: _avec_colonne(t, "date_soumission", avec_fuseau=False)))
    assert len(ecarts) == 1 and "fuseau horaire" in str(ecarts[0])


def test_colonne_devenue_nullable_dans_l_api_est_detectee():
    ecarts = comparer(ReadOnlyBase.metadata, _schema_modifie("feedbacks", lambda t: _avec_colonne(t, "note", nullable=True)))
    assert [e.colonne for e in ecarts] == ["note"] and "NOT NULL" in ecarts[0].probleme


def test_colonne_nullable_dans_readonly_mais_not_null_dans_l_api_est_toleree():
    """Plus strict côté base que côté modèle : aucune lecture ne peut casser."""
    assert comparer(ReadOnlyBase.metadata,
                    _schema_modifie("feedbacks", lambda t: _avec_colonne(t, "commentaire", nullable=False))) == []


def test_colonne_en_plus_dans_l_api_est_toleree():
    def ajouter(t: TableReelle) -> TableReelle:
        colonnes = dict(t.colonnes)
        colonnes["nouvelle_colonne_api"] = replace(colonnes["note"], nullable=False)
        return replace(t, colonnes=colonnes)

    assert comparer(ReadOnlyBase.metadata, _schema_modifie("feedbacks", ajouter)) == []


def test_cle_etrangere_supprimee_est_detectee():
    ecarts = comparer(ReadOnlyBase.metadata,
                      _schema_modifie("feedbacks", lambda t: replace(t, cles_etrangeres=frozenset())))
    assert [str(e) for e in ecarts] == ["feedbacks.qr_code_id : clé étrangère vers qr_codes.id absente du schéma de l'API"]


@pytest.mark.parametrize("table", sorted(ReadOnlyBase.metadata.tables))
def test_chaque_table_lue_par_yam_est_couverte(table):
    """Toute table ajoutée plus tard dans readonly.py est automatiquement comparée."""
    schema = schema_depuis_metadata(ReadOnlyBase.metadata)
    del schema[table]
    assert any(e.table == table and e.colonne is None for e in comparer(ReadOnlyBase.metadata, schema))
