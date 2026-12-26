# apps/api — IKAN AI (backend FastAPI)

## Dépendances

Deux fichiers, deux rôles :

| Fichier | Rôle | Modifié à la main ? |
|---|---|---|
| `requirements.in` | les dépendances **directes** de l'API, avec une borne basse et un commentaire | **oui**, c'est le seul |
| `requirements.txt` | toutes les versions **figées** (`==`), dépendances indirectes comprises, pour Linux et Windows | **non**, il est généré |

La CI, Render et le serveur EC2 installent `requirements.txt` : tous utilisent ainsi exactement les versions testées.
Le test `tests/test_dependances_figees.py` refuse une version non figée, ou une dépendance de `requirements.in` absente de
`requirements.txt`.

Les commandes ci-dessous utilisent [uv](https://docs.astral.sh/uv/) (`pip install uv`), uniquement pour générer le fichier ;
l'installation reste un simple `pip install -r requirements.txt`.

```bash
# Ajouter ou retirer une dépendance : modifier requirements.in, puis régénérer
uv pip compile requirements.in --universal --python-version 3.11 -o requirements.txt

# Mettre à jour UNE bibliothèque (les autres restent figées)
uv pip compile requirements.in --universal --python-version 3.11 -o requirements.txt --upgrade-package fastapi

# Tout mettre à jour (à faire dans une PR dédiée, suite de tests complète à l'appui)
uv pip compile requirements.in --universal --python-version 3.11 -o requirements.txt --upgrade

# Rechercher les vulnérabilités connues
pip install pip-audit && pip-audit -r requirements.txt
```

`--universal` écrit les marqueurs de plateforme (ex. `uvloop ; sys_platform != 'win32'`) : le même fichier s'installe sur le
serveur Linux et sur un poste Windows.

## Journaux

Une seule configuration, `app/core/journaux.py`, appelée au chargement de `app/main.py` : tous les journaux (API, uvicorn,
APScheduler) sortent au même format, sur la sortie standard (en production : systemd → journald → rsyslog → CloudWatch).

| Variable | Valeurs | Par défaut |
|---|---|---|
| `LOG_FORMAT` | `json` (une ligne JSON par événement) ou `texte` (lisible) | `json` en production, `texte` ailleurs |
| `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` | `INFO` |

Dans le code : `journal = logging.getLogger(__name__)` puis `journal.info("Tâche « %s » planifiée", identifiant)` (arguments
séparés, jamais de f-string) ; `journal.exception(...)` dans un `except` pour garder la trace. Jamais de `print` dans
l'application (les scripts en ligne de commande, eux, s'adressent à une personne et peuvent afficher).

Chaque requête reçoit un identifiant (`X-Request-ID`, repris de l'appelant s'il est sûr), renvoyé dans la réponse et présent
dans chaque ligne journalisée pendant la requête : avec la valeur lue dans le navigateur, on retrouve toutes les lignes
correspondantes (requêtes Logs Insights : `docs/exploitation/surveillance.md`). E-mails et téléphones sont masqués dans
chaque ligne, traces d'erreur comprises.

## Purge des coordonnées

Le formulaire promet au client que son numéro « sera conservé N mois ». À l'échéance, `app/services/purge_coordonnees.py`
efface le nom, le téléphone et l'e-mail de la demande de contact (la demande et l'avis restent ; `coordonnees_effacees_le` date
l'effacement). Chaque nuit à 2 h (UTC), en mode `PURGE_MODE` : `simulation` par défaut (compte, ne modifie rien), `reelle` pour
effacer. À la demande : `python scripts/purger_coordonnees.py` (simulation) ou `--executer`. Règles et activation :
`docs/exploitation/purge-coordonnees.md`.

## Tests

```
pytest
```

Par défaut, les tests utilisent **SQLite en mémoire** : rapide, rien à installer.

### Tests sur PostgreSQL (comme en production)

La production tourne sur PostgreSQL, et SQLite laisse passer ce que PostgreSQL refuse : clés étrangères non vérifiées par
défaut, longueurs de texte ignorées, dates sans fuseau, types énumérés absents. La **même suite** s'exécute donc aussi sur
PostgreSQL ; il suffit de définir `TEST_DATABASE_URL` :

```bash
# 1. Un PostgreSQL jetable (Docker), sur un port qui ne gêne pas une base de développement
docker run --rm -d --name ikan-pg-test -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=ikanai_test -p 55432:5432 postgres:16

# 2. La suite complète sur PostgreSQL (Linux / macOS)
TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:55432/ikanai_test pytest
#    … ou sous Windows (PowerShell)
$env:TEST_DATABASE_URL = "postgresql://postgres:postgres@127.0.0.1:55432/ikanai_test"; pytest

# 3. Arrêter (le conteneur et ses données disparaissent)
docker stop ikan-pg-test
```

Comment c'est isolé (`tests/base_de_test.py`) :

- chaque test qui crée une base obtient un **schéma PostgreSQL neuf** (`test_<aléa>`), avec toutes les tables de l'API, et ce
  schéma est **supprimé à la fin du test** ; les tests ne se voient pas entre eux ;
- les tests `*_postgres.py` (migrations Alembic, contraintes propres à PostgreSQL) travaillent dans le schéma `public` de la
  même base, ou dans une base dédiée qu'ils créent et suppriment ;
- garde-fous : `TEST_DATABASE_URL` doit être **locale** (localhost / 127.0.0.1) et ne jamais viser la production (SD-02) ;
- un schéma `test_…` laissé par une exécution interrompue est supprimé au lancement suivant.

Écrire un test qui a besoin d'une base :

- créer le moteur avec `creer_moteur_de_test()` (jamais `create_engine("sqlite…")` directement) ;
- `activer_cles_etrangeres(moteur)` si le test s'appuie sur les clés étrangères (nécessaire sur SQLite, sans effet sur
  PostgreSQL, qui les vérifie toujours) ;
- des données **valides** : toute référence doit viser une ligne qui existe (`tests/fabriques.py`, ex. `responsable_cx(db, org)`
  pour l'auteur d'une escalade). Le forfait « Gratuit », valeur par défaut d'une organisation, est présent dans toute base de
  test, comme en production ;
- `@sqlite_seulement("raison")` uniquement pour un test qui porte sur SQLite lui-même ; jamais pour masquer un échec.

Limite à connaître : les bases de test sont créées depuis les **modèles** (`create_all`), pas depuis les migrations. Les objets
créés uniquement par une migration (déclencheurs, fonctions SQL) n'y sont pas ; ils sont vérifiés par les tests `*_postgres.py`,
qui appliquent les vraies migrations, et `test_schema_migrations_sync.py` contrôle que modèles et migrations restent alignés.

En CI, deux jobs exécutent la suite : **API (pytest)** sur SQLite et **API (pytest, PostgreSQL)** sur un service PostgreSQL.

### Vérifier la synchronisation modèles SQLAlchemy <-> migrations Alembic

`tests/test_schema_migrations_sync.py` compare le schéma déclaré par les modèles
(`Base.metadata`) à celui obtenu après un `alembic upgrade head` complet sur une base
**jetable** (jamais celle de `.env`) : un écart signale un modèle modifié sans migration
correspondante (ou l'inverse).

Sans base Postgres jetable, ce test est **skipped** (voir `test_migrations_head_correspondent_aux_modeles_postgres`)
et seule une limite connue est vérifiée sur SQLite (`test_migrations_head_sqlite_limite_connue`) :
plusieurs migrations historiques (ex. `002_organisation_fields`) exécutent du SQL brut
spécifique à PostgreSQL (`ALTER COLUMN ... SET NOT NULL`), que SQLite ne supporte pas — la
relecture complète de l'historique échoue donc sur SQLite, indépendamment de tout écart réel.

Pour lancer le VRAI test avec un Postgres jetable (Docker) :

```bash
docker run --rm -d --name ikan-schema-check -e POSTGRES_PASSWORD=test -p 5433:5432 postgres:16-alpine
TEST_DATABASE_URL=postgresql://postgres:test@localhost:5433/postgres pytest tests/test_schema_migrations_sync.py -v
docker stop ikan-schema-check
```

## Créer le premier administrateur (toutes bases, y compris la production)

```bash
python scripts/creer_admin.py --email votre.adresse@exemple.org            # première fois
python scripts/creer_admin.py --email autre.admin@exemple.org --ajouter      # un administrateur existe déjà
```

Le mot de passe est demandé **deux fois, sans affichage** (terminal interactif obligatoire) ; il n'est jamais accepté en argument ni en variable d'environnement. Choisissez un mot de passe fort (12 caractères ou plus), unique, et ne l'écrivez pas dans le dépôt.
La commande refuse si l'e-mail existe déjà (sans modifier ce compte), si un administrateur existe déjà (sauf `--ajouter`) ou si le mot de passe ne respecte pas la règle. Elle écrit dans une seule transaction l'administrateur et, s'il n'en existe pas, l'organisation technique « Plateforme IKAN AI » à laquelle un compte doit être rattaché ; elle ne supprime et ne modifie rien d'autre, n'affiche jamais le mot de passe ni son hachage, et ne dépend pas de `APP_ENV`. Elle ne s'exécute jamais au démarrage de l'API.

## Base de développement (SD-02) : la production ne sert jamais en local

Les fichiers `.env` de ce poste (`apps/api/.env`, `apps/agent/.env`) ne doivent **jamais** contenir l'adresse de la base de production.
Un `.env` local qui pointe vers la production transforme chaque seed, chaque migration, chaque test mal réglé et chaque démarrage en
écriture sur les données réelles des clients. Création d'une base de développement :

1. Dans Supabase, créez un projet **séparé** nommé `ikanai-dev` (même région, offre gratuite suffisante). Ne partagez ni son mot de passe ni ses clés avec la production.
2. Récupérez l'adresse : *Project Settings → Database → Connection string → Session pooler* (port **5432**, pas 6543 : le mode transaction ne convient pas à Alembic ni aux outils comme `pg_dump`). Collez-la dans `DATABASE_URL` de `apps/api/.env` **et** de `apps/agent/.env` (l'agent lit la même instance que l'API).
3. Créez le schéma, une seule fois puis après chaque nouvelle migration : `cd apps/api && alembic upgrade head` (l'agent a la sienne : `cd apps/agent && alembic upgrade head`).
4. Si vous voulez des données fictives : `python seed.py` (base vide uniquement, voir plus bas).
5. Stripe : la clé locale est **toujours** `sk_test_...` (voir `.env.example`). Les clés réelles de la production (`sk_live_...`, base de production, secrets) n'existent que dans les variables d'environnement de Render (`render.yaml`), jamais sur un poste.

**Garde automatique.** `app/core/garde_production.py` contient la liste des identifiants de projet Supabase de production (publics : ce ne sont pas des secrets).
Dès que `DATABASE_URL` contient l'un d'eux, ces opérations s'arrêtent avec un message clair (sans afficher l'adresse ni le mot de passe), **avant** toute connexion :
tous les seeds et scripts de démonstration (`seed.py`, `scripts/seed_*.py`, `scripts/clear_demo_veille_urls.py`), `alembic upgrade`, le démarrage de l'API et celui de l'agent YAM, et la session de tests (qui refuse aussi toute connexion vers cette adresse).
Les tests de l'API tournent sur SQLite en mémoire : ils n'ont besoin d'aucune adresse.

- **Secrets locaux ≠ secrets de production.** `SECRET_KEY` (signature des jetons), `WEBHOOK_SECRET` (API → agent), `SSR_FORWARD_SECRET` (si vous l'utilisez) et les clés Stripe/Groq/WhatsApp/SMTP d'un `.env` local doivent être **différents** de ceux de Render : sinon un jeton de connexion fabriqué sur votre poste serait accepté par la production. Générez-les avec `python -c "import secrets; print(secrets.token_urlsafe(48))"` (au moins 32 caractères). La garde ne peut pas détecter une réutilisation (elle ne connaît pas la valeur de production et ne doit jamais la contenir) : **vérifiez-le vous-même dans le tableau de bord Render**. `SECRET_KEY` doit être identique dans `apps/api/.env` et `apps/agent/.env` (l'agent vérifie les jetons émis par l'API). Pour les envois réels : laissez `WHATSAPP_ACCESS_TOKEN` et `WHATSAPP_PHONE_NUMBER_ID` vides en local (l'agent ne peut alors rien envoyer), n'activez `MAIL_*` qu'avec un compte de test, gardez `sk_test_` pour Stripe.
- **Production (Render)** : avec `APP_ENV=production`, le démarrage et Alembic ne sont **jamais** bloqués (un test le prouve).
- **`scripts/creer_admin.py`** reste utilisable contre la production (c'est son but) : il n'est pas bloqué mais affiche un avertissement très visible, et garde ses propres garde-fous (terminal interactif, mot de passe jamais en argument, refus si un administrateur existe déjà sans `--ajouter`).
- **Intervention volontaire en production** (rare, à vos risques) : posez `IKAN_AUTORISER_PRODUCTION=oui` dans le terminal, pour une seule commande (`$env:IKAN_AUTORISER_PRODUCTION="oui"; python ...` sous PowerShell). La valeur exacte `oui` est exigée (`1`, `true`… ne suffisent pas). **Ne la mettez jamais dans un `.env`** (elle n'y a d'ailleurs aucun effet) ni dans la configuration de Render.
- Une nouvelle base de production ? Ajoutez son identifiant de projet à `IDENTIFIANTS_PROJETS_PRODUCTION` dans `app/core/garde_production.py` **et** dans `apps/agent/app/config/garde_production.py` (un test vérifie que les deux fichiers restent identiques).

## Données de démonstration (développement local uniquement)

Le démarrage de l'API **ne charge jamais de données** : il ne crée ni ne supprime d'utilisateurs, d'agences ni d'organisations.
Pour une base locale jetable, après `alembic upgrade head` :

```bash
python seed.py                          # base vide
python seed.py --confirmer-ecrasement   # base locale DÉJÀ remplie : efface d'abord ses données
```

Garde-fous : le seed refuse de s'exécuter si `APP_ENV` n'est pas `development` (donc en production, quel que soit le paramètre), et refuse si la
base contient déjà des utilisateurs, des agences ou des organisations sans `--confirmer-ecrasement`. Les comptes de démonstration utilisent le
mot de passe défini dans `seed.py` (jamais affiché) ; ne les créez jamais sur une base réelle.

## Synthèse hebdomadaire par e-mail (IA-07)

- Tâche planifiée `syntheses_hebdo` : chaque lundi à 7 h (UTC, heure de Ouagadougou), nouvel essai à 10 h pour les envois échoués.
- Chef d'agence : la synthèse de son agence ; CX Manager : celle du réseau (une ligne par agence, les moins satisfaites d'abord).
  Comptes actifs dont `utilisateurs.synthese_hebdo_active` est vrai (désactivable dans Paramètres, `PATCH /auth/me`).
- Contenu : avis reçus, satisfaction (part des notes 4 et 5) et évolution, thèmes, points d'attention. **Aucun texte de client.**
- Jamais deux envois : `syntheses_hebdo_envois` (unique par destinataire et semaine), réservée avant l'envoi, supprimée en cas
  d'échec. Code : `app/services/synthese_hebdo.py`. Nécessite l'envoi d'e-mails configuré (`SMTP_*`).

## Facturation manuelle (pilote)

Stripe n'encaisse pas pour une entreprise établie au Burkina Faso : pendant le pilote, l'équipe IKAN AI facture elle-même
(Orange Money, Moov Money, virement…). Le code Stripe reste en place, inactif sans `STRIPE_SECRET_KEY`.

- **Client (CX Manager)** : `POST /organisations/moi/demande-forfait` (starter, pro, entreprise ; message facultatif) prévient par
  e-mail l'administrateur de l'organisation (à défaut, tous les administrateurs). Une demande par heure. `GET /organisations/moi/utilisation`
  indique `forfait_paye_jusqu_au` et `paiement_en_ligne` (faux : le menu propose « Demander » au lieu de « Payer »).
- **Administrateur** : `POST /organisations/{id}/paiements` enregistre un paiement reçu (montant en FCFA, moyen, référence, période
  d'un an au plus) ; il active le forfait payé (changements_plan, source `paiement_manuel`) et prolonge `forfait_paye_jusqu_au`
  sans jamais la raccourcir. `GET /organisations/{id}/paiements` : l'historique. Écran : Administration, Facturation.
- **Tâche planifiée `echeances_forfaits`** (tous les jours à 5 h UTC) : rappels par e-mail à J-15 et J-3 (CX Managers et
  administrateur), puis retour au forfait Gratuit 7 jours après la fin (source `echeance`, acteur « systeme »). Aucune donnée
  supprimée. Sans échéance (NULL : partenariat, forfait attribué à la main) ou abonnement Stripe actif : jamais touchée.
- Code : `app/services/facturation_manuelle.py`. Journal d'audit : `facturation.paiement_enregistre`, `facturation.demande_forfait`.

## Fiabilité de l'analyse (IA-08)

`GET /system/fiabilite-ia` (tout compte connecté) renvoie le statut d'affichage du ton détecté : « fiable » seulement si une mesure
officielle sur au moins 100 vrais avis annotés atteint 75 % ; sinon « indicatif », avec la raison. Voir
`evaluation/analyse_avis/README.md` (étape 5) et `app/services/ai/fiabilite.py`.

## Reprise automatique de l'analyse d'un avis (IA-01)

L'analyse (moteur de sentiment local) est lancée à l'enregistrement de l'avis ; si elle échoue, l'avis reste enregistré et visible, sans erreur côté client.
Un job planifié (`app/services/ai/reprise_analyse.py`, toutes les 5 minutes, même scheduler que les jobs quotidiens) reprend les avis sans analyse :
délai croissant (5, 10, 20, 40, 80 minutes après chaque échec), plafond de 5 reprises, organisations désactivées ignorées, une seule requête de
sélection par exécution. Les échecs sont comptés dans `historique_feedbacks` (type `analyse_reprise_echec`, masqué du fil d'un avis et de l'activité
d'agence) : aucune migration. Après le plafond, l'avis garde sa note et son texte et le dashboard affiche « Analyse indisponible ». Chaque abandon
écrit une ligne JSON dans le journal `ikan.analyse_ia` (identifiants seulement : ni texte d'avis, ni contact).
Limite : le scheduler tourne dans le processus de l'API ; sur un plan Render gratuit qui s'endort, les reprises reprennent au réveil.

## Schéma de la base : migrer PUIS démarrer (SD-03)

Le démarrage de l'API **ne modifie jamais la structure de la base** (aucun `ALTER`, `CREATE`, `DROP` ni `create_all()`, dans aucun
environnement). Le schéma ne vient que d'Alembic, toujours lancé **avant** l'API :

```bash
alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT   # équivalent manuel ; en production, migrations par scripts/deployer-ec2.sh
```

Le `&&` empêche l'API de démarrer si la migration échoue : Render garde alors l'ancienne version en ligne. En local, lancez
`alembic upgrade head` une fois sur une base neuve (ou après chaque nouvelle migration), puis `uvicorn`. Une migration doit être additive
et idempotente (`IF NOT EXISTS`), avec `SET LOCAL lock_timeout = '5s'` quand elle prend un verrou.

## Variables d'environnement liées au schéma de la base

- `APP_ENV` (`development` par défaut ; déjà utilisée pour `COOKIE_SECURE` dans `auth.py`,
  réglée à `production` sur le serveur de production — voir `/etc/ikan/api.env` et `deploy/systemd/ikan-api.service`) contrôle aussi si `app/db/session.py` refuse de démarrer lorsque `DATABASE_URL`
  pointe vers un hôte Supabase connu (`*.supabase.co` ou `*.pooler.supabase.com`) alors que
  `APP_ENV != "development"` — ces hôtes sont une base de développement partagée, jamais
  la production.

## Journal d'audit (AD-08, SD-13, AD-03)

Table `journal_audit` (migration `033_journal_audit`), en **ajout seul** : un déclencheur PostgreSQL refuse UPDATE, DELETE et TRUNCATE
(un déclencheur équivalent existe pour SQLite). Aucune clé étrangère : chaque ligne garde un instantané (e-mail de l'acteur, libellé de la
cible) qui survit à la suppression du compte ou de l'agence. Adresse IP tronquée (/24 en IPv4, /48 en IPv6). Aucune donnée sensible :
jamais de mot de passe, de hachage, de jeton, de contact client (téléphone, e-mail) ni de texte d'avis.

- Un seul point d'écriture : `app/services/journal_audit.py` (`journaliser`, dans la MÊME transaction que l'action ; `journaliser_independant`
  pour un refus ou une connexion échouée, écrit à part et sans jamais faire échouer la réponse).
- Lecture : `GET /api/v1/admin/journal` (administrateur uniquement), filtres période / acteur / action / organisation / résultat,
  pagination (200 lignes maximum par page), en-tête `X-Total-Count`. Aucune route d'écriture. Écran : « Journal d'audit » (menu administrateur).
- Connexions échouées : une ligne par (adresse tronquée, e-mail) et par fenêtre de 15 minutes ; l'e-mail saisi n'est conservé que s'il
  correspond à un compte existant, sinon « compte inconnu ».
- **Conservation** : aucune purge automatique. Conserver au moins 12 mois. Une purge future (SD-06) passera par une migration dédiée qui
  autorise le DELETE seulement quand `SET LOCAL ikan.purge_journal = 'on'` ; UPDATE et TRUNCATE restent toujours refusés.
- **Déploiement** : `alembic upgrade head` (déjà dans la commande de démarrage Render) crée la table AVANT le démarrage du nouveau code.

## Paramètres système (AD-05)

`PATCH /api/v1/system/settings` (administrateur seul) valide strictement chaque paramètre ; hors bornes, type invalide, `null` ou clé
inconnue : 422 en français, sans répéter la valeur saisie. La mise à jour est partielle (seuls les champs envoyés changent). Les bornes
sont définies une seule fois dans `app/services/parametres_systeme.py` et renvoyées par `GET /system/settings` (champ `bornes`) pour l'écran.

| Paramètre | Borne | Lu par le code ? |
|---|---|---|
| `retention_mois` | entier de 1 à 120 mois (24 par défaut) | Oui : durée affichée au client dans la case de consentement (`/qr-codes/{code}/validate`, enregistrée avec la demande de recontact) et échéance de la purge des coordonnées (voir « Purge des coordonnées » ; mode simulation par défaut, `PURGE_MODE`). |
| `nom_application` | texte de 1 à 255 caractères | Non (aucun export ni e-mail ne le reprend) |
| `seuil_alerte_defaut` | nombre de 0 à 100 | **Non : sans effet** (le seuil se règle agence par agence) |
| `mode_ia` | `deterministique` ou `hybride` | Oui, relu à chaque analyse : voir « Mode d'analyse » ci-dessous |
| `notifications_email_actives` | booléen strict | **Non : sans effet** (le seul e-mail envoyé, l'alerte de quota, ne le consulte pas) |

- **Paramètres sans effet** : `seuil_alerte_defaut`, `notifications_email_actives`. Ils restent acceptés et stockés (aucune
  donnée supprimée, la réponse de l'API garde tous ses champs) mais l'écran administrateur ne les affiche plus.
- **Valeurs historiques hors bornes** : jamais corrigées ni supprimées. `GET /system/settings` les renvoie telles quelles et les liste dans
  `valeurs_hors_bornes` ; la durée montrée aux clients retombe alors sur la valeur par défaut (24 mois) sans rien écrire.

### Mode d'analyse (`mode_ia`)

- `deterministique` (défaut) : le sentiment vient du lexique (`services/ai/sentiment.py`) ; aucun texte ne quitte le serveur.
- `hybride` : le lexique décide, sauf pour un avis **douteux** (score proche du neutre sur un commentaire d'au moins 12 caractères, ou
  note et texte qui se contredisent), relu par le modèle Groq `GROQ_MODEL` (`services/ai/sentiment_llm.py`). Texte tronqué à 1 000
  caractères, téléphones et e-mails masqués, sans nom d'agence ni d'organisation ; une tentative, 8 s au plus ; toute erreur, ou
  `GROQ_API_KEY` vide, laisse le résultat des règles. La note, la criticité et les recommandations restent calculées par les règles.
- L'origine du sentiment est enregistrée (`analyses_ia.source_sentiment` : `regle` ou `modele`). `GET /system/settings` indique
  `modele_configure` (vrai si la clé est présente ; jamais la clé).

## Routes sans écran

Ces routes fonctionnent et sont testées, mais aucun écran du tableau de bord ne les appelle :

| Routes | Pourquoi |
|---|---|
| `/recommandations/…` (liste par agence, liste et regroupement par organisation, `traiter`, `rouvrir`) | Les recommandations sont toujours créées à chaque avis (règles fixes, `services/ai/recommandations.py`) et reprises dans la synthèse des Statistiques ; leur écran dédié a été retiré parce que le texte était le même partout. |
| `PATCH /alertes/agences/{id}/seuil` | Seuil d'alerte réglable par l'API seulement (CX Manager ; Admin dans les organisations qu'il a créées). |
| `GET /qr-codes/public-agences`, `POST`/`GET /qr-codes/agences/{id}`, `DELETE /qr-codes/{id}` | Le tableau de bord n'affiche que le QR code créé avec chaque agence. |

## Mots de passe : journal, en-têtes, refus d'un mot de passe identique (AD-04, partie 1)

- **Journal d'audit** : `compte.mot_de_passe_reinitialise` (un administrateur ou un CX Manager change le mot de passe d'un AUTRE compte, via
  `PATCH /utilisateurs/{id}`) et `compte.mot_de_passe_modifie` (l'utilisateur change le sien, `POST /auth/me/mot-de-passe`), dans la même
  transaction que le changement. Détails : `{"changement": "oui"}` seulement, jamais de valeur ni de hachage. Un changement de mot de passe seul
  n'écrit que la ligne dédiée ; combiné à d'autres champs, `compte.modifie` garde la liste complète des champs et la ligne dédiée s'y ajoute.
- **En-têtes** : `Cache-Control: no-store` et `Pragma: no-cache` sur toute réponse (succès comme erreur) de `POST /auth/me/mot-de-passe`,
  `POST /utilisateurs/` et `PATCH /utilisateurs/{id}` (`app/core/entetes_securite.py`).
- **Refus d'un mot de passe identique** : uniquement sur le changement PERSONNEL (`POST /auth/me/mot-de-passe`) ; pas sur `PATCH /utilisateurs/{id}`,
  où la réponse permettrait à un tiers de tester un mot de passe deviné. 422 « Le nouveau mot de passe doit être différent du mot de passe actuel. », comparaison sur le
  hachage existant, après retrait des espaces de début et de fin (comme à la connexion) ; la casse compte. Le
  contrôle suit la vérification de l'ancien mot de passe.
- **Mot de passe temporaire (AD-04)** : un mot de passe défini par un AUTRE compte (création par un administrateur, un CX Manager ou la
  RH ; réinitialisation via `PATCH /utilisateurs/{id}`) pose `utilisateurs.doit_changer_mot_de_passe`. Tant qu'il est vrai, seules
  `GET /auth/me` et `POST /auth/me/mot-de-passe` répondent ; tout le reste renvoie 403 « Choisissez votre nouveau mot de passe pour
  continuer. », sans ligne « Accès refusé » au journal (étape normale, pas une tentative). Le changement personnel lève l'obligation.
  Les sessions déjà ouvertes du compte sont bloquées de la même façon : elles ne peuvent rien faire sans le mot de passe temporaire.
- Hors périmètre (PR suivantes) : invalidation des jetons, rotation du refresh token.
