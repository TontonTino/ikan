#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────────────────────
# Sonde de santé IKAN AI : interroge chaque service sur /health et envoie le résultat à CloudWatch (1 = répond, 0 = muet).
# Lancée chaque minute par ikan-sante.timer (deploy/systemd/). Les alarmes (infra/aws/surveillance.yaml) préviennent par
# e-mail quand un service ne répond plus pendant 3 minutes, ou quand la sonde elle-même se tait (serveur arrêté).
#
#     sudo systemctl start ikan-sante && journalctl -u ikan-sante -n 20      # essai immédiat
#     IKAN_SANTE_SEC=oui bash scripts/ops/verifier-sante.sh                   # affiche sans rien envoyer
#
# Mesures envoyées (espace de noms IKAN/Exploitation, un seul appel par minute) :
#   ServiceDisponible{Service=ikan-api|ikan-agent|ikan-veille|ikan-client|…}   1 ou 0
#   ServiceDisponible{Service=public:<nom>}       pour chaque adresse publique (DNS + TLS + nginx + service)
#   JoursAvantExpirationCertificat{Domaine=…}     une fois par heure (minute 00)
#
# Configuration facultative : /etc/ikan/surveillance.env (modèle deploy/config/surveillance.env.exemple). Aucun secret.
# ──────────────────────────────────────────────────────────────────────────────────────────────
set -uo pipefail          # pas de -e : une sonde doit aller au bout et tout signaler, même si un service échoue

CONFIG="${IKAN_SURVEILLANCE_CONFIG:-/etc/ikan/surveillance.env}"
if [ -r "$CONFIG" ]; then
  while IFS= read -r ligne || [ -n "$ligne" ]; do      # lu, jamais exécuté
    ligne="${ligne%$'\r'}"
    [[ "$ligne" =~ ^[[:space:]]*(IKAN_[A-Z_]+|AWS_REGION)=[\"\']?([^\"\']*)[\"\']?[[:space:]]*$ ]] && export "${BASH_REMATCH[1]}=${BASH_REMATCH[2]}"
  done < "$CONFIG"
fi
SERVICES="${IKAN_SERVICES_SURVEILLES:-ikan-api ikan-agent ikan-veille ikan-client}"
# Ajoutés seulement s'ils sont installés sur ce serveur.
for optionnel in ikan-api-demo ikan-agent-demo; do
  systemctl cat "$optionnel" >/dev/null 2>&1 && SERVICES="$SERVICES $optionnel"
done
URLS_PUBLIQUES="${IKAN_URLS_PUBLIQUES:-}"              # ex. "app=https://app.ikanai.bf/version.json demo=https://demo.ikanai.bf/api/v1/auth/demo"
DOMAINES_TLS="${IKAN_DOMAINES_TLS-app.ikanai.bf}"    # vide : pas de contrôle de certificat
SEC="${IKAN_SANTE_SEC:-non}"

port_du_service() {
  local p f
  p="$(systemctl show "$1" -p ExecStart --value 2>/dev/null | grep -oE -- '--port[ =][0-9]+' | grep -oE '[0-9]+' | head -1)"
  [ -n "$p" ] || p="$(systemctl show "$1" -p Environment --value 2>/dev/null | tr ' ' '\n' | sed -n 's/^PORT=//p' | head -1)"
  if [ -z "$p" ]; then
    f="$(systemctl show "$1" -p EnvironmentFiles --value 2>/dev/null | awk '{print $1}')"
    [ -n "$f" ] && [ -r "$f" ] && p="$(sed -nE "s/^[[:space:]]*(export[[:space:]]+)?PORT=[\"']?([0-9]+).*/\\2/p" "$f" | head -1)"
  fi
  printf '%s' "$p"
}

# 1 si l'adresse répond 2xx en moins de 5 s (deux essais), sinon 0.
repond() {
  local essai
  for essai in 1 2; do
    curl -sf -o /dev/null -m 5 "$1" && { echo 1; return; }
    [ "$essai" = 1 ] && sleep 1
  done
  echo 0
}

MESURES=()
ajouter() { MESURES+=("{\"MetricName\":\"$1\",\"Dimensions\":[{\"Name\":\"$2\",\"Value\":\"$3\"}],\"Value\":$4,\"Unit\":\"$5\"}"); }

for s in $SERVICES; do
  port="$(port_du_service "$s")"
  if [ -n "$port" ]; then etat="$(repond "http://127.0.0.1:$port/health")"
  elif systemctl is-active --quiet "$s"; then etat=1
  else etat=0; fi
  ajouter ServiceDisponible Service "$s" "$etat" Count
  [ "$etat" = 1 ] || echo "KO $s (port ${port:-?})" >&2
done

for paire in $URLS_PUBLIQUES; do
  nom="${paire%%=*}"; url="${paire#*=}"
  etat="$(repond "$url")"
  ajouter ServiceDisponible Service "public:$nom" "$etat" Count
  [ "$etat" = 1 ] || echo "KO public:$nom ($url)" >&2
done

if [ "$(date -u +%M)" = "00" ] || [ "$SEC" = "oui" ]; then
  for d in $DOMAINES_TLS; do
    fin="$(echo | timeout 10 openssl s_client -servername "$d" -connect "$d:443" 2>/dev/null | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2)"
    if [ -n "$fin" ]; then
      jours=$(( ( $(date -d "$fin" +%s) - $(date +%s) ) / 86400 ))
      ajouter JoursAvantExpirationCertificat Domaine "$d" "$jours" Count
      [ "$jours" -ge 14 ] || echo "ATTENTION certificat $d : expire dans $jours jour(s)" >&2
    else
      ajouter JoursAvantExpirationCertificat Domaine "$d" 0 Count
      echo "KO certificat $d illisible" >&2
    fi
  done
fi

LOT="[$(IFS=,; echo "${MESURES[*]}")]"
if [ "$SEC" = "oui" ]; then
  echo "$LOT" | python3 -m json.tool
  exit 0
fi
command -v aws >/dev/null 2>&1 || { echo "AWS CLI introuvable : mesures non envoyées" >&2; exit 1; }
[ -n "${AWS_REGION:-}" ] || { echo "AWS_REGION absente de $CONFIG : mesures non envoyées" >&2; exit 1; }
export AWS_REGION
aws cloudwatch put-metric-data --namespace "IKAN/Exploitation" --metric-data "$LOT" >/dev/null \
  || { echo "envoi CloudWatch impossible (droits du rôle d'instance ?)" >&2; exit 1; }
