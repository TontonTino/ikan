#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────────────────────
# Déploiement IKAN AI sur le serveur EC2, à lancer SUR le serveur (par GitHub Actions ou à la main) :
#
#     bash /home/ec2-user/ikan/scripts/deployer-ec2.sh
#
# Ce qu'il fait, dans l'ordre, et s'arrête à la première erreur :
#   1. récupère la dernière version de main (refuse si des fichiers suivis ont été modifiés sur le serveur) ;
#   2. met à jour les dépendances Python (API, YAM, veille) et applique les migrations (API, YAM) ;
#   3. construit le formulaire client et le dashboard ;
#   4. publie le dashboard dans /var/www/ikan-dashboard (la version précédente reste dans ikan-dashboard.precedent) ;
#   5. relance les services systemd et vérifie que chacun répond sur /health AVEC le commit attendu.
#
# Traçabilité : la version déployée (commit, date, auteur, exécution GitHub) est écrite dans .ikan-version.json (lue par chaque
# /health et par /version.json du dashboard) et ajoutée à /var/log/ikan/deploiements.log.
#
# Retour arrière (RUNBOOK, « Revenir en arrière ») : IKAN_COMMIT_CIBLE=<commit> déploie un commit DÉJÀ passé par main (PR + tests),
# en sautant les migrations (jamais annulées automatiquement). Depuis GitHub : Actions → Déployer → Run workflow → champ « commit ».
#
# Secrets : aucun ici. Les builds lisent les fichiers .env déjà présents sur le serveur
# (apps/client/.env*, apps/dashboard/.env.production) ; les services gardent leur configuration systemd.
# Le site vitrine (ikan-site-api, /var/www/ikan-site) n'est jamais touché.
#
# Démonstration publique (docs/demo-publique.md) : SEULEMENT si elle est installée (unité ikan-api-demo présente), le même code
# est aussi migré, construit (dashboard de démo, /var/www/ikan-demo-dashboard) et relancé pour demo.ikanai.bf. Sa configuration
# est lue dans /home/ec2-user/ikan-demo/ (api.env, agent.env, dashboard.env). Sans démo installée, rien ne change.
# ──────────────────────────────────────────────────────────────────────────────────────────────
set -Eeuo pipefail

RACINE="${IKAN_RACINE:-/home/ec2-user/ikan}"
BRANCHE="${IKAN_BRANCHE:-main}"
DOSSIER_DASHBOARD="${IKAN_DOSSIER_DASHBOARD:-/var/www/ikan-dashboard}"
SERVICES_PYTHON=(api agent veille)          # dossiers apps/<nom>, chacun avec son .venv
SERVICES_SYSTEMD=(ikan-api ikan-agent ikan-veille ikan-client)
DOSSIER_DEMO="${IKAN_DOSSIER_DEMO:-/home/ec2-user/ikan-demo}"
DOSSIER_DASHBOARD_DEMO="${IKAN_DOSSIER_DASHBOARD_DEMO:-/var/www/ikan-demo-dashboard}"
COMMIT_CIBLE="${IKAN_COMMIT_CIBLE:-}"                      # vide : dernier commit de main ; sinon retour arrière
DEPLOYE_PAR="${IKAN_DEPLOYE_PAR:-manuel:$(id -un)}"
EXECUTION="${IKAN_EXECUTION:-}"
JOURNAL_DEPLOIEMENTS="${IKAN_JOURNAL_DEPLOIEMENTS:-/var/log/ikan/deploiements.log}"
DEMO=0
if systemctl cat ikan-api-demo >/dev/null 2>&1; then DEMO=1; SERVICES_SYSTEMD+=(ikan-api-demo ikan-agent-demo); fi

etape() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
echec() { printf '\n\033[31mÉCHEC : %s\033[0m\n' "$*" >&2; exit 1; }
trap 'echec "ligne $LINENO : « $BASH_COMMAND »"' ERR

# Valeurs venues de l'extérieur (GitHub) : format strict, sinon refus (elles finissent dans un fichier JSON et un journal).
[ -z "$COMMIT_CIBLE" ] || [[ "$COMMIT_CIBLE" =~ ^[0-9a-f]{7,40}$ ]] || echec "IKAN_COMMIT_CIBLE invalide (attendu : hash hexadécimal de 7 à 40 caractères)."
[[ "$DEPLOYE_PAR" =~ ^[A-Za-z0-9:._@-]{1,100}$ ]] || echec "IKAN_DEPLOYE_PAR invalide."
[ -z "$EXECUTION" ] || [[ "$EXECUTION" =~ ^https://github\.com/[A-Za-z0-9_./-]{1,200}$ ]] || echec "IKAN_EXECUTION invalide."

# Inscrit une ligne dans le journal des déploiements (qui, quand, quel commit, résultat). Ne bloque jamais le déploiement.
journaliser() {
  sudo install -d -m 755 "$(dirname "$JOURNAL_DEPLOIEMENTS")" 2>/dev/null || true
  printf '%s %s %s→%s par=%s %s\n' "$(date -u +%FT%TZ)" "$1" "${AVANT:-?}" "${APRES:-?}" "$DEPLOYE_PAR" "${EXECUTION:-}" \
    | sudo tee -a "$JOURNAL_DEPLOIEMENTS" >/dev/null 2>&1 || true
}

# Node vient de nvm sur ce serveur : on le charge pour une session non interactive (SSM, SSH sans terminal).
export NVM_DIR="${NVM_DIR:-$HOME/.nvm}"
# shellcheck disable=SC1091
[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh" >/dev/null
command -v node >/dev/null || echec "node introuvable (nvm non chargé ?)"

cd "$RACINE"

if [ -n "$COMMIT_CIBLE" ]; then etape "1/5 Code : RETOUR ARRIÈRE vers $COMMIT_CIBLE"; else etape "1/5 Code : dernière version de $BRANCHE"; fi
if ! git diff --quiet || ! git diff --cached --quiet; then
  git status --short
  echec "des fichiers suivis par git ont été modifiés sur le serveur : rien n'est déployé (voir la liste ci-dessus)."
fi
AVANT="$(git rev-parse --short HEAD)"
git fetch --quiet origin "$BRANCHE"
if [ -n "$COMMIT_CIBLE" ]; then
  # Seul un commit déjà présent dans main (donc relu et testé) peut être remis en ligne.
  git merge-base --is-ancestor "$COMMIT_CIBLE" "origin/$BRANCHE" 2>/dev/null \
    || echec "le commit $COMMIT_CIBLE n'appartient pas à l'historique de $BRANCHE : refusé."
  git checkout --quiet --detach "$COMMIT_CIBLE"
else
  git checkout --quiet "$BRANCHE"
  git merge --ff-only --quiet "origin/$BRANCHE"
fi
APRES="$(git rev-parse --short HEAD)"
APRES_COMPLET="$(git rev-parse HEAD)"
echo "Version : $AVANT → $APRES (par $DEPLOYE_PAR)"
git log --oneline "$AVANT..$APRES" 2>/dev/null | head -20 || true
trap 'journaliser ÉCHEC; echec "ligne $LINENO : « $BASH_COMMAND »"' ERR

# Version déployée, lue par chaque /health au redémarrage (fichier ignoré par git, écrit d'un coup).
DEPLOYE_LE="$(date -u +%FT%TZ)"
printf '{"commit": "%s", "deploye_le": "%s", "deploye_par": "%s", "execution": "%s", "retour_arriere": %s}\n' \
  "$APRES_COMPLET" "$DEPLOYE_LE" "$DEPLOYE_PAR" "$EXECUTION" "$([ -n "$COMMIT_CIBLE" ] && echo true || echo false)" \
  > "$RACINE/.ikan-version.json.nouveau"
mv "$RACINE/.ikan-version.json.nouveau" "$RACINE/.ikan-version.json"

etape "2/5 Python : dépendances et migrations"
for app in "${SERVICES_PYTHON[@]}"; do
  venv="$RACINE/apps/$app/.venv"
  [ -x "$venv/bin/pip" ] || echec "environnement Python manquant : $venv"
  echo "-- $app"
  "$venv/bin/pip" install --quiet --disable-pip-version-check -r "$RACINE/apps/$app/requirements.txt"
  if [ -n "$COMMIT_CIBLE" ] && [ -f "$RACINE/apps/$app/alembic.ini" ]; then
    echo "   retour arrière : migrations NON appliquées (et jamais annulées automatiquement). Le schéma de la base reste celui"
    echo "   de la version la plus récente : vérifiez que l'ancien code le supporte (RUNBOOK, « Revenir en arrière »)."
  elif [ -f "$RACINE/apps/$app/alembic.ini" ]; then
    # Même configuration que le service (APP_ENV=production, DATABASE_URL…) : on la lit dans son unité systemd,
    # sans jamais l'afficher. Le démarrage de l'API applique aussi la garde de production avec APP_ENV.
    unite="ikan-$app"
    (
      cd "$RACINE/apps/$app"
      # Variables « Environment= » de l'unité, puis fichier « EnvironmentFile= » lu ligne à ligne : CLÉ=VALEUR exportée
      # telle quelle, guillemets retirés, JAMAIS exécutée (un .env n'est pas un script) ni affichée.
      # shellcheck disable=SC2163  # export de la ligne « CLÉ=VALEUR » elle-même, voulu
      while IFS= read -r ligne; do [[ "$ligne" == *=* ]] && export "$ligne"; done < <(systemctl show "$unite" -p Environment --value | tr ' ' '\n')
      fichier_env="$(systemctl show "$unite" -p EnvironmentFiles --value 2>/dev/null | awk '{print $1}' || true)"
      # Le fichier est root:root 600 (installer-serveur.sh) : lu par sudo quand ec2-user ne peut pas le lire. Sans lui, la
      # migration partirait SANS la configuration de production (échec du 1er janvier 2027, reconstruction du serveur).
      if [ -n "$fichier_env" ] && sudo test -r "$fichier_env"; then
        while IFS= read -r ligne || [ -n "$ligne" ]; do
          ligne="${ligne%$'\r'}"
          [[ "$ligne" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] || continue
          cle="${BASH_REMATCH[2]}"; valeur="${BASH_REMATCH[3]}"
          if [[ "$valeur" =~ ^\"(.*)\"$ ]] || [[ "$valeur" =~ ^\'(.*)\'$ ]]; then valeur="${BASH_REMATCH[1]}"; fi
          export "$cle=$valeur"
        done < <(if [ -r "$fichier_env" ]; then cat "$fichier_env"; else sudo cat "$fichier_env"; fi)
      elif [ -n "$fichier_env" ]; then
        echec "configuration illisible, même par sudo : $fichier_env (migration non lancée)"
      fi
      "$venv/bin/alembic" upgrade head
    )
  fi
done

if [ "$DEMO" -eq 1 ] && [ -z "$COMMIT_CIBLE" ]; then
  # Démonstration : mêmes migrations, sur SA base (configuration lue sans exécution ni affichage, comme ci-dessus).
  for app in api agent; do
    echo "-- $app (démonstration)"
    (
      fichier_env="$DOSSIER_DEMO/$app.env"
      [ -r "$fichier_env" ] || echec "configuration de la démonstration introuvable : $fichier_env"
      while IFS= read -r ligne || [ -n "$ligne" ]; do
        ligne="${ligne%$'\r'}"
        [[ "$ligne" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] || continue
        cle="${BASH_REMATCH[2]}"; valeur="${BASH_REMATCH[3]}"
        if [[ "$valeur" =~ ^\"(.*)\"$ ]] || [[ "$valeur" =~ ^\'(.*)\'$ ]]; then valeur="${BASH_REMATCH[1]}"; fi
        export "$cle=$valeur"
      done < "$fichier_env"
      cd "$RACINE/apps/$app" && "$RACINE/apps/$app/.venv/bin/alembic" upgrade head
    )
  done
fi

etape "3/5 Builds : formulaire client et dashboard"
( cd "$RACINE/apps/client" && npm ci --no-audit --no-fund --loglevel=error && npm run build --silent )
( cd "$RACINE/apps/dashboard" && npm ci --no-audit --no-fund --loglevel=error && npm run build --silent )
[ -f "$RACINE/apps/dashboard/dist/index.html" ] || echec "le build du dashboard n'a pas produit dist/index.html"
if [ "$DEMO" -eq 1 ]; then
  # Dashboard de démonstration : même code, adresses de demo.ikanai.bf (l'environnement passe avant les fichiers .env de Vite).
  (
    [ -r "$DOSSIER_DEMO/dashboard.env" ] || echec "configuration introuvable : $DOSSIER_DEMO/dashboard.env"
    while IFS= read -r ligne || [ -n "$ligne" ]; do
      ligne="${ligne%$'\r'}"
      [[ "$ligne" =~ ^[[:space:]]*(VITE_[A-Z0-9_]*)=(.*)$ ]] || continue
      cle="${BASH_REMATCH[1]}"; valeur="${BASH_REMATCH[2]}"
      if [[ "$valeur" =~ ^\"(.*)\"$ ]] || [[ "$valeur" =~ ^\'(.*)\'$ ]]; then valeur="${BASH_REMATCH[1]}"; fi
      export "$cle=$valeur"
    done < "$DOSSIER_DEMO/dashboard.env"
    cd "$RACINE/apps/dashboard" && npx vite build --outDir dist-demo --emptyOutDir --logLevel error
  )
  [ -f "$RACINE/apps/dashboard/dist-demo/index.html" ] || echec "le build du dashboard de démonstration n'a pas produit dist-demo/index.html"
fi

etape "4/5 Dashboard : publication dans $DOSSIER_DASHBOARD"
PRECEDENT="${DOSSIER_DASHBOARD}.precedent"
NOUVEAU="${DOSSIER_DASHBOARD}.nouveau"
# Copie complète à côté, puis échange des dossiers : jamais de site à moitié copié (pas besoin de rsync).
sudo rm -rf "$NOUVEAU" "$PRECEDENT"
sudo cp -r "$RACINE/apps/dashboard/dist" "$NOUVEAU"
# Version publique du dashboard (commit court et date seulement) : https://app.ikanai.bf/version.json
printf '{"commit": "%s", "deploye_le": "%s"}\n' "$APRES" "$DEPLOYE_LE" | sudo tee "$NOUVEAU/version.json" >/dev/null
sudo chmod -R a+rX "$NOUVEAU"
if [ -d "$DOSSIER_DASHBOARD" ]; then sudo mv "$DOSSIER_DASHBOARD" "$PRECEDENT"; fi
sudo mv "$NOUVEAU" "$DOSSIER_DASHBOARD"
echo "Version précédente gardée dans $PRECEDENT"
if [ "$DEMO" -eq 1 ]; then
  sudo rm -rf "${DOSSIER_DASHBOARD_DEMO}.nouveau"
  sudo cp -r "$RACINE/apps/dashboard/dist-demo" "${DOSSIER_DASHBOARD_DEMO}.nouveau"
  printf '{"commit": "%s", "deploye_le": "%s"}\n' "$APRES" "$DEPLOYE_LE" | sudo tee "${DOSSIER_DASHBOARD_DEMO}.nouveau/version.json" >/dev/null
  sudo chmod -R a+rX "${DOSSIER_DASHBOARD_DEMO}.nouveau"
  sudo rm -rf "$DOSSIER_DASHBOARD_DEMO" && sudo mv "${DOSSIER_DASHBOARD_DEMO}.nouveau" "$DOSSIER_DASHBOARD_DEMO"
  echo "Dashboard de démonstration publié dans $DOSSIER_DASHBOARD_DEMO"
fi

etape "5/5 Services : redémarrage et vérification de la version en ligne"
# Port d'écoute d'un service : option --port de ExecStart, sinon variable PORT de sa configuration.
port_du_service() {
  local p
  p="$(systemctl show "$1" -p ExecStart --value | grep -oE -- '--port[ =][0-9]+' | grep -oE '[0-9]+' | head -1 || true)"
  [ -n "$p" ] || p="$(systemctl show "$1" -p Environment --value | tr ' ' '\n' | sed -n 's/^PORT=//p' | head -1)"
  if [ -z "$p" ]; then
    local f; f="$(systemctl show "$1" -p EnvironmentFiles --value 2>/dev/null | awk '{print $1}')"
    [ -n "$f" ] && [ -r "$f" ] && p="$(sed -nE 's/^[[:space:]]*(export[[:space:]]+)?PORT=["'"'"']?([0-9]+).*/\2/p' "$f" | head -1)"
  fi
  printf '%s' "$p"
}
sudo systemctl restart "${SERVICES_SYSTEMD[@]}"
probleme=0
for s in "${SERVICES_SYSTEMD[@]}"; do
  port="$(port_du_service "$s")"
  commit=""
  for _ in $(seq 1 15); do                                  # jusqu'à 30 s pour démarrer
    if [ -n "$port" ]; then
      # « absent » : le service répond mais n'expose pas encore sa version (commit antérieur à cette fonction, retour arrière).
      commit="$(curl -sf -m 5 "http://127.0.0.1:$port/health" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("commit") or "absent")' 2>/dev/null || true)"
      [ "$commit" = "$APRES" ] && break
      [ -n "$COMMIT_CIBLE" ] && [ "$commit" = "absent" ] && break
    elif systemctl is-active --quiet "$s"; then
      break
    fi
    sleep 2
  done
  if ! systemctl is-active --quiet "$s"; then
    echo "KO   $s (arrêté)"; sudo journalctl -u "$s" -n 20 --no-pager || true; probleme=1
  elif [ -z "$port" ]; then
    echo "ok   $s (actif ; port inconnu, version non vérifiée)"
  elif [ "$commit" = "$APRES" ]; then
    echo "ok   $s (port $port, /health → commit $commit)"
  elif [ -n "$COMMIT_CIBLE" ] && [ "$commit" = "absent" ]; then
    echo "ok   $s (port $port, répond ; ce commit ancien n'affiche pas encore sa version)"
  else
    echo "KO   $s (port $port, /health → commit « ${commit:-sans réponse} », attendu $APRES)"; sudo journalctl -u "$s" -n 20 --no-pager || true; probleme=1
  fi
done
en_ligne="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("commit",""))' "$DOSSIER_DASHBOARD/version.json" 2>/dev/null || true)"
if [ "$en_ligne" = "$APRES" ]; then echo "ok   dashboard ($DOSSIER_DASHBOARD/version.json → commit $en_ligne)"; else echo "KO   dashboard (version.json → « $en_ligne »)"; probleme=1; fi

if [ "$probleme" -ne 0 ]; then
  journaliser ÉCHEC
  echec "au moins un service ne répond pas avec la bonne version (journal ci-dessus). Version précédente : $AVANT.
Retour arrière : GitHub → Actions → Déployer → Run workflow, commit = $AVANT   (ou sur le serveur : IKAN_COMMIT_CIBLE=$AVANT bash $RACINE/scripts/deployer-ec2.sh)"
fi

journaliser RÉUSSI
printf '\n\033[32mDéploiement terminé : %s → %s (par %s)\033[0m\n' "$AVANT" "$APRES" "$DEPLOYE_PAR"
