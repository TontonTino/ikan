#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────────────────────
# Test de restauration CHRONOMÉTRÉ sur une base JETABLE. Une sauvegarde jamais restaurée ne compte pas.
# Lancé chaque mois par ikan-test-restauration.timer, ou à la main :
#
#     sudo bash scripts/ops/tester-restauration.sh                 # dernière sauvegarde présente dans S3
#     sudo bash scripts/ops/tester-restauration.sh FICHIER.dump    # un fichier local précis
#
#   1. récupère la sauvegarde (S3, dernière en date) et son manifeste ;
#   2. crée sur le PostgreSQL LOCAL du serveur (celui de la démo) une base et un rôle temporaires, mot de passe aléatoire ;
#   3. restaure avec scripts/ops/restaurer.sh (empreinte, transaction unique, contrôle des tables), restaure aussi la veille ;
#   4. compare les tables restaurées au manifeste, mesure la durée (= partie technique du RTO) ;
#   5. supprime TOUJOURS la base, le rôle et les fichiers temporaires, même en cas d'échec ;
#   6. écrit le compte rendu dans /var/backups/ikan/tests-restauration.log et envoie la métrique RestaurationTesteeReussie.
#
# Ne touche jamais à la production : la cible est une base créée par ce script, sur 127.0.0.1.
# Prérequis : PostgreSQL local (installé pour la démo), client de même version majeure que la production ou plus récent.
# ──────────────────────────────────────────────────────────────────────────────────────────────
set -Eeuo pipefail
umask 077
IKAN_SCRIPT=test-restauration
ICI="$(dirname "$(readlink -f "$0")")"
# shellcheck source=scripts/ops/commun.sh
. "$ICI/commun.sh"

CONFIG="${IKAN_SAUVEGARDE_CONFIG:-/etc/ikan/sauvegarde.env}"
charger_env "$CONFIG" '^(IKAN_|AWS_REGION$)' || true
export AWS_REGION="${AWS_REGION:-}"
DOSSIER="${IKAN_SAUVEGARDE_DOSSIER:-/var/backups/ikan}"
BUCKET="${IKAN_S3_BUCKET:-}"
ADMIN_PG="${IKAN_TEST_ADMIN_PG:-runuser -u postgres -- psql -X -q -v ON_ERROR_STOP=1}"   # superutilisateur local
SUFFIXE="$(date -u +%Y%m%d%H%M%S)_$$"
BASE="ikan_test_restauration_$SUFFIXE"
ROLE="ikan_test_restauration_$SUFFIXE"
TRAVAIL="$(mktemp -d /tmp/ikan-test-restauration.XXXXXX)"
ROLES_CREES=()
DEBUT=$SECONDS
install -d -m 700 "$DOSSIER"
RAPPORT="$DOSSIER/tests-restauration.log"

# shellcheck disable=SC2086  # découpage voulu : commande et options
admin() { $ADMIN_PG "$@"; }
nettoyer() {
  admin -d postgres -c "DROP DATABASE IF EXISTS \"$BASE\" WITH (FORCE)" >/dev/null 2>&1 || true
  admin -d postgres -c "DROP ROLE IF EXISTS \"$ROLE\"" >/dev/null 2>&1 || true
  for r in "${ROLES_CREES[@]}"; do admin -d postgres -c "DROP ROLE IF EXISTS \"$r\"" >/dev/null 2>&1 || true; done
  rm -rf "$TRAVAIL"
}
trap nettoyer EXIT
trap 'metrique RestaurationTesteeReussie 0; printf "%s ÉCHEC test de restauration (ligne %s)\n" "$(date -u +%FT%TZ)" "$LINENO" >> "$RAPPORT"; echec "ligne $LINENO : « $BASH_COMMAND »"' ERR

# ── 1. La sauvegarde à tester ────────────────────────────────────────────────────────────────────
if [ -n "${1:-}" ]; then
  DUMP="$(readlink -f "$1")"
  ARCHIVE="$(ls "$(dirname "$DUMP")"/ikan-veille-"$(basename "$DUMP" | sed -E 's/^ikan-db-(.*)\.dump$/\1/')".tar.gz 2>/dev/null || true)"
  SOURCE="fichier local $DUMP"
else
  [ -n "$BUCKET" ] || echec "IKAN_S3_BUCKET absent : indiquez un fichier, ou configurez $CONFIG."
  CLE="$(aws s3 ls "s3://$BUCKET/quotidien/" --recursive | awk '{print $4}' | grep -E 'ikan-db-.*\.dump$' | sort | tail -1)"
  [ -n "$CLE" ] || echec "aucune sauvegarde trouvée dans s3://$BUCKET/quotidien/"
  PREFIXE="$(dirname "$CLE")"; HORO="$(basename "$CLE" | sed -E 's/^ikan-db-(.*)\.dump$/\1/')"
  for f in "ikan-db-$HORO.dump" "ikan-$HORO.manifeste.json" "ikan-veille-$HORO.tar.gz"; do
    aws s3 cp --only-show-errors "s3://$BUCKET/$PREFIXE/$f" "$TRAVAIL/$f" || [ "$f" = "ikan-veille-$HORO.tar.gz" ]
  done
  DUMP="$TRAVAIL/ikan-db-$HORO.dump"
  ARCHIVE="$([ -f "$TRAVAIL/ikan-veille-$HORO.tar.gz" ] && echo "$TRAVAIL/ikan-veille-$HORO.tar.gz" || true)"
  SOURCE="s3://$BUCKET/$CLE"
fi
AGE_H=$(( ( $(date +%s) - $(stat -c %Y "$DUMP") ) / 3600 ))
journal "sauvegarde testée : $SOURCE"
DUREE_TELECHARGEMENT=$(( SECONDS - DEBUT ))

# ── 2. Base et rôle jetables ─────────────────────────────────────────────────────────────────────
MOT_DE_PASSE="$(python3 -I -c 'import secrets; print(secrets.token_urlsafe(32))')"
admin -d postgres >/dev/null <<< "CREATE ROLE \"$ROLE\" LOGIN PASSWORD '$MOT_DE_PASSE'"   # par l'entrée standard : absent de « ps »
admin -d postgres -c "CREATE DATABASE \"$BASE\" OWNER \"$ROLE\"" >/dev/null
# Objets propres à Supabase qu'un fichier de sauvegarde peut citer (politiques RLS, extensions) : recréés à vide si besoin.
SQL_COMPLET="$TRAVAIL/apercu.sql"
pg_restore --no-owner --no-privileges --schema-only --file="$SQL_COMPLET" "$DUMP"
for r in anon authenticated service_role; do
  if grep -qE "\\b$r\\b" "$SQL_COMPLET" && [ "$(admin -A -t -d postgres -c "SELECT count(*) FROM pg_roles WHERE rolname='$r'")" = "0" ]; then
    admin -d postgres -c "CREATE ROLE \"$r\" NOLOGIN" >/dev/null && ROLES_CREES+=("$r")
  fi
done
if grep -q 'extensions\.' "$SQL_COMPLET"; then
  admin -d "$BASE" -c "CREATE SCHEMA IF NOT EXISTS extensions" >/dev/null
  for e in '"uuid-ossp"' pgcrypto; do admin -d "$BASE" -c "CREATE EXTENSION IF NOT EXISTS $e WITH SCHEMA extensions" >/dev/null 2>&1 || journal "avertissement : extension $e indisponible (paquet postgresqlNN-contrib ?)"; done
fi
admin -d "$BASE" -c "ALTER SCHEMA public OWNER TO \"$ROLE\"" >/dev/null

# ── 3. Restauration chronométrée ─────────────────────────────────────────────────────────────────
DEBUT_RESTAURATION=$SECONDS
export IKAN_CIBLE_DATABASE_URL="postgresql://$ROLE:$MOT_DE_PASSE@127.0.0.1:${IKAN_TEST_PG_PORT:-5432}/$BASE?sslmode=disable"
unset MOT_DE_PASSE
if [ -n "$ARCHIVE" ]; then
  bash "$ICI/restaurer.sh" "$DUMP" "$ARCHIVE" "$TRAVAIL/veille" | tee "$TRAVAIL/sortie.txt"
else
  bash "$ICI/restaurer.sh" "$DUMP" | tee "$TRAVAIL/sortie.txt"
fi
unset IKAN_CIBLE_DATABASE_URL
DUREE_RESTAURATION=$(( SECONDS - DEBUT_RESTAURATION ))

# ── 4. Comparaison avec le manifeste ─────────────────────────────────────────────────────────────
MANIFESTE="$(dirname "$DUMP")/$(basename "$DUMP" | sed -E 's/^ikan-db-(.*)\.dump$/ikan-\1.manifeste.json/')"
if [ -r "$MANIFESTE" ]; then
  attendues="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["base"]["tables"])' "$MANIFESTE")"
  restaurees="$(grep -cE '^   [a-z_0-9]+ +[0-9]+ ligne' "$TRAVAIL/sortie.txt" || true)"
  [ "$restaurees" = "$attendues" ] || echec "$restaurees table(s) restaurée(s) pour $attendues annoncée(s) par le manifeste."
fi
grep -q 'RESTAURATION RÉUSSIE' "$TRAVAIL/sortie.txt" || echec "restaurer.sh n'a pas confirmé la réussite."
RESUME="$(grep 'RESTAURATION RÉUSSIE' "$TRAVAIL/sortie.txt" | sed -E 's/.*RESTAURATION RÉUSSIE : //')"

# ── 5-6. Compte rendu (le nettoyage est fait par le trap EXIT) ────────────────────────────────────
TOTAL=$(( SECONDS - DEBUT ))
LIGNE="$(date -u +%FT%TZ) RÉUSSI source=$SOURCE age=${AGE_H}h telechargement=${DUREE_TELECHARGEMENT}s restauration=${DUREE_RESTAURATION}s total=${TOTAL}s ($RESUME)"
echo "$LIGNE" >> "$RAPPORT"
metrique RestaurationTesteeReussie 1
metrique RestaurationDureeSecondes "$DUREE_RESTAURATION"
journal "TEST DE RESTAURATION RÉUSSI : restauration ${DUREE_RESTAURATION} s, total ${TOTAL} s, sauvegarde vieille de ${AGE_H} h"
journal "compte rendu ajouté à $RAPPORT ; base et rôle temporaires supprimés"
