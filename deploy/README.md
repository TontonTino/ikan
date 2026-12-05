# deploy/ : configuration de production, en modèles, sans aucun secret

| Dossier | Contenu | Installé par |
|---|---|---|
| `systemd/` | unités des services (`ikan-api`, `ikan-agent`, `ikan-veille`, `ikan-client`) ; d'autres PR ajoutent sauvegardes et sonde | `scripts/ops/installer-serveur.sh` |
| `nginx/` (**à remplacer** : le serveur réel utilise Apache httpd, relevé du 05/12/2026) | `ikan-app.conf.modele`, `ikan-client.conf.modele` (rendus avec `/etc/ikan/serveur.env`), `ikan-entetes.conf` | idem |
| `config/` | modèles des fichiers de `/etc/ikan/` **non secrets** | à copier à la main |

Les secrets vont dans `/etc/ikan/{api,agent,veille,client}.env` (root:root, 600), à partir du coffre : RUNBOOK, « Liste des secrets ».
**Ces modèles doivent rester fidèles au serveur** : `sudo bash scripts/ops/relever-configuration.sh`, comparer, reporter par PR.
