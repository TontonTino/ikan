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

## Étiqueter de VRAIS avis (deux annotateurs)

Le jeu ci-dessus a été rédigé et étiqueté par une seule source. Avant de modifier une règle, on le complète par de vrais
avis, étiquetés par **deux personnes qui ne se concertent pas**. Quatre étapes :

**1. Extraire les avis (sur le serveur, lecture seule).** Depuis `apps/api`, avec la configuration de `ikan-api` :

```bash
python scripts/extraire_avis_a_etiqueter.py --total 50
```

Le script ne modifie rien. Il écarte les avis créés par les scripts de démonstration et ceux de moins de 10 caractères,
tire 50 avis équilibrés par note, masque les téléphones, les e-mails et les noms connus, et écrit
`~/etiquetage-avis-AAAAMMJJ/etiquetage-lionel.csv` et `etiquetage-rasmata.csv` (identiques). **Relisez-les** : un nom
écrit seul et inconnu de la base (« merci à Awa ») n'est pas masqué automatiquement ; remplacez-le par `[NOM]`.

**2. Étiqueter, chacun de son côté.** Ouvrez votre feuille dans Excel ou LibreOffice. Pour chaque avis, remplissez :
- `sentiment` : `positif`, `neutre` ou `negatif` (accents et majuscules acceptés) ;
- `criticite` : `faible`, `moyenne`, `elevee` ou `critique`, selon le guide d'annotation ci-dessus ;
- `remarque` (facultatif) : un doute, un avis ambigu.

Ne regardez ni la feuille de l'autre ni ce qu'a décidé IKAN AI. Enregistrez au même format (CSV, séparateur `;`).

**3. Comparer.**

```bash
python -m evaluation.analyse_avis.comparer_etiquetages etiquetage-lionel.csv etiquetage-rasmata.csv
```

Le script affiche l'accord (kappa de Cohen : au-dessus de 0,6, l'étiquetage est fiable) et écrit `a-trancher.csv` : les
avis où vous divergez. Discutez-les ensemble, remplissez `final_sentiment` et `final_criticite`, puis :

```bash
python -m evaluation.analyse_avis.comparer_etiquetages etiquetage-lionel.csv etiquetage-rasmata.csv --arbitrages a-trancher.csv
```

Si vos désaccords révèlent un point flou du guide, précisez le guide : c'est le but de l'exercice.

**4. Mesurer IKAN AI sur ces avis.**

```bash
python -m evaluation.analyse_avis.evaluer --jeu consensus.csv
```

Ces fichiers contiennent de vrais textes de clients : ils restent dans l'équipe et ne sont jamais versés dans git (le
`.gitignore` les refuse).

**5. Consigner la mesure officielle (IA-08).** Quand le consensus porte sur **au moins 100 avis** :

```bash
python -m evaluation.analyse_avis.evaluer --jeu consensus.csv --source reels --consigner
```

Le script écrit `mesure_officielle.json` (date, nombre d'avis, exactitudes : des nombres seulement, aucun texte) ; versez CE
fichier dans le dépôt. L'API le lit (`GET /system/fiabilite-ia`) et le tableau de bord en tient compte.

## Cible de fiabilité (IA-08)

- **Cible fixée par la MOA (décembre 2026)** : au moins **75 %** de sentiments corrects, sur au moins **100 vrais avis** annotés.
- Tant que cette mesure n'est pas consignée, ou qu'elle est sous la cible, le ton détecté est marqué **« indicatif »** dans le
  tableau de bord (fiche d'un avis, répartition des tons). Le jeu inventé ci-dessus (89 % au 4 décembre 2026) ne suffit jamais :
  il a été écrit et étiqueté par une seule source.
- **Limites connues** : l'ironie (« merci pour l'attente de 2 h ») ; les emojis seuls (non interprétés) ; le mooré, le dioula et le
  fulfulde au-delà des quelques expressions du lexique ; les avis mitigés ; la criticité, qui dépend d'une définition encore à
  trancher par l'équipe (voir `RAPPORT.md`). Le mode d'analyse « hybride » (Paramètres système) relit les avis douteux avec un
  modèle de langage, mais cette évaluation mesure le moteur à règles seul.
