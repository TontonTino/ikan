#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────────────────────
# Restaure une sauvegarde IKAN AI (scripts/ops/sauvegarder.sh) dans une base CIBLE, puis vérifie le résultat.
#
#     IKAN_CIBLE_DATABASE_URL='postgresql://…' bash scripts/ops/restaurer.sh FICHIER.dump [ARCHIVE_VEILLE.tar.gz DOSSIER_VEILLE]
#
# L'adresse cible est lue dans une variable d'environnement, jamais en argument (sinon elle serait visible dans « ps »).
# Pour éviter qu'elle reste dans l'historique du terminal, saisissez-la avec : read -rs IKAN_CIBLE_DATABASE_URL && export IKAN_CIBLE_DATABASE_URL
#
# Garde-fous :
#  - si un manifeste accompagne le fichier, son empreinte SHA-256 est vérifiée avant toute connexion ;
#  - la base cible doit être VIDE (aucune table dans public), sauf IKAN_RESTAURATION_ECRASER=oui ;
#  - la base de PRODUCTION est refusée. Seule exception, un sinistre : IKAN_AUTORISER_PRODUCTION=oui posée dans le terminal ET
#    la phrase de confirmation tapée à la main. La procédure normale de sinistre restaure dans une base NEUVE (RUNBOOK) ;
#  - tout se fait en UNE transaction : en cas d'erreur, la cible reste telle qu'elle était.
# ──────────────────────────────────────────────────────────────────────────────────────────────
set -Eeuo pipefail
umask 077
IKAN_SCRIPT=restauration
# shellcheck source=scripts/ops/commun.sh
. "$(dirname "$(readlink -f "$0")")/commun.sh"
trap 'echec "ligne $LINENO : « $BASH_COMMAND »"' ERR

DUMP="${1:-}"; ARCHIVE_VEILLE="${2:-}"; DOSSIER_VEILLE="${3:-}"
[ -n "$DUMP" ] && [ -r "$DUMP" ] || echec "usage : IKAN_CIBLE_DATABASE_URL=… $0 FICHIER.dump [ARCHIVE_VEILLE.tar.gz DOSSIER_VEILLE]"
[ -n "${IKAN_CIBLE_DATABASE_URL:-}" ] || echec "IKAN_CIBLE_DATABASE_URL n'est pas définie."
DEBUT=$SECONDS

# ── Intégrité du fichier (avant toute connexion) ─────────────────────────────────────────────────
MANIFESTE="$(dirname "$DUMP")/$(basename "$DUMP" | sed -E 's/^ikan-db-(.*)\.dump$/ikan-\1.manifeste.json/')"
if [ -r "$MANIFESTE" ] && [ "$MANIFESTE" != "$DUMP" ]; then
  attendu="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["base"]["sha256"])' "$MANIFESTE")"
  [ "$(sha256sum "$DUMP" | cut -d' ' -f1)" = "$attendu" ] || echec "empreinte SHA-256 différente du manifeste : fichier abîmé ou modifié."
  journal "empreinte SHA-256 conforme au manifeste"
else
  journal "avertissement : pas de manifeste à côté du fichier, empreinte non vérifiée"
fi
pg_restore --list "$DUMP" >/dev/null || echec "fichier illisible par pg_restore."

# ── Cible ────────────────────────────────────────────────────────────────────────────────────────
if est_production "$IKAN_CIBLE_DATABASE_URL"; then
  [ "${IKAN_AUTORISER_PRODUCTION:-}" = "oui" ] || echec "la cible est la base de PRODUCTION. Refusé, aucune connexion ouverte. Restaurez dans une base neuve (RUNBOOK, « Restaurer la base »)."
  [ -t 0 ] || echec "restauration en production : confirmation interactive obligatoire."
  read -r -p "Tapez exactement « RESTAURER LA PRODUCTION » pour écraser les données réelles : " phrase
  [ "$phrase" = "RESTAURER LA PRODUCTION" ] || echec "confirmation incorrecte, rien n'a été modifié."
fi
exporter_pg "$IKAN_CIBLE_DATABASE_URL"
unset IKAN_CIBLE_DATABASE_URL

V_SERVEUR="$(version_serveur_pg)" || echec "connexion à la base cible impossible (hôte $PGHOST)."
V_FICHIER="$(pg_restore --list "$DUMP" | sed -nE 's/^;[[:space:]]+Dumped by pg_dump version: ([0-9]+).*/\1/p' | head -1)"
[ "$(version_client_pg pg_restore)" -ge "${V_FICHIER:-0}" ] \
  || echec "pg_restore $(version_client_pg pg_restore) est plus ancien que le pg_dump $V_FICHIER qui a produit le fichier : installez postgresql${V_FICHIER}."
NB_EXISTANTES="$(psql -X -A -t -c "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'")"
if [ "$NB_EXISTANTES" -gt 0 ] && [ "${IKAN_RESTAURATION_ECRASER:-}" != "oui" ]; then
  echec "la base cible contient déjà $NB_EXISTANTES table(s). Utilisez une base vide, ou IKAN_RESTAURATION_ECRASER=oui si c'est voulu."
fi
journal "cible : PostgreSQL $V_SERVEUR sur $PGHOST, base $PGDATABASE ($NB_EXISTANTES table(s) avant)"

# ── Restauration, en une transaction ─────────────────────────────────────────────────────────────
# Le schéma public est vidé puis recréé dans la même transaction que les données : tout ou rien.
# Les objets propres à Supabase (rôles anon/authenticated, schéma extensions) doivent exister sur la cible : voir tester-restauration.sh.
{
  printf 'SET client_min_messages = warning;\nDROP SCHEMA IF EXISTS public CASCADE;\nCREATE SCHEMA public;\n'
  # Le fichier peut recréer lui-même le schéma public (selon la version de pg_dump) : ligne retirée, il existe déjà.
  pg_restore --no-owner --no-privileges --file=- "$DUMP" | grep -vE '^CREATE SCHEMA public;$|^COMMENT ON SCHEMA public IS'
} | psql -X --quiet --no-psqlrc --single-transaction -v ON_ERROR_STOP=1 >/dev/null
DUREE_BASE=$(( SECONDS - DEBUT ))

# ── Vérification : chaque table du fichier existe, avec son nombre de lignes ──────────────────────
journal "restauration de la base en ${DUREE_BASE} s ; contrôle des tables :"
mapfile -t TABLES < <(pg_restore --list "$DUMP" | awk '$4=="TABLE" && $5=="DATA" && $6=="public" {print $7}' | sort -u)
TOTAL=0; MANQUANTES=0
for t in "${TABLES[@]}"; do
  if n="$(psql -X -A -t -c "SELECT count(*) FROM public.\"$t\"" 2>/dev/null)"; then
    printf '   %-34s %8s ligne(s)\n' "$t" "$n"; TOTAL=$(( TOTAL + n ))
  else
    printf '   %-34s MANQUANTE\n' "$t"; MANQUANTES=$(( MANQUANTES + 1 ))
  fi
done
[ "$MANQUANTES" -eq 0 ] || echec "$MANQUANTES table(s) absente(s) après restauration."
for vt in alembic_version $(psql -X -A -t -c "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename LIKE 'alembic_version%' AND tablename <> 'alembic_version'"); do
  v="$(psql -X -A -t -c "SELECT string_agg(version_num, ',') FROM public.\"$vt\"" 2>/dev/null || echo absente)"
  journal "version du schéma ($vt) : ${v:-vide}"
done

# ── Fichiers de la veille (facultatif) ───────────────────────────────────────────────────────────
if [ -n "$ARCHIVE_VEILLE" ]; then
  [ -n "$DOSSIER_VEILLE" ] || echec "DOSSIER_VEILLE manquant pour l'archive de veille."
  install -d -m 700 "$DOSSIER_VEILLE"
  # L'archive contient les chemins du serveur sans « / » initial (home/ec2-user/ikan/apps/veille/…), replacés sous DOSSIER_VEILLE.
  tar --extract --gzip --file="$ARCHIVE_VEILLE" --directory="$DOSSIER_VEILLE" --no-same-owner
  journal "veille : $(find "$DOSSIER_VEILLE" -type f | wc -l) fichier(s) restauré(s) dans $DOSSIER_VEILLE"
  journal "rappel : les jetons de state/pages.json ne se lisent qu'avec la MÊME VEILLE_TOKEN_ENCRYPTION_KEY (coffre de secrets)"
fi

journal "RESTAURATION RÉUSSIE : ${#TABLES[@]} tables, $TOTAL lignes, $(( SECONDS - DEBUT )) s au total"
