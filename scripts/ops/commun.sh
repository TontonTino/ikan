#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────────────────────
# Fonctions partagées par les scripts d'exploitation (scripts/ops/*.sh). À « sourcer », jamais à exécuter seul.
#
# Règles communes (Twelve-Factor III, OWASP ASVS V7.1 et V14.3) :
#  - un fichier .env est LU ligne à ligne, jamais exécuté (« source » interdit) et jamais affiché ;
#  - une adresse de base de données n'apparaît jamais en argument de commande : elle est éclatée en variables PG*
#    (visibles seulement par l'utilisateur du processus et root), donc absente de « ps » et des journaux ;
#  - aucun secret dans les messages, ni en cas d'erreur.
# ──────────────────────────────────────────────────────────────────────────────────────────────

# Identifiant du projet Supabase de PRODUCTION (public, sans valeur secrète ; même liste que apps/api/app/core/garde_production.py).
IKAN_IDENTIFIANTS_PRODUCTION=("slynbxonwureptrmuskn")

journal() { printf '%s [%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${IKAN_SCRIPT:-ops}" "$*"; }
echec()   { journal "ÉCHEC : $*" >&2; exit 1; }

# Lit un fichier CLÉ=VALEUR et exporte chaque variable (guillemets retirés). Ni exécuté, ni affiché.
# Usage : charger_env FICHIER [MOTIF_DE_CLÉS]   ex. charger_env /etc/ikan/sauvegarde.env '^(IKAN_|AWS_)'
charger_env() {
  local fichier="$1" motif="${2:-.}" ligne cle valeur
  [ -r "$fichier" ] || return 1
  while IFS= read -r ligne || [ -n "$ligne" ]; do
    ligne="${ligne%$'\r'}"
    [[ "$ligne" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] || continue
    cle="${BASH_REMATCH[2]}"; valeur="${BASH_REMATCH[3]}"
    [[ "$cle" =~ $motif ]] || continue
    if [[ "$valeur" =~ ^\"(.*)\"$ ]] || [[ "$valeur" =~ ^\'(.*)\'$ ]]; then valeur="${BASH_REMATCH[1]}"; fi
    export "$cle=$valeur"
  done < "$fichier"
}

# Valeur d'une variable de la configuration d'un service systemd (Environment= puis EnvironmentFile=), sans l'afficher.
# Usage : valeur_service ikan-api DATABASE_URL   → écrit la valeur sur la sortie standard (à capturer dans une variable).
valeur_service() {
  local unite="$1" cle="$2" fichier
  command -v systemctl >/dev/null 2>&1 || return 0
  (
    trap - ERR; set +e
    unset "$cle"
    while IFS= read -r ligne; do
      # shellcheck disable=SC2163  # export de la ligne « CLÉ=VALEUR » elle-même, voulu
      [[ "$ligne" == "$cle="* ]] && export "$ligne"
    done < <(systemctl show "$unite" -p Environment --value 2>/dev/null | tr ' ' '\n')
    fichier="$(systemctl show "$unite" -p EnvironmentFiles --value 2>/dev/null | awk '{print $1}')"
    [ -n "$fichier" ] && charger_env "$fichier" "^${cle}\$" || true
    printf '%s' "${!cle:-}"
  )
}

# Clé « hôte:port/base » d'une adresse PostgreSQL (sans utilisateur ni mot de passe), pour comparer deux adresses.
cle_base() {
  ADRESSE="$1" python3 -I -c '
import os
from urllib.parse import urlsplit
a = os.environ["ADRESSE"].strip()
_, _, reste = a.partition("://")
u = urlsplit("postgresql://" + reste)
port = u.port or 5432
port = 5432 if port == 6543 else port
hote = (u.hostname or "127.0.0.1").lower()
hote = "127.0.0.1" if hote in ("localhost", "::1") else hote
print(f"{hote}:{port}/{(u.path or "/").lstrip("/") or "postgres"}")' 2>/dev/null
}

# Adresse de la base de PRODUCTION telle que l'API la lit (apps/api/.env sur le serveur), sans l'afficher.
adresse_production() {
  local fichier="${IKAN_RACINE:-/home/ec2-user/ikan}/apps/api/.env"
  ( unset DATABASE_URL; charger_env "$fichier" '^DATABASE_URL$' 2>/dev/null && printf '%s' "${DATABASE_URL:-}" )
}

# Vrai si l'adresse vise la base de production : projet Supabase connu, OU même hôte, port et base que l'API de production
# (cas d'une base PostgreSQL locale sur le serveur).
est_production() {
  local adresse="${1,,}" id prod
  for id in "${IKAN_IDENTIFIANTS_PRODUCTION[@]}"; do [[ "$adresse" == *"$id"* ]] && return 0; done
  prod="$(adresse_production)"
  [ -n "$prod" ] && [ "$(cle_base "$1")" = "$(cle_base "$prod")" ] && return 0
  return 1
}

# Éclate une adresse postgresql://… en variables PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE, PGSSLMODE (exportées).
# Accepte les formes SQLAlchemy (postgresql+psycopg2://). Le port 6543 (pooler Supabase en mode « transaction », incompatible
# avec pg_dump) est remplacé par 5432 (même pooler en mode « session »). Rien n'est affiché.
exporter_pg() {
  local adresse="$1" cle valeur
  command -v python3 >/dev/null || echec "python3 est requis pour lire l'adresse de la base."
  while IFS= read -r -d '' cle && IFS= read -r -d '' valeur; do
    export "$cle=$valeur"
  done < <(ADRESSE="$adresse" python3 -I - <<'PY'
import os, sys
from urllib.parse import urlsplit, unquote, parse_qs
a = os.environ["ADRESSE"].strip()
schema, sep, reste = a.partition("://")
if not sep or schema.split("+", 1)[0] not in ("postgresql", "postgres"):
    sys.exit("adresse PostgreSQL invalide")
u = urlsplit("postgresql://" + reste)
port = u.port or 5432
if port == 6543:
    port = 5432
q = parse_qs(u.query)
hote = u.hostname or ""
local = hote in ("localhost", "127.0.0.1", "::1", "")
valeurs = {
    "PGHOST": hote or "127.0.0.1",
    "PGPORT": str(port),
    "PGUSER": unquote(u.username or ""),
    "PGPASSWORD": unquote(u.password or ""),
    "PGDATABASE": unquote((u.path or "/").lstrip("/")) or "postgres",
    "PGSSLMODE": q.get("sslmode", ["disable" if local else "require"])[0],
}
for k, v in valeurs.items():
    sys.stdout.write(f"{k}\0{v}\0")
PY
  )
  [ -n "${PGHOST:-}" ] || echec "adresse de la base illisible."
}

# Version majeure du serveur PostgreSQL visé par les variables PG* (ex. 15, 17).
version_serveur_pg() { psql -X -A -t -c 'SHOW server_version_num' | awk '{print int($1/10000)}'; }

# Version majeure d'un binaire client (pg_dump, pg_restore, psql).
version_client_pg() { "$1" --version | grep -oE '[0-9]+' | head -1; }

# Envoie une métrique CloudWatch (namespace IKAN/Exploitation) si l'AWS CLI et une région sont disponibles. Ne bloque jamais.
metrique() {
  local nom="$1" valeur="$2" dimension="${3:-}"
  command -v aws >/dev/null 2>&1 || return 0
  [ -n "${AWS_REGION:-}" ] || return 0
  local dims=()
  [ -n "$dimension" ] && dims=(--dimensions "$dimension")
  aws cloudwatch put-metric-data --namespace "IKAN/Exploitation" --metric-name "$nom" --value "$valeur" "${dims[@]}" \
    >/dev/null 2>&1 || journal "avertissement : métrique $nom non envoyée à CloudWatch"
}
