#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────────────────────
# Relève la configuration RÉELLE du serveur de production, SANS AUCUN SECRET, pour la comparer aux modèles de deploy/ et
# les tenir à jour. LECTURE SEULE : ne modifie rien.
#
#     sudo bash scripts/ops/relever-configuration.sh            → ~/releve-configuration-AAAAMMJJ/ (à relire, puis comparer)
#     diff -ru deploy/ ~/releve-configuration-AAAAMMJJ/          (ou le résumé ecarts.txt produit à la fin)
#
# Masquage : valeurs des variables d'environnement (seuls les NOMS sont gardés), lignes nginx et Apache contenant password, secret,
# token, key ou auth. RELISEZ quand même le dossier avant de le copier ailleurs : un secret peut se cacher sous un autre nom.
# ──────────────────────────────────────────────────────────────────────────────────────────────
set -Eeuo pipefail
[ "$(id -u)" -eq 0 ] || { echo "À lancer avec sudo (lecture des unités et de la configuration web)." >&2; exit 1; }
SORTIE="${1:-/home/ec2-user/releve-configuration-$(date -u +%Y%m%d)}"
install -d -m 700 -o ec2-user "$SORTIE"
masquer_nginx() { sed -E 's/((password|secret|token|key|auth)[^ ;]*[[:space:]]+)[^;]+;/\1«masqué»;/Ig'; }
# Apache : une directive par ligne, sans « ; ». Les chemins de certificats (SSLCertificate*File) ne sont pas des secrets.
masquer_apache() { sed -E '/^[[:space:]]*SSLCertificate(Key)?File[[:space:]]/!{/(password|secret|token|auth|key)/I s/^([[:space:]]*[^[:space:]]+).*/\1 «masqué»/}'; }

echo "== Système"
{ cat /etc/os-release | grep -E '^(PRETTY_NAME|VERSION_ID)='; uname -r
  echo "--- paquets"; rpm -q nginx python3.11 certbot rsyslog amazon-cloudwatch-agent dnf-automatic git 2>&1
  rpm -qa 'postgresql*' | sort
  echo "--- node (ec2-user)"; sudo -iu ec2-user bash -lc 'node --version 2>/dev/null; npm --version 2>/dev/null' || true
  echo "--- ports en écoute"; ss -tlnp | awk 'NR==1 || /LISTEN/' | sed -E 's/users:\(\(.*\)\)/[processus]/'
  echo "--- minuteries"; systemctl list-timers --all --no-pager | head -30
  echo "--- crontab ec2-user / root"; crontab -l -u ec2-user 2>&1 | sed -E 's/(=)[^ ]+/\1«masqué»/g'; crontab -l 2>&1 | sed -E 's/(=)[^ ]+/\1«masqué»/g'
  echo "--- certificats"; certbot certificates 2>/dev/null | grep -E 'Certificate Name|Domains|Expiry' || true
  echo "--- ssh"; sshd -T 2>/dev/null | grep -E '^(passwordauthentication|permitrootlogin|pubkeyauthentication|kbdinteractiveauthentication) '
  echo "--- mises à jour automatiques"; systemctl is-enabled dnf-automatic.timer dnf-automatic-install.timer 2>&1
} > "$SORTIE/systeme.txt" 2>&1

echo "== Unités systemd ikan-* (valeurs des variables masquées)"
install -d "$SORTIE/systemd"
for u in $(systemctl list-unit-files 'ikan-*' --no-legend | awk '{print $1}'); do
  systemctl cat "$u" 2>/dev/null | sed -E 's/^(Environment=)(.*)$/\1«valeurs masquées»/' > "$SORTIE/systemd/$u"
  f="$(systemctl show "$u" -p EnvironmentFiles --value 2>/dev/null | awk '{print $1}')"
  if [ -n "$f" ] && [ -r "$f" ]; then
    { echo "# Fichier $f : NOMS des variables seulement (droits : $(stat -c '%U:%G %a' "$f"))"
      grep -oE '^[[:space:]]*(export[[:space:]]+)?[A-Za-z_][A-Za-z0-9_]*=' "$f" | sed -E 's/^[[:space:]]*(export[[:space:]]+)?//; s/=$//' | sort
    } > "$SORTIE/systemd/$u.variables"
  fi
done

echo "== Serveur web actif"
for s in httpd nginx; do printf '%s : %s\n' "$s" "$(systemctl is-active "$s" 2>/dev/null || true)"; done > "$SORTIE/serveur-web.txt"

# Le serveur de production tourne sous Apache (deploy/apache/) ; nginx n'est relevé que s'il est présent.
echo "== Apache (lignes sensibles masquées)"
if command -v httpd >/dev/null 2>&1; then
  install -d "$SORTIE/apache"
  httpd -S > "$SORTIE/apache/sites.txt" 2>&1 || true
  for f in /etc/httpd/conf.d/ikan-*.conf; do
    [ -f "$f" ] || continue
    cible="$SORTIE/apache/$(basename "$f")"
    masquer_apache < "$f" > "$cible"
  done
fi

echo "== nginx (lignes sensibles masquées)"
nginx -T 2>/dev/null | masquer_nginx > "$SORTIE/nginx-complet.txt" || echo "nginx -T a échoué ou absent" > "$SORTIE/nginx-complet.txt"

echo "== Fichiers .env du dépôt (noms seulement)"
for f in /home/ec2-user/ikan/apps/*/.env /home/ec2-user/ikan/apps/*/.env.* /home/ec2-user/ikan-demo/*.env; do
  [ -f "$f" ] || continue
  case "$f" in *.example|*.exemple) continue ;; esac
  echo "# $f ($(stat -c '%U:%G %a' "$f"))"; grep -oE '^[A-Za-z_][A-Za-z0-9_]*=' "$f" | sed 's/=$//' | sort
done > "$SORTIE/fichiers-env-noms.txt" 2>/dev/null || true

chown -R ec2-user "$SORTIE"; chmod -R go-rwx "$SORTIE"
echo
echo "Relevé écrit dans $SORTIE. Relisez-le, puis comparez :"
echo "  diff <(sed 's/[[:space:]]\\+/ /g' $SORTIE/systemd/ikan-api.service) <(sed 's/[[:space:]]\\+/ /g' ~/ikan/deploy/systemd/ikan-api.service)"
echo "  diff -r ~/ikan/deploy/apache $SORTIE/apache      # configuration web en service (Apache)"
