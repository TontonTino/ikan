# Déploiement automatique sur EC2

Après chaque fusion sur `main`, GitHub lance les tests. S'ils sont verts, il demande à AWS d'exécuter
`scripts/deployer-ec2.sh` sur le serveur. Ce script met à jour le code, construit le formulaire et le dashboard,
publie le dashboard et relance les services. Le compte rendu s'affiche dans l'onglet **Actions** de GitHub.

```
Fusion sur main → Tests (GitHub) → Déployer (GitHub → AWS SSM → serveur EC2)
```

Le passage par **AWS Systems Manager (SSM)** évite d'ouvrir le port SSH du serveur à Internet.

## Ce qui tourne sur le serveur (relevé du 16/11/2026)

| Élément | Où | Relancé par |
|---|---|---|
| API | `/home/ec2-user/ikan/apps/api` (`.venv`, Python 3.11) | `systemctl restart ikan-api` |
| YAM | `/home/ec2-user/ikan/apps/agent` | `systemctl restart ikan-agent` |
| Veille | `/home/ec2-user/ikan/apps/veille` | `systemctl restart ikan-veille` |
| Formulaire client | `/home/ec2-user/ikan/apps/client` (Node 20 via nvm) | `systemctl restart ikan-client` |
| Dashboard | fichiers statiques dans `/var/www/ikan-dashboard` | rien (servi tel quel) |
| Site vitrine | `ikan-site-api`, `/var/www/ikan-site` | **jamais touché** par ce déploiement |

## Mise en place (une seule fois)

### 1. Le serveur doit être joignable par SSM
Dans la console AWS, ouvrez **Systems Manager → Fleet Manager** (ou *Nœuds gérés*).
- Si le serveur y apparaît **en ligne**, passez à l'étape 2.
- Sinon, sur la page de l'instance EC2, utilisez **Actions → Sécurité → Modifier le rôle IAM** et attachez un rôle
  qui contient la stratégie **AmazonSSMManagedInstanceCore**. Après quelques minutes, le serveur apparaît dans Fleet Manager.

### 2. Un utilisateur IAM réservé à GitHub (droits minimaux)

**Pourquoi le déploiement échouait** (exécution du 24/11/2026) : `Input required and not supplied: aws-region`. Le secret
`AWS_REGION` n'existait pas, et l'étape « Accès AWS » s'arrêtait avant même de contacter AWS. Le workflow commence désormais par une
étape **« Contrôle de la configuration »** qui nomme chaque secret manquant (sans afficher aucune valeur).

L'utilisateur est décrit en code dans `infra/aws/deploiement.yaml`. Il ne peut faire **qu'une chose** : lancer le document
`AWS-RunShellScript` sur **ce** serveur et lire le résultat. Pas de console, pas d'accès à EC2, S3 ni IAM
(AWS Well-Architected SEC03-BP02, CIS AWS 1.16).

1. Console **CloudFormation** (région du serveur) → Créer une pile → `infra/aws/deploiement.yaml`, nom `ikan-deploiement`,
   paramètre `IdentifiantInstance` = l'identifiant du serveur. Cocher « reconnais que CloudFormation peut créer des ressources IAM ».
   En ligne de commande :
   ```bash
   aws cloudformation deploy --stack-name ikan-deploiement --template-file infra/aws/deploiement.yaml \
       --capabilities CAPABILITY_NAMED_IAM --parameter-overrides IdentifiantInstance=i-0…
   ```
2. **IAM → Utilisateurs → github-deploiement → Informations d'identification de sécurité → Créer une clé d'accès** →
   « Application exécutée en dehors d'AWS ». Copier les deux valeurs **directement** dans GitHub (étape 3). Ne les envoyer à
   personne et ne les écrire nulle part ailleurs.
3. **Rotation tous les 90 jours** (CIS AWS 1.14) : créer une 2ᵉ clé, la mettre dans GitHub, lancer un déploiement manuel,
   désactiver puis supprimer l'ancienne. Un rappel dans l'agenda suffit pour l'instant.

*Retour arrière :* supprimer la pile `ikan-deploiement` (l'utilisateur et sa politique disparaissent, après suppression de sa clé).

> **P1, mieux encore : aucune clé du tout.** GitHub peut obtenir des identifiants AWS **temporaires** (OIDC). On crée un
> rôle IAM que seul l'environnement `production` du dépôt peut assumer, puis on remplace les deux secrets de clé par
> `role-to-assume`. Il n'y a alors plus de clé à faire tourner ni à laisser fuir (Well-Architected SEC02-BP02). À faire au moment
> du transfert du dépôt vers une organisation (`docs/exploitation/decision-visibilite-depot.md`).

### 3. Les secrets dans GitHub

Dans le dépôt : **Settings → Environments → production**. L'environnement existe déjà, le workflow l'utilise. Faire ensuite :
- **Deployment branches and tags** → *Selected branches* → `main` : aucune autre branche ne peut obtenir ces secrets ;
- **Environment secrets → Add secret**, pour chacun :

| Nom | Valeur | Où la trouver |
|---|---|---|
| `AWS_ACCESS_KEY_ID` | identifiant de la clé de l'étape 2 | console IAM, au moment de la création |
| `AWS_SECRET_ACCESS_KEY` | secret de cette clé | idem (affiché une seule fois) |
| `AWS_REGION` | région du serveur, ex. `eu-west-3` | console EC2, en haut à droite |
| `EC2_INSTANCE_ID` | identifiant du serveur, ex. `i-0abc…` | console EC2 → Instances |

Variable facultative (**Environment variables**) : `URL_SANTE_PUBLIQUE`, adresse publique d'un `/health` (par exemple celui de
l'API derrière Apache : `https://app.ikanai.bf/api/health`). Après chaque déploiement, GitHub vérifie **depuis Internet** que le commit en ligne est bien le bon.

Si des secrets du même nom existent aussi au niveau du dépôt (Settings → Secrets → Actions), ceux de l'environnement l'emportent.
Supprimez les doublons pour éviter toute confusion.

### 4. Vérifier le serveur
Connecté au serveur en tant qu'`ec2-user` :

```bash
cd ~/ikan && git status --short          # doit n'afficher aucune ligne « M » (fichier suivi modifié)
ls apps/client/.env* apps/dashboard/.env.production
```

- `apps/client/.env` (ou `.env.production`) doit contenir `PUBLIC_API_URL`.
- `apps/dashboard/.env.production` doit contenir `VITE_API_URL`, `VITE_CLIENT_URL` et `VITE_AGENT_URL`.
  Les builds lisent ces fichiers. S'il en manque un, le build s'arrête avec un message clair.

Si `git status` montre des fichiers modifiés sur le serveur, le déploiement s'arrête sans rien changer. Il faut
d'abord reporter ces modifications dans une PR, ou les annuler (`git checkout -- <fichier>`).

### 5. Premier essai à la main
Après la fusion de la PR qui ajoute ce script :

```bash
bash ~/ikan/scripts/deployer-ec2.sh
```

Le script affiche 5 étapes et se termine par « Déploiement terminé ». Ensuite, dans GitHub, onglet **Actions →
Déployer → Run workflow**, lancez le même déploiement depuis GitHub pour vérifier les étapes 1 à 3.

## Savoir ce qui est en ligne

Chaque service affiche sa version sur `/health` : le commit et la date du déploiement.

```bash
curl -s http://127.0.0.1:8000/health      # API   → {"status":"ok","service":"ikan-api","commit":"abc1234","deploye_le":"…"}
curl -s http://127.0.0.1:8001/health      # YAM
curl -s http://127.0.0.1:8002/health      # veille (vérifier le port dans son unité systemd)
curl -s http://127.0.0.1:4321/health      # formulaire client
curl -s https://app.ikanai.bf/version.json  # dashboard (fichier statique)
tail -5 /var/log/ikan/deploiements.log    # historique : date, résultat, avant→après, auteur, lien vers l'exécution GitHub
```

Le script de déploiement **vérifie lui-même** après le redémarrage que chaque `/health` renvoie le commit attendu. Sinon, le
déploiement est marqué en échec et la commande de retour arrière est affichée.

## En cas de problème

- **Où lire l'erreur** : dans GitHub, onglet Actions, ouvrez le déploiement en rouge. Le compte rendu du serveur s'y affiche.
  Un secret manquant est signalé par l'étape « Contrôle de la configuration ».
- **Revenir à la version précédente (code et dashboard)** : GitHub → **Actions → Déployer → Run workflow**, champ **commit** =
  la version d'avant (indiquée dans le compte rendu : « Version : abc1234 → def5678 »). Équivalent sur le serveur :
  `IKAN_COMMIT_CIBLE=abc1234 bash ~/ikan/scripts/deployer-ec2.sh`. Seul un commit **déjà présent dans `main`** est accepté.
  Les migrations ne sont ni appliquées ni annulées : voir le RUNBOOK, « Revenir en arrière ». Le déploiement normal suivant
  remet la dernière version de `main`.
- **Revenir au dashboard précédent seulement, en urgence** :
  `sudo mv /var/www/ikan-dashboard /var/www/ikan-dashboard.casse && sudo mv /var/www/ikan-dashboard.precedent /var/www/ikan-dashboard`
- **Migrations de base de données** : elles sont appliquées avant le redémarrage (`alembic upgrade head`). Elles ne
  sont jamais annulées automatiquement. Une migration doit toujours être **compatible avec la version précédente du code**
  (ajouter une colonne plutôt que la renommer), pour que le retour arrière reste possible.
- **Tests du script** : `bash scripts/tests/test-deployer-ec2.sh` (lancé aussi par la CI) rejoue le déploiement, le retour
  arrière et les refus sur un faux serveur.
