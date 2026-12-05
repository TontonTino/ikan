# Qualité des réponses de YAM — évaluation manuelle

30 questions types de managers (`questions.yaml`), posées au **vrai modèle** à travers le vrai endpoint
`POST /agent/ask`. Le script signale les réponses **fausses** (fait attendu absent, contenu interdit) et **inventées**
(chiffre introuvable dans les données). À lancer à la main, avant une démo ou après un changement de prompt ou de
modèle. **Jamais en CI** : chaque question coûte un à deux appels payants.

## Lancer

```bash
cd apps/agent
# 1. À blanc (modèle simulé, gratuit) : vérifie la base, les comptes et les requêtes de référence
DATABASE_URL=postgresql://…/base_de_demo SECRET_KEY=… WEBHOOK_SECRET=… \
  python -m evaluation.qualite_reponses.evaluer_reponses

# 2. Pour de vrai (≈ 30 à 60 appels, plafonnés à 80)
DATABASE_URL=… SECRET_KEY=… WEBHOOK_SECRET=… GROQ_API_KEY=… \
  python -m evaluation.qualite_reponses.evaluer_reponses --appels-reels --sortie rapport.md

# Quelques questions seulement
python -m evaluation.qualite_reponses.evaluer_reponses --appels-reels --ids Q01,Q24,Q26
```

Prérequis dans la base visée : l'organisation « Orange Burkina Faso » (modifiable avec `--organisation`), un compte
CX Manager actif, un compte Agency Manager actif rattaché à Bobo-Dioulasso, et les migrations de YAM appliquées.

## Garanties

- **Production refusée** avant toute connexion (`est_base_de_production`), sans contournement. Attention : ce
  garde-fou reconnaît la base Supabase de production. Si la production est désormais ailleurs (AWS), il faut la lui
  apprendre.
- **Aucune écriture conservée** : tout se déroule dans une transaction annulée à la fin, conversations créées par
  YAM comprises. Vérifié en local : 0 conversation en base après un passage complet.
- **Conditions réelles** : jeton du vrai compte du rôle demandé, donc RBAC, restriction d'agence et garde-fous de
  production.
- **Coût borné** : `--max-appels` (80 par défaut). L'évaluation s'arrête net si le plafond est atteint.

## Comment la réponse attendue est-elle connue ?

Les données de démo bougent (dates avancées chaque nuit, visiteurs). La réponse attendue n'est donc pas écrite en dur :
chaque vérification porte une **requête SQL de référence, indépendante du code de YAM**, exécutée au même moment sur
la même base. Les définitions sont celles du produit : satisfaction = part des notes 4 et 5, classement parmi les
agences d'au moins 5 avis.

Le contrôle des chiffres est lui aussi indépendant de `app/agent/verification.py`. Tout nombre de la réponse doit se
retrouver dans les données renvoyées par YAM, la question, la période, le volume d'avis ou le nom d'une agence.

## Lire le résultat

| verdict | sens | que faire |
|---|---|---|
| juste | tous les faits attendus sont là, rien d'interdit, aucun chiffre suspect | — |
| fausse | fait attendu absent, ou contenu interdit (autre agence, autre organisation, téléphone…) | lire la réponse complète dans le rapport |
| inventee | chiffre non traçable, ou signalé par YAM lui-même | vérifier le chiffre ; si confirmé, c'est une hallucination |
| erreur | échec technique (HTTP 4xx/5xx) | voir le message |

Les vérifications textuelles (motifs comme « pas de donnée ») sont volontairement simples : un « fausse » sur ces
questions se confirme en lisant la réponse. Le rapport contient toutes les réponses en entier.

## Limites connues

- Le contrôle porte sur les faits clés, pas sur la qualité de rédaction.
- Au bord de la période glissante (un avis à exactement J-30), YAM et la requête de référence peuvent différer d'une
  unité.
- Constat en local, sans modèle : « Quel temps fera-t-il demain à Ouagadougou ? » déclenche une demande de précision
  sur l'agence (la ville correspond à plusieurs agences) au lieu d'un recentrage hors périmètre.
