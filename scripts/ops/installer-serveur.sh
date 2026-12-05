#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────────────────────
# (Re)construit un serveur IKAN AI de production à partir du dépôt et de la liste des secrets. IDEMPOTENT.
# Cible : Amazon Linux 2023 sur EC2, rôle IAM d'instance avec AmazonSSMManagedInstanceCore (+ piles ikan-sauvegardes et
# ikan-surveillance). À lancer en ec2-user (sudo est utilisé quand il le faut) :
#
#     curl -fsSL https://raw.githubusercontent.com/TontonTino/ikan/main/scripts/ops/installer-serveur.sh -o installer-serveur.sh
#     less installer-serveur.sh                     # TOUJOURS relire un script téléchargé avant de l'exécuter
#     bash installer-serveur.sh --essai             # affiche ce qui serait fait
#     bash installer-serveur.sh
#
# Prérequis, à déposer AVANT (jamais dans git ; liste et emplacement : RUNBOOK, « Liste des secrets ») :
#   /etc/ikan/serveur.env   paramètres non secrets (modèle deploy/config/serveur.env.exemple)
#   /home/ec2-user/ikan/apps/{api,agent,veille}/.env, apps/client/.env.production, apps/dashboard/.env.production
#   (ec2-user, chmod 600 ; à déposer après l'étape 4 « Code » puis relancer le script : il s'arrête tant qu'ils manquent)
#
# Étapes : 1 paquets  2 durcissement (mises à jour auto, SSH)  3 Node  4 code  5 environnements Python  6 unités systemd
#          7 nginx + certificats  8 premier déploiement (scripts/deployer-ec2.sh)  9 sauvegardes et surveillance.
# Ne touche jamais à la base de données (aucune migration hors du script de déploiement, aucune suppression).
# ──────────────────────────────────────────────────────────────────────────────────────────────
set -Eeuo pipefail
trap 'echo "ÉCHEC ligne $LINENO : « $BASH_COMMAND »" >&2' ERR
[ "$(id -un)" = "ec2-user" ] || { echo "À lancer en tant que ec2-user." >&2; exit 1; }
ESSAI=0; [ "${1:-}" = "--essai" ] && ESSAI=1
faire() { if [ "$ESSAI" -eq 1 ]; then echo "  [essai] $*"; else echo "  $*"; "$@"; fi; }

lire() {   # lit /etc/ikan/serveur.env sans l'exécuter
  local ligne
  [ -r /etc/ikan/serveur.env ] || { echo "/etc/ikan/serveur.env manquant (modèle deploy/config/serveur.env.exemple)." >&2; exit 1; }
  while IFS= read -r ligne || [ -n "$ligne" ]; do
    [[ "$ligne" =~ ^[[:space:]]*([A-Z_]+)=[\"\']?([^\"\']*)[\"\']?[[:space:]]*$ ]] && export "${BASH_REMATCH[1]}=${BASH_REMATCH[2]}"
  done < /etc/ikan/serveur.env
}
lire
: "${DOMAINE_APP:?}" "${DOMAINE_CLIENT:=$DOMAINE_APP}" "${DEPOT:?}" "${EMAIL_CERTBOT:?}"
VERSION_POSTGRESQL="${VERSION_POSTGRESQL:-17}"; VERSION_NODE="${VERSION_NODE:-20}"
RACINE=/home/ec2-user/ikan

echo "== 0. Fichiers de configuration et secrets présents ? (noms seulement, aucune valeur lue)"
# Emplacements réels relevés le 05/12/2026 : chaque application lit son propre fichier.
manque=0
for f in apps/api/.env apps/agent/.env apps/veille/.env apps/client/.env.production apps/dashboard/.env.production; do
  chemin="$RACINE/$f"
  if [ -f "$chemin" ]; then
    droits="$(stat -c '%U %a' "$chemin")"
    [ "$droits" = "ec2-user 600" ] || echo "  ATTENTION $f : $droits (attendu ec2-user 600 : chmod 600 $chemin)"
    echo "  ok  $f"
  else echo "  MANQUANT $f"; manque=1; fi
done
[ "$manque" -eq 0 ] || [ "$ESSAI" -eq 1 ] || [ ! -d "$RACINE/.git" ] || { echo "Déposez les fichiers manquants (RUNBOOK, « Liste des secrets »), puis relancez." >&2; exit 1; }

echo "== 1. Paquets"
faire sudo dnf install -y -q git python3.11 python3.11-pip nginx certbot python3-certbot-nginx \
  "postgresql$VERSION_POSTGRESQL" "postgresql$VERSION_POSTGRESQL-server" rsyslog dnf-automatic jq tar gzip gettext

echo "== 2. Durcissement (CIS Amazon Linux 2023)"
# Mises à jour de SÉCURITÉ appliquées automatiquement chaque jour (sans redémarrage automatique).
if ! grep -qE '^upgrade_type *= *security' /etc/dnf/automatic.conf 2>/dev/null; then
  faire sudo sed -i -E 's/^upgrade_type *=.*/upgrade_type = security/; s/^apply_updates *=.*/apply_updates = yes/' /etc/dnf/automatic.conf
fi
faire sudo systemctl enable --now dnf-automatic.timer
# SSH : clé uniquement, jamais root (déjà le défaut d'AL2023 ; on le rend explicite et vérifiable). Validé avant rechargement.
tmp="$(mktemp)"; printf '# IKAN AI (CIS 5.2) : authentification par clé seulement, pas de connexion root.\nPasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin no\nPubkeyAuthentication yes\nMaxAuthTries 3\n' > "$tmp"
if ! sudo cmp -s "$tmp" /etc/ssh/sshd_config.d/10-ikan.conf 2>/dev/null; then
  faire sudo install -m 600 "$tmp" /etc/ssh/sshd_config.d/10-ikan.conf
  if [ "$ESSAI" -eq 0 ]; then sudo sshd -t && sudo systemctl reload sshd; fi
fi
rm -f "$tmp"
echo "  Rappel : le pare-feu est le groupe de sécurité AWS (entrées 80 et 443 seulement ; SSH fermé, accès par SSM Session Manager)."

echo "== 3. Node $VERSION_NODE (nvm, utilisateur ec2-user)"
export NVM_DIR="$HOME/.nvm"
if [ ! -s "$NVM_DIR/nvm.sh" ]; then
  faire git clone --quiet --depth 1 --branch v0.40.1 https://github.com/nvm-sh/nvm.git "$NVM_DIR"
fi
if [ "$ESSAI" -eq 0 ]; then
  # shellcheck disable=SC1091
  . "$NVM_DIR/nvm.sh"; nvm install --no-progress "$VERSION_NODE" >/dev/null; nvm alias default "$VERSION_NODE" >/dev/null
  # shellcheck disable=SC2016  # texte littéral écrit dans .bashrc
  grep -q "nvm.sh" "$HOME/.bashrc" || printf '\nexport NVM_DIR="$HOME/.nvm"\n[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"\n' >> "$HOME/.bashrc"
fi

echo "== 4. Code"
if [ -d "$RACINE/.git" ]; then echo "  dépôt déjà présent : $RACINE (mis à jour par le déploiement)"
else faire git clone --quiet "$DEPOT" "$RACINE"; fi

echo "== 5. Environnements Python (3.11)"
for app in api agent veille; do
  [ -x "$RACINE/apps/$app/.venv/bin/pip" ] && { echo "  existe : apps/$app/.venv"; continue; }
  faire python3.11 -m venv "$RACINE/apps/$app/.venv"
done

echo "== 6. Unités systemd"
recharger=0
for u in ikan-api ikan-agent ikan-veille ikan-client; do
  if ! sudo cmp -s "$RACINE/deploy/systemd/$u.service" "/etc/systemd/system/$u.service" 2>/dev/null; then
    faire sudo install -m 644 "$RACINE/deploy/systemd/$u.service" "/etc/systemd/system/$u.service"; recharger=1
  else echo "  inchangée : $u"; fi
done
[ "$recharger" -eq 1 ] && faire sudo systemctl daemon-reload
faire sudo systemctl enable ikan-api ikan-agent ikan-veille ikan-client

echo "== 7. nginx et certificats HTTPS"
faire sudo install -d -m 755 /var/www/ikan-dashboard /var/www/letsencrypt
faire sudo install -m 644 "$RACINE/deploy/nginx/ikan-entetes.conf" /etc/nginx/ikan-entetes.conf
# shellcheck disable=SC2016  # liste littérale des variables à remplacer (les $host de nginx restent intacts)
rendre() { DOMAINE_APP="$DOMAINE_APP" DOMAINE_CLIENT="$DOMAINE_CLIENT" envsubst '${DOMAINE_APP} ${DOMAINE_CLIENT}' < "$1"; }
for d in $(printf '%s\n' "$DOMAINE_APP" "$DOMAINE_CLIENT" | sort -u); do
  if sudo test -d "/etc/letsencrypt/live/$d"; then echo "  certificat déjà présent : $d"
  else faire sudo certbot certonly --standalone --non-interactive --agree-tos -m "$EMAIL_CERTBOT" -d "$d" \
         --pre-hook "systemctl stop nginx" --post-hook "systemctl start nginx"; fi
done
if [ "$ESSAI" -eq 0 ]; then
  rendre "$RACINE/deploy/nginx/ikan-app.conf.modele" | sudo tee /etc/nginx/conf.d/ikan-app.conf.nouveau >/dev/null
  if [ "$DOMAINE_CLIENT" != "$DOMAINE_APP" ]; then rendre "$RACINE/deploy/nginx/ikan-client.conf.modele" | sudo tee /etc/nginx/conf.d/ikan-client.conf >/dev/null; fi
  sudo mv /etc/nginx/conf.d/ikan-app.conf.nouveau /etc/nginx/conf.d/ikan-app.conf
  sudo nginx -t
  sudo systemctl enable --now nginx && sudo systemctl reload nginx
  # Renouvellement automatique (minuterie fournie par le paquet certbot), avec rechargement de nginx.
  sudo systemctl enable --now certbot-renew.timer
else echo "  [essai] rendu de deploy/nginx/*.modele → /etc/nginx/conf.d/, nginx -t, rechargement, certbot-renew.timer"; fi

echo "== 8. Premier déploiement (dépendances, migrations, builds, démarrage, vérification des /health)"
faire bash "$RACINE/scripts/deployer-ec2.sh"

echo "== 9. Sauvegardes et surveillance"
for f in scripts/ops/installer-surveillance.sh deploy/systemd/ikan-sauvegarde.timer; do
  [ -e "$RACINE/$f" ] || echo "  $f absent de cette version du dépôt : étape à faire après la fusion des PR correspondantes"
done
[ -e "$RACINE/scripts/ops/installer-surveillance.sh" ] && faire sudo bash "$RACINE/scripts/ops/installer-surveillance.sh"
echo "  Sauvegardes : docs/exploitation/sauvegardes.md, étapes 3 à 6 (configuration, premier essai, test de restauration, timers)."
echo
echo "Serveur prêt. Vérifier : https://$DOMAINE_APP/version.json et https://$DOMAINE_APP/api/health (commit attendu)."
