#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────────────────────
# Installe sur le serveur EC2 la surveillance IKAN AI : journaux centralisés (rsyslog → fichiers → agent CloudWatch) et
# sonde de santé chaque minute. IDEMPOTENT : peut être relancé sans risque, il ne refait que ce qui manque ou a changé.
#
#     sudo bash scripts/ops/installer-surveillance.sh --essai     # affiche ce qui serait fait, ne change rien
#     sudo bash scripts/ops/installer-surveillance.sh             # applique
#
# Prérequis : la pile CloudFormation infra/aws/surveillance.yaml (groupes de journaux, alarmes, droits du rôle d'instance) et
# /etc/ikan/surveillance.env (modèle deploy/config/surveillance.env.exemple).
#
# Ce qu'il change (et comment l'annuler : docs/exploitation/surveillance.md, « Retour arrière ») :
#   - paquets rsyslog et amazon-cloudwatch-agent ;
#   - /etc/rsyslog.d/30-ikan.conf, /etc/logrotate.d/ikan, /var/log/ikan/ ;
#   - pour chaque service ikan-* : un complément systemd /etc/systemd/system/<service>.service.d/10-journal.conf
#     (SyslogIdentifier=<service>), SANS toucher à l'unité elle-même, et SANS redémarrer le service (pris en compte au prochain
#     déploiement ou redémarrage) ;
#   - la configuration de l'agent CloudWatch, et les unités ikan-sante.service / .timer.
# ──────────────────────────────────────────────────────────────────────────────────────────────
set -Eeuo pipefail
trap 'echo "ÉCHEC ligne $LINENO : « $BASH_COMMAND »" >&2' ERR
[ "$(id -u)" -eq 0 ] || { echo "À lancer avec sudo." >&2; exit 1; }
ESSAI=0; [ "${1:-}" = "--essai" ] && ESSAI=1
RACINE="${IKAN_RACINE:-/home/ec2-user/ikan}"
D="$RACINE/deploy"
SERVICES=(ikan-api ikan-agent ikan-veille ikan-client ikan-site-api ikan-api-demo ikan-agent-demo ikan-demo-remise-a-zero ikan-sauvegarde ikan-test-restauration)

faire() { if [ "$ESSAI" -eq 1 ]; then echo "  [essai] $*"; else echo "  $*"; "$@"; fi; }
# Copie seulement si le contenu diffère ; renvoie 0 si un changement a eu lieu.
poser() {
  local source="$1" cible="$2" mode="${3:-644}"
  if [ -f "$cible" ] && cmp -s "$source" "$cible"; then echo "  inchangé : $cible"; return 1; fi
  faire install -D -m "$mode" "$source" "$cible"; return 0
}

echo "== 1/5 Paquets"
for p in rsyslog amazon-cloudwatch-agent; do
  if rpm -q "$p" >/dev/null 2>&1; then echo "  déjà installé : $p"; else faire dnf install -y -q "$p"; fi
done

echo "== 2/5 Journaux locaux par service (rsyslog) et rotation"
faire install -d -m 750 /var/log/ikan
change=0
poser "$D/rsyslog/30-ikan.conf" /etc/rsyslog.d/30-ikan.conf && change=1
poser "$D/logrotate/ikan" /etc/logrotate.d/ikan || true
if [ "$ESSAI" -eq 0 ]; then rsyslogd -N1 >/dev/null 2>&1 || { echo "  configuration rsyslog invalide" >&2; exit 1; }; fi
faire systemctl enable --now rsyslog
[ "$change" -eq 1 ] && faire systemctl restart rsyslog

echo "== 3/5 Identifiant de journal pour chaque service (complément systemd, aucun redémarrage)"
recharger=0
for s in "${SERVICES[@]}"; do
  systemctl cat "$s" >/dev/null 2>&1 || { echo "  absent (ignoré) : $s"; continue; }
  tmp="$(mktemp)"; printf '# Posé par scripts/ops/installer-surveillance.sh : nom du service dans les journaux (rsyslog → CloudWatch).\n[Service]\nSyslogIdentifier=%s\n' "$s" > "$tmp"
  poser "$tmp" "/etc/systemd/system/$s.service.d/10-journal.conf" && recharger=1
  rm -f "$tmp"
done
[ "$recharger" -eq 1 ] && faire systemctl daemon-reload
echo "  (les services en cours écrivent sous leur nouveau nom à leur prochain redémarrage : déploiement ou systemctl restart)"

echo "== 4/5 Agent CloudWatch (journaux + mémoire + disque)"
CONF_AGENT=/opt/aws/amazon-cloudwatch-agent/etc/amazon-cloudwatch-agent.json
if poser "$D/cloudwatch/amazon-cloudwatch-agent.json" "$CONF_AGENT"; then
  faire /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl -a fetch-config -m ec2 -s -c "file:$CONF_AGENT"
fi
faire systemctl enable --now amazon-cloudwatch-agent

echo "== 5/5 Sonde de santé chaque minute"
[ -r /etc/ikan/surveillance.env ] || echo "  ATTENTION : /etc/ikan/surveillance.env absent (copier deploy/config/surveillance.env.exemple)"
recharger=0
poser "$D/systemd/ikan-sante.service" /etc/systemd/system/ikan-sante.service && recharger=1
poser "$D/systemd/ikan-sante.timer" /etc/systemd/system/ikan-sante.timer && recharger=1
[ "$recharger" -eq 1 ] && faire systemctl daemon-reload
faire systemctl enable --now ikan-sante.timer

echo
echo "Terminé. Vérifications :"
echo "  sudo systemctl start ikan-sante && journalctl -u ikan-sante -n 5 --no-pager    # aucune ligne « KO »"
echo "  systemctl status amazon-cloudwatch-agent --no-pager | head -5"
echo "  ls -l /var/log/ikan/                                                          # un fichier par service, après redémarrage"
