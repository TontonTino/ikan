#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────────────────────
# Garde-fous sur la configuration Apache de production (deploy/apache/, copie fidèle de /etc/httpd/conf.d/ikan-*.conf).
# Chaque règle vérifiée correspond à un oubli déjà constaté sur le serveur :
#   - /webhooks/ absent      → les notifications de paiement Stripe tombaient sur le tableau de bord (200 text/html) ;
#   - /api/health absent     → la surveillance externe recevait 404 ;
#   - en-têtes manquants     → HSTS et Permissions-Policy absents du tableau de bord ;
#   - RewriteEngine absent   → la redirection HTTP → HTTPS d'un site ne s'appliquait pas.
#
#     bash scripts/tests/test-config-apache.sh        (lancé aussi par la CI, job « Scripts d'exploitation »)
# ──────────────────────────────────────────────────────────────────────────────────────────────
set -Eeuo pipefail
D="$(readlink -f "$(dirname "$0")/../../deploy/apache")"
OK=0; KO=0
verifier() { if eval "$2"; then echo "  ok  $1"; OK=$((OK+1)); else echo "  KO  $1"; KO=$((KO+1)); fi; }
ligne() { grep -nE "$2" "$D/$1" | head -1 | cut -d: -f1; }   # numéro de la première ligne qui correspond

APP="ikan-app-le-ssl.conf"
echo "== $APP (tableau de bord, HTTPS)"
for entete in X-Content-Type-Options X-Frame-Options Referrer-Policy Strict-Transport-Security Permissions-Policy; do
  verifier "en-tête $entete" "grep -qE '^[[:space:]]*Header always set $entete ' '$D/$APP'"
done
verifier "route Stripe /webhooks/ → API" "grep -qE '^[[:space:]]*ProxyPass /webhooks/ http://127\.0\.0\.1:8000/webhooks/$' '$D/$APP'"
verifier "route de santé /api/health → API /health" "grep -qE '^[[:space:]]*ProxyPass /api/health http://127\.0\.0\.1:8000/health$' '$D/$APP'"
# Apache applique le PREMIER ProxyPass qui correspond : /api/health doit précéder la règle générale /api/.
verifier "/api/health déclarée AVANT /api/" "[ \"\$(ligne $APP 'ProxyPass /api/health ')\" -lt \"\$(ligne $APP 'ProxyPass /api/ ')\" ]"
verifier "retour OAuth Facebook → veille" "grep -qE '^[[:space:]]*ProxyPass /connect/facebook/callback http://127\.0\.0\.1:8002/' '$D/$APP'"
verifier "YAM sous /yam/" "grep -qE '^[[:space:]]*ProxyPass /yam/ http://127\.0\.0\.1:8001/$' '$D/$APP'"
verifier "veille NON exposée hors du retour OAuth" "! grep -E 'ProxyPass ' '$D/$APP' | grep 8002 | grep -vq '/connect/facebook/callback'"

echo "== Redirections HTTP → HTTPS (sites du port 80)"
for f in "$D"/*.conf; do
  grep -q '<VirtualHost \*:80>' "$f" || continue
  nom="$(basename "$f")"
  # Une RewriteRule au niveau du site n'est active que si « RewriteEngine on » est posé au même niveau
  # (celui d'un bloc <Directory> ne compte pas).
  verifier "$nom : RewriteEngine on hors <Directory>" \
    "awk 'tolower(\$0) ~ /<directory/ {d=1} tolower(\$0) ~ /<\/directory>/ {d=0; next} !d && tolower(\$0) ~ /^[[:space:]]*rewriteengine[[:space:]]+on/ {t=1} END {exit !t}' '$f'"
  verifier "$nom : renvoie vers https" "grep -qE 'RewriteRule \^ https://' '$f'"
done

echo "== Aucun secret"
verifier "aucune clé privée ni certificat dans deploy/apache" "! grep -rqE 'BEGIN|PRIVATE KEY' '$D'"

echo
echo "Bilan : $OK ok, $KO KO"
[ "$KO" -eq 0 ]
