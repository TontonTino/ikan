"""
Garde-fou commun à TOUS les tests de YAM (tests/ et tests_unit/) : aucun appel réseau sortant via `requests`.

Pourquoi : un test qui oublie la fixture `fake_llm` appelait réellement Groq (appel payant, résultat non
reproductible, et clé exposée à un service tiers si elle est présente dans l'environnement). Les tests doivent
remplacer EXPLICITEMENT le fournisseur (fixture `fake_llm`, ou `monkeypatch` sur `llm_provider.requests.post` pour
tester le provider lui-même) ; tout ce qui passe encore par `requests.Session.request` est bloqué ici.

Pourquoi un échec en fin de test et pas seulement une exception : le code applicatif rattrape volontairement les
erreurs réseau pour basculer en mode dégradé. Une simple exception serait donc avalée et le test passerait en vert
sans rien signaler. Chaque tentative est enregistrée, et le test échoue avec la liste des URL visées.
"""
from __future__ import annotations

from collections.abc import Iterator

import pytest
import requests


class AppelReseauInterditEnTest(RuntimeError):
    """Un test a tenté un appel HTTP réel. Ce n'est délibérément PAS une `requests.RequestException`."""


@pytest.fixture(autouse=True)
def _bloquer_appels_reseau(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    tentatives: list[str] = []

    def _refuser(self: requests.Session, method: str, url: str, *args: object, **kwargs: object) -> None:
        tentatives.append(f"{method} {url}")
        raise AppelReseauInterditEnTest(
            f"Appel réseau réel interdit en test : {method} {url}. Utilisez la fixture fake_llm ou un monkeypatch."
        )

    monkeypatch.setattr(requests.Session, "request", _refuser)
    yield tentatives
    if tentatives:
        pytest.fail("Appel(s) réseau réel(s) tenté(s) pendant le test : " + ", ".join(tentatives), pytrace=False)
