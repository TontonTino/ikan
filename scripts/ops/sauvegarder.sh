#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────────────────────
# Sauvegarde IKAN AI : base de production + fichiers de la veille, envoyés HORS du serveur (S3, chiffré au repos).
# Lancé deux fois par jour par ikan-sauvegarde.timer (deploy/systemd/), ou à la main :
#
#     sudo systemctl start ikan-sauvegarde        # recommandé (même environnement que le lancement automatique)
#     sudo bash scripts/ops/sauvegarder.sh        # équivalent direct
#
# Étapes (arrêt à la première erreur, métrique d'échec envoyée à CloudWatch) :
#   1. base : pg_dump du schéma public (format « custom », compressé), en lecture seule ;
#   2. contrôle : le fichier se relit (pg_restore --list), contient des tables, et n'a pas fondu par rapport à la veille ;
#   3. veille : archive des dossiers data/ (feedback_store) et state/ (page_store, jetons CHIFFRÉS) ;
#   4. manifeste : empreintes SHA-256, tailles, versions ;
#   5. envoi vers S3 (quotidien/, et mensuel/ le 1er du mois), puis vérification de la taille reçue ;
#   6. copies locales de plus de IKAN_SAUVEGARDE_RETENTION_LOCALE_JOURS jours supprimées (seulement nos fichiers).
#
# Configuration : /etc/ikan/sauvegarde.env (root, chmod 600), modèle deploy/config/sauvegarde.env.exemple.
# L'adresse de la base vient de SAUVEGARDE_DATABASE_URL (compte en lecture seule, recommandé) ou, à défaut, de la configuration
# du service ikan-api, puis de apps/api/.env (là où l'API la lit sur le serveur actuel). Elle n'est jamais affichée ni passée en argument (voir commun.sh).
# Accès S3 : rôle IAM de l'instance (aucune clé sur le serveur), droits limités par infra/aws/sauvegardes.yaml.
# ──────────────────────────────────────────────────────────────────────────────────────────────
set -Eeuo pipefail
umask 077
IKAN_SCRIPT=sauvegarde
# shellcheck source=scripts/ops/commun.sh
. "$(dirname "$(readlink -f "$0")")/commun.sh"

CONFIG="${IKAN_SAUVEGARDE_CONFIG:-/etc/ikan/sauvegarde.env}"
charger_env "$CONFIG" '^(IKAN_|AWS_REGION$|SAUVEGARDE_DATABASE_URL$)' || journal "pas de fichier $CONFIG : valeurs par défaut"

DOSSIER="${IKAN_SAUVEGARDE_DOSSIER:-/var/backups/ikan}"
RETENTION_LOCALE="${IKAN_SAUVEGARDE_RETENTION_LOCALE_JOURS:-3}"
SEUIL_FONTE="${IKAN_SAUVEGARDE_SEUIL_FONTE_POURCENT:-50}"   # échec si la sauvegarde pèse moins de 50 % de la précédente
BUCKET="${IKAN_S3_BUCKET:-}"
LOCALE_SEULEMENT="${IKAN_SAUVEGARDE_LOCALE_SEULEMENT:-non}"  # « oui » : pas d'envoi S3 (tests uniquement)
RACINE="${IKAN_RACINE:-/home/ec2-user/ikan}"
UNITE_API="${IKAN_UNITE_API:-ikan-api}"
UNITE_VEILLE="${IKAN_UNITE_VEILLE:-ikan-veille}"
export AWS_REGION="${AWS_REGION:-}"

trap 'metrique SauvegardeReussie 0; echec "ligne $LINENO : « $BASH_COMMAND »"' ERR

[ "$LOCALE_SEULEMENT" = "oui" ] || [ -n "$BUCKET" ] || echec "IKAN_S3_BUCKET absent de $CONFIG : une sauvegarde restée sur le serveur ne protège de rien."
install -d -m 700 "$DOSSIER"
exec 9>"$DOSSIER/.verrou"
flock -n 9 || echec "une autre sauvegarde est déjà en cours."

HORODATAGE="$(date -u +%Y%m%dT%H%M%SZ)"
DUMP="$DOSSIER/ikan-db-$HORODATAGE.dump"
VEILLE="$DOSSIER/ikan-veille-$HORODATAGE.tar.gz"
MANIFESTE="$DOSSIER/ikan-$HORODATAGE.manifeste.json"
DEBUT=$SECONDS

# ── 1. Base ──────────────────────────────────────────────────────────────────────────────────────
ADRESSE="${SAUVEGARDE_DATABASE_URL:-}"
[ -n "$ADRESSE" ] || ADRESSE="$(valeur_service "$UNITE_API" DATABASE_URL)"
[ -n "$ADRESSE" ] || ADRESSE="$(adresse_production)"          # cas réel du serveur : l'API lit apps/api/.env
[ -n "$ADRESSE" ] || ADRESSE="${DATABASE_URL:-}"
[ -n "$ADRESSE" ] || echec "adresse de la base introuvable (SAUVEGARDE_DATABASE_URL, service $UNITE_API, $RACINE/apps/api/.env)."
exporter_pg "$ADRESSE"
unset ADRESSE SAUVEGARDE_DATABASE_URL

V_SERVEUR="$(version_serveur_pg)" || echec "connexion à la base impossible (hôte $PGHOST). Vérifiez réseau, mot de passe et pooler (port 5432)."
V_DUMP="$(version_client_pg pg_dump)"
[ "$V_DUMP" -ge "$V_SERVEUR" ] || echec "pg_dump $V_DUMP est plus ancien que le serveur PostgreSQL $V_SERVEUR : installez postgresql${V_SERVEUR} (dnf install postgresql${V_SERVEUR})."
journal "base : PostgreSQL $V_SERVEUR sur $PGHOST, pg_dump $V_DUMP"

pg_dump --format=custom --compress=9 --no-owner --no-privileges --schema=public \
        --lock-wait-timeout=60000 --file="$DUMP.partiel"
mv "$DUMP.partiel" "$DUMP"

# ── 2. Contrôles ─────────────────────────────────────────────────────────────────────────────────
NB_TABLES="$(pg_restore --list "$DUMP" | grep -c ' TABLE DATA ' || true)"
[ "$NB_TABLES" -gt 0 ] || echec "la sauvegarde ne contient aucune table : base vide ou mauvais schéma ?"
TAILLE_DUMP="$(stat -c %s "$DUMP")"
PRECEDENTE="$(find "$DOSSIER" -maxdepth 1 -name 'ikan-db-*.dump' ! -name "$(basename "$DUMP")" -printf '%T@ %s\n' | sort -n | tail -1 | awk '{print $2}')"
if [ -n "$PRECEDENTE" ] && [ "$PRECEDENTE" -gt 0 ] && [ "${IKAN_SAUVEGARDE_IGNORER_FONTE:-}" != "oui" ]; then
  if [ $(( TAILLE_DUMP * 100 / PRECEDENTE )) -lt "$SEUIL_FONTE" ]; then
    mv "$DUMP" "$DUMP.rejete"   # gardée pour l'enquête, mais plus jamais prise comme référence
    echec "la sauvegarde ($TAILLE_DUMP octets) pèse moins de $SEUIL_FONTE % de la précédente ($PRECEDENTE octets) : données supprimées ? Vérifiez la base avant tout. (Si c'est voulu : IKAN_SAUVEGARDE_IGNORER_FONTE=oui pour une exécution.)"
  fi
fi
journal "base : $NB_TABLES tables, $TAILLE_DUMP octets, relecture OK"

# ── 3. Veille (page_store = state/pages.json, feedback_store = data/feedback/ + state/seen/) ─────
DOSSIER_APP_VEILLE="$RACINE/apps/veille"
resoudre() { case "$1" in /*) printf '%s' "$1" ;; *) printf '%s/%s' "$DOSSIER_APP_VEILLE" "$1" ;; esac; }
DATA_VEILLE="$(resoudre "$(valeur_service "$UNITE_VEILLE" VEILLE_DATA_DIR || true)")"
STATE_VEILLE="$(resoudre "$(valeur_service "$UNITE_VEILLE" VEILLE_STATE_DIR || true)")"
[ "$DATA_VEILLE" = "$DOSSIER_APP_VEILLE/" ] && DATA_VEILLE="$DOSSIER_APP_VEILLE/data"
[ "$STATE_VEILLE" = "$DOSSIER_APP_VEILLE/" ] && STATE_VEILLE="$DOSSIER_APP_VEILLE/state"
ELEMENTS=()
for d in "$DATA_VEILLE" "$STATE_VEILLE"; do [ -d "$d" ] && ELEMENTS+=("$d"); done
if [ "${#ELEMENTS[@]}" -gt 0 ]; then
  # --warning=no-file-changed : un fichier .jsonl peut grandir pendant la copie, la ligne en cours sera dans la suivante.
  # Chemins enregistrés sans le « / » initial (tar -C /) : la restauration les replace sous le dossier de son choix.
  tar --create --gzip --file="$VEILLE.partiel" --directory=/ --warning=no-file-changed "${ELEMENTS[@]#/}" || [ $? -eq 1 ]
  mv "$VEILLE.partiel" "$VEILLE"
  tar --list --gzip --file="$VEILLE" >/dev/null
  journal "veille : $(tar --list --gzip --file="$VEILLE" | grep -vc '/$') fichiers ($(stat -c %s "$VEILLE") octets)"
else
  journal "avertissement : aucun dossier de veille trouvé ($DATA_VEILLE, $STATE_VEILLE)"
  VEILLE=""
fi

# ── 3bis. Autres bases du serveur (ex. site vitrine) : IKAN_SAUVEGARDE_AUTRES_BASES="site=/chemin/vers/.env …" ──────
# Chaque .env est lu sans être exécuté ; seule sa variable DATABASE_URL sert, jamais affichée.
AUTRES=()
for paire in ${IKAN_SAUVEGARDE_AUTRES_BASES:-}; do
  nom="${paire%%=*}"; fichier_env="${paire#*=}"
  [[ "$nom" =~ ^[a-z0-9-]{1,20}$ ]] || echec "nom de base invalide dans IKAN_SAUVEGARDE_AUTRES_BASES : $nom"
  adresse="$( unset DATABASE_URL; charger_env "$fichier_env" '^DATABASE_URL$' && printf '%s' "${DATABASE_URL:-}" )" \
    || echec "fichier illisible pour la base « $nom » : $fichier_env"
  [ -n "$adresse" ] || echec "DATABASE_URL absente de $fichier_env (base « $nom »)."
  exporter_pg "$adresse"; unset adresse
  f="$DOSSIER/ikan-$nom-$HORODATAGE.dump"
  pg_dump --format=custom --compress=9 --no-owner --no-privileges --schema=public --lock-wait-timeout=60000 --file="$f.partiel"
  mv "$f.partiel" "$f"
  n="$(pg_restore --list "$f" | grep -c ' TABLE DATA ' || true)"
  [ "$n" -gt 0 ] || echec "la sauvegarde de la base « $nom » ne contient aucune table."
  AUTRES+=("$f")
  journal "base « $nom » : $n tables, $(stat -c %s "$f") octets, relecture OK"
done

# ── 4. Manifeste ─────────────────────────────────────────────────────────────────────────────────
COMMIT="$(git -C "$RACINE" rev-parse --short HEAD 2>/dev/null || echo inconnu)"
{
  printf '{\n  "horodatage": "%s",\n  "commit_code": "%s",\n  "postgresql_serveur": %s,\n  "pg_dump": %s,\n' \
    "$HORODATAGE" "$COMMIT" "$V_SERVEUR" "$V_DUMP"
  printf '  "base": {"fichier": "%s", "octets": %s, "tables": %s, "sha256": "%s"}' \
    "$(basename "$DUMP")" "$TAILLE_DUMP" "$NB_TABLES" "$(sha256sum "$DUMP" | cut -d' ' -f1)"
  if [ -n "$VEILLE" ]; then
    printf ',\n  "veille": {"fichier": "%s", "octets": %s, "sha256": "%s"}' \
      "$(basename "$VEILLE")" "$(stat -c %s "$VEILLE")" "$(sha256sum "$VEILLE" | cut -d' ' -f1)"
  fi
  for f in "${AUTRES[@]}"; do
    printf ',\n  "%s": {"fichier": "%s", "octets": %s, "sha256": "%s"}' \
      "$(basename "$f" | sed -E 's/^ikan-(.*)-[0-9]{8}T[0-9]{6}Z\.dump$/base_\1/')" "$(basename "$f")" "$(stat -c %s "$f")" "$(sha256sum "$f" | cut -d' ' -f1)"
  done
  printf '\n}\n'
} > "$MANIFESTE"

# ── 5. Envoi hors du serveur ─────────────────────────────────────────────────────────────────────
if [ "$LOCALE_SEULEMENT" = "oui" ]; then
  journal "IKAN_SAUVEGARDE_LOCALE_SEULEMENT=oui : pas d'envoi vers S3 (mode test)"
else
  command -v aws >/dev/null || echec "AWS CLI introuvable."
  PREFIXES=("quotidien/$(date -u +%Y/%m/%d)")
  [ "$(date -u +%d)" = "01" ] && PREFIXES+=("mensuel/$(date -u +%Y/%m)")
  for prefixe in "${PREFIXES[@]}"; do
    for f in "$DUMP" ${VEILLE:+"$VEILLE"} "${AUTRES[@]}" "$MANIFESTE"; do
      cle="$prefixe/$(basename "$f")"
      aws s3 cp --only-show-errors --sse AES256 "$f" "s3://$BUCKET/$cle"
      recu="$(aws s3api head-object --bucket "$BUCKET" --key "$cle" --query ContentLength --output text)"
      [ "$recu" = "$(stat -c %s "$f")" ] || echec "taille reçue par S3 différente pour $cle ($recu octets)."
    done
    journal "envoyé : s3://$BUCKET/$prefixe/"
  done
fi

# ── 6. Rétention locale ──────────────────────────────────────────────────────────────────────────
find "$DOSSIER" -maxdepth 1 -type f \( -name 'ikan-*.dump' -o -name 'ikan-veille-*.tar.gz' -o -name 'ikan-*.manifeste.json' \) \
     -mtime +"$RETENTION_LOCALE" -delete

metrique SauvegardeReussie 1
metrique SauvegardeTailleOctets "$TAILLE_DUMP"
journal "sauvegarde terminée en $(( SECONDS - DEBUT )) s : $(basename "$DUMP")"
