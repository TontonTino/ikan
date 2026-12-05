# deploy/ : configuration de production, en modèles, sans aucun secret

| Dossier | Contenu | Installé par |
|---|---|---|
| `systemd/` | unités des services (`ikan-api`, `ikan-agent`, `ikan-veille`, `ikan-client`) ; d'autres PR ajoutent sauvegardes et sonde | `scripts/ops/installer-serveur.sh` |
| `apache/` | **configuration web EN SERVICE** : copie fidèle de `/etc/httpd/conf.d/ikan-*.conf` (tableau de bord, formulaire client, site vitrine) | à la main, voir ci-dessous |
| `nginx/` | `ikan-app.conf.modele`, `ikan-client.conf.modele`, `ikan-entetes.conf` — **pas en service** : le serveur tourne sous Apache | `scripts/ops/installer-serveur.sh` |
| `config/` | modèles des fichiers de `/etc/ikan/` **non secrets** | à copier à la main |

Les secrets vont dans `/etc/ikan/{api,agent,veille,client}.env` (root:root, 600), à partir du coffre : RUNBOOK, « Liste des secrets ».
**Ces modèles doivent rester fidèles au serveur** : `sudo bash scripts/ops/relever-configuration.sh`, comparer, reporter par PR.

## Serveur web : Apache

Le serveur de production utilise **Apache (`httpd`)**, configuré à la main lors de la migration vers AWS. Les fichiers de
`apache/` en sont la copie exacte. `scripts/tests/test-config-apache.sh` (CI) vérifie que les routes et protections
indispensables y restent :

| Adresse publique | Destination | Pourquoi |
|---|---|---|
| `https://app.ikanai.bf/` | tableau de bord (fichiers statiques) | |
| `/api/` | API (8000) | |
| `/api/health` | API `/health` | surveillance externe ; déclarée AVANT `/api/` |
| `/webhooks/` | API (8000) | notifications de paiement Stripe (`/webhooks/stripe`) |
| `/yam/` | YAM (8001) | |
| `/connect/facebook/callback` | veille (8002) | seul point de la veille exposé : retour de connexion Facebook |
| `https://avis.ikanai.bf/` | formulaire client (4321) + `/api/` | |
| `https://ikanai.bf/` | site vitrine (dépôt séparé, 4000) | |

Modifier la configuration :
1. sauvegarder le fichier sur le serveur (`sudo cp -a X.conf X.conf.avant-AAAAMMJJ`, suffixe ignoré par Apache) ;
2. modifier, puis `sudo apachectl configtest` (doit afficher `Syntax OK`) et `sudo systemctl reload httpd` (sans coupure) ;
3. reporter la même modification ici, par PR, et lancer `bash scripts/tests/test-config-apache.sh`.

Vérifier l'écart serveur ↔ dépôt : `sudo bash scripts/ops/relever-configuration.sh`, puis
`diff -r ~/ikan/deploy/apache ~/releve-configuration-AAAAMMJJ/apache`.

**Écart connu** : `scripts/ops/installer-serveur.sh` installe encore nginx avec les modèles de `nginx/`. Un serveur
réinstallé avec ce script n'aurait donc PAS la configuration de production. Choisir un seul serveur web reste à décider.
