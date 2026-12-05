# Jeu d'évaluation de l'analyse des avis

Mesure du moteur à règles de `app/services/ai/` (sentiment lexical + criticité) sur des avis réalistes.
Le jeu sert d'**étalon** : avant de modifier une règle, on mesure ; après, on remesure.

```bash
cd apps/api
python -m evaluation.analyse_avis.evaluer              # rapport complet (Markdown)
python -m evaluation.analyse_avis.evaluer --erreurs 0  # métriques seules
python -m pytest -q tests/test_evaluation_analyse_avis.py  # intégrité du jeu (exécuté en CI)
```

## Contenu de `jeu_evaluation.csv`

204 avis **inventés**, sans aucune donnée réelle, écrits comme on écrit au Burkina : fautes, abréviations SMS (`tjrs`,
`pk`, `c`, `mrc`), expressions locales (« c'est gâté », « ils nous fatiguent », « y a pas son deux »), mots mooré et
dioula (« barka », « a ni ce », « laafi »). Télécom (150), banque (36), restauration (18).

| colonne | sens |
|---|---|
| `note` | note donnée par le client (1 à 5) |
| `sentiment_attendu` | sentiment exprimé **par le texte** (pas par la note) |
| `criticite_attendue` | urgence d'action pour un manager (guide ci-dessous) |
| `difficultes` | F fautes, A abréviations, N négation, I ironie, L expression/langue locale, D discordance note/texte, M mitigé, P préjudice, U urgence, C très court |

Le jeu est volontairement **plus difficile** que le trafic réel : ironie, discordances et fautes y sont surreprésentées.
Les chiffres mesurent la robustesse, pas la précision moyenne qu'on observerait en production.

## Guide d'annotation (rédigé AVANT d'étiqueter, sans regarder le moteur)

**Sentiment** : ce que dit le texte, note ignorée.
- *positif* : satisfaction, remerciement, compliment ;
- *négatif* : plainte, reproche, ironie moqueuse ;
- *neutre* : factuel, suggestion, ou mitigé équilibré (« gentil mais lent »).

**Criticité** : que doit faire un manager, et quand ?
- *critique* : préjudice concret **en cours** (argent débité ou perdu, fraude, vol, danger, santé), ou blocage qui dure
  et empêche le client d'agir. Action le jour même.
- *élevée* : vraie réclamation sans préjudice matériel (panne, attente excessive, impolitesse, refus), ou discordance
  (bonne note, texte de plainte). Action sous 48 h.
- *moyenne* : avis mitigé, gêne mineure, suggestion qui signale un manque.
- *faible* : client satisfait, ou problème déjà résolu à sa satisfaction. Rien à faire.

## Limites à connaître

- **Étiquetage par une seule source** : les textes ET les étiquettes ont été rédigés par Claude en suivant ce guide,
  et non par un humain. Aucune mesure d'accord entre annotateurs. Avant toute décision, faire réétiqueter un
  échantillon d'au moins 50 avis par deux membres de l'équipe, de façon indépendante, et comparer.
- **Pas de vrais avis** : à compléter par un échantillon de vrais avis, anonymisés, quand l'accord des clients le
  permettra.
- **La criticité dépend d'une définition** : l'exactitude mesure l'accord avec CE guide. Si l'équipe retient une autre
  définition (par exemple « note basse + texte négatif = critique »), il faut corriger les étiquettes, pas le moteur.
