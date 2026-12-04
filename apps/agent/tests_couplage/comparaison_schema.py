"""
Comparaison entre les modèles en lecture seule de YAM (app/models/readonly.py) et le schéma RÉEL produit par les
migrations Alembic de l'API.

Pourquoi : YAM lit directement les tables de l'API via des modèles REDÉCLARÉS. Si l'API renomme, supprime ou retype
une colonne, YAM casse en production (erreur SQL, valeur d'enum inconnue, `None` inattendu) sans qu'aucun test ne le
voie, puisque les tests de YAM créent leurs tables À PARTIR de ces mêmes modèles.

Ce qui est vérifié, et pourquoi chaque règle protège une LECTURE :
  - table et colonne présentes : sinon le SELECT échoue ;
  - famille de type (UUID, texte, entier, réel, booléen, date, enum) : sinon la valeur lue n'a pas le type attendu ;
  - fuseau horaire des dates : mélanger dates « naïves » et « avec fuseau » fait planter les comparaisons Python ;
  - valeurs d'enum identiques : une valeur ajoutée côté API fait lever `LookupError` à SQLAlchemy dès qu'une ligne
    la contient ;
  - nullabilité : un modèle qui promet NOT NULL sur une colonne qui accepte NULL laisse le code croire à une valeur ;
  - clés étrangères déclarées : elles portent les jointures ; leur disparition signale un changement de structure.

Ce qui n'est délibérément PAS vérifié :
  - colonnes présentes en base mais absentes du modèle : YAM ne les lit pas, aucune casse possible ;
  - longueur des VARCHAR : PostgreSQL ne l'impose qu'en écriture, or YAM n'écrit jamais dans ces tables ;
  - index et contraintes d'unicité : sans effet sur la lecture.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import MetaData, inspect, types
from sqlalchemy.engine import Engine


@dataclass(frozen=True)
class ColonneReelle:
    famille: str
    nullable: bool
    avec_fuseau: bool | None = None          # dates uniquement
    valeurs_enum: frozenset[str] | None = None  # enums uniquement


@dataclass(frozen=True)
class TableReelle:
    colonnes: dict[str, ColonneReelle]
    cles_etrangeres: frozenset[tuple[str, str, str]] = field(default_factory=frozenset)  # (colonne, table, colonne)


@dataclass(frozen=True)
class Ecart:
    table: str
    colonne: str | None
    probleme: str

    def __str__(self) -> str:
        cible = f"{self.table}.{self.colonne}" if self.colonne else self.table
        return f"{cible} : {self.probleme}"


def famille_de_type(type_sql: types.TypeEngine) -> str:
    """Ramène un type SQLAlchemy (déclaré ou réfléchi) à une famille comparable."""
    # L'ordre compte : Enum hérite de String, Text aussi ; le test le plus spécifique passe d'abord.
    familles: tuple[tuple[type[types.TypeEngine], str], ...] = (
        (types.Enum, "enum"),
        (types.Uuid, "uuid"),
        (types.Boolean, "booleen"),
        (types.DateTime, "date"),
        (types.Integer, "entier"),
        (types.Float, "reel"),
        (types.Numeric, "decimal"),
        (types.String, "texte"),
    )
    for classe, famille in familles:
        if isinstance(type_sql, classe):
            return famille
    return type(type_sql).__name__.lower()


def _decrire(type_sql: types.TypeEngine, nullable: bool) -> ColonneReelle:
    famille = famille_de_type(type_sql)
    return ColonneReelle(
        famille=famille,
        nullable=nullable,
        avec_fuseau=bool(getattr(type_sql, "timezone", False)) if famille == "date" else None,
        valeurs_enum=frozenset(type_sql.enums) if isinstance(type_sql, types.Enum) else None,
    )


def lire_schema_reel(engine: Engine, tables: Iterable[str]) -> dict[str, TableReelle]:
    """Lit, dans la base, la structure des tables demandées (les absentes sont simplement omises)."""
    inspecteur = inspect(engine)
    existantes = set(inspecteur.get_table_names())
    schema: dict[str, TableReelle] = {}
    for nom in tables:
        if nom not in existantes:
            continue
        colonnes = {c["name"]: _decrire(c["type"], c["nullable"]) for c in inspecteur.get_columns(nom)}
        cles = frozenset(
            (col, fk["referred_table"], cible)
            for fk in inspecteur.get_foreign_keys(nom)
            for col, cible in zip(fk["constrained_columns"], fk["referred_columns"])
        )
        schema[nom] = TableReelle(colonnes=colonnes, cles_etrangeres=cles)
    return schema


def schema_depuis_metadata(metadata: MetaData) -> dict[str, TableReelle]:
    """Schéma « idéal » déduit des modèles eux-mêmes : point de départ des tests du comparateur."""
    return {
        table.name: TableReelle(
            colonnes={c.name: _decrire(c.type, bool(c.nullable)) for c in table.columns},
            cles_etrangeres=frozenset(
                (fk.parent.name, fk.column.table.name, fk.column.name) for fk in table.foreign_keys
            ),
        )
        for table in metadata.sorted_tables
    }


def comparer(metadata: MetaData, schema_reel: dict[str, TableReelle]) -> list[Ecart]:
    """Liste tous les écarts qui peuvent casser une lecture de YAM. Liste vide = modèles fidèles au schéma."""
    ecarts: list[Ecart] = []
    for table in metadata.sorted_tables:
        reelle = schema_reel.get(table.name)
        if reelle is None:
            ecarts.append(Ecart(table.name, None, "table absente du schéma de l'API"))
            continue
        for colonne in table.columns:
            ecarts.extend(_comparer_colonne(table.name, colonne.name, _decrire(colonne.type, bool(colonne.nullable)),
                                            reelle.colonnes.get(colonne.name)))
        for fk in table.foreign_keys:
            attendue = (fk.parent.name, fk.column.table.name, fk.column.name)
            if attendue not in reelle.cles_etrangeres:
                ecarts.append(Ecart(table.name, fk.parent.name,
                                    f"clé étrangère vers {attendue[1]}.{attendue[2]} absente du schéma de l'API"))
    return ecarts


def _comparer_colonne(table: str, nom: str, modele: ColonneReelle, reelle: ColonneReelle | None) -> list[Ecart]:
    if reelle is None:
        return [Ecart(table, nom, "colonne absente du schéma de l'API (renommée ou supprimée ?)")]
    ecarts: list[Ecart] = []
    if modele.famille != reelle.famille:
        ecarts.append(Ecart(table, nom, f"type {reelle.famille} dans l'API, {modele.famille} dans readonly.py"))
    if modele.famille == "date" and reelle.famille == "date" and modele.avec_fuseau != reelle.avec_fuseau:
        ecarts.append(Ecart(table, nom, f"fuseau horaire : API={reelle.avec_fuseau}, readonly.py={modele.avec_fuseau}"))
    if modele.valeurs_enum is not None and reelle.valeurs_enum is not None and modele.valeurs_enum != reelle.valeurs_enum:
        en_trop = sorted(reelle.valeurs_enum - modele.valeurs_enum)
        manquantes = sorted(modele.valeurs_enum - reelle.valeurs_enum)
        ecarts.append(Ecart(table, nom, f"valeurs d'enum différentes : inconnues de YAM={en_trop}, "
                                        f"absentes de l'API={manquantes}"))
    if not modele.nullable and reelle.nullable:
        ecarts.append(Ecart(table, nom, "NULL accepté par l'API mais readonly.py déclare NOT NULL"))
    return ecarts
