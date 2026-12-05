#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────────────────────
# Tests de scripts/deployer-ec2.sh sans serveur : faux dépôt GitHub (dépôt nu local), faux systemctl/sudo/npm/alembic/curl.
# Vérifie : déploiement normal, version écrite et contrôlée sur /health, journal, RETOUR ARRIÈRE (sans migration),
# refus d'un commit hors de main, refus d'une entrée malformée, échec si un service tourne sur la mauvaise version.
#
#     bash scripts/tests/test-deployer-ec2.sh        (lancé aussi par la CI, job « Scripts d'exploitation »)
# ──────────────────────────────────────────────────────────────────────────────────────────────
set -Eeuo pipefail
SCRIPT="$(readlink -f "$(dirname "$0")/../deployer-ec2.sh")"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
OK=0; KO=0
verifier() { if eval "$2"; then echo "  ok  $1"; OK=$((OK+1)); else echo "  KO  $1"; KO=$((KO+1)); fi; }

# ── Faux outils ──────────────────────────────────────────────────────────────────────────────────
mkdir -p "$T/bin"
cat > "$T/bin/systemctl" <<'EOF'
#!/usr/bin/env bash
case "$1" in
  cat) exit 1 ;;                                   # pas de démo installée
  show)
    unite="$2"; prop="$4"
    case "$prop" in
      ExecStart) case "$unite" in ikan-api) echo "uvicorn --port 8000" ;; ikan-agent) echo "uvicorn --port 8001" ;; ikan-veille) echo "uvicorn --port=8002" ;; *) echo "node serveur.mjs" ;; esac ;;
      Environment) [ "$unite" = ikan-client ] && echo "NODE_ENV=production PORT=4321" || echo "" ;;
      *) echo "" ;;
    esac ;;
  is-active) exit 0 ;;
  restart) shift; echo "$*" >> "$FAUX_JOURNAL_RESTART" ;;
esac
EOF
cat > "$T/bin/sudo" <<'EOF'
#!/usr/bin/env bash
exec "$@"
EOF
cat > "$T/bin/journalctl" <<'EOF'
#!/usr/bin/env bash
echo "(journal de $3)"
EOF
cat > "$T/bin/npm" <<'EOF'
#!/usr/bin/env bash
[ "$1" = run ] && mkdir -p dist && echo '<html></html>' > dist/index.html
exit 0
EOF
cat > "$T/bin/curl" <<'EOF'
#!/usr/bin/env bash
# Simule un service qui lit .ikan-version.json au démarrage (FAUX_COMMIT force une autre valeur ; « absent » : pas de champ).
url="${*: -1}"
if [ -n "${FAUX_COMMIT:-}" ]; then c="$FAUX_COMMIT"; else c="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["commit"][:7])' "$FAUX_RACINE/.ikan-version.json")"; fi
if [ "$c" = absent ]; then echo '{"status":"ok"}'; else echo "{\"status\":\"ok\",\"commit\":\"$c\",\"url\":\"$url\"}"; fi
EOF
chmod +x "$T/bin/"*

# ── Faux dépôt « GitHub » avec trois commits sur main et un commit hors de main ──────────────────
git init -q -b main "$T/source"
cd "$T/source"
git config user.email test@exemple.test; git config user.name test
mkdir -p scripts apps/api apps/agent apps/veille apps/client apps/dashboard
cp "$SCRIPT" scripts/deployer-ec2.sh
for a in api agent veille; do echo "fastapi" > "apps/$a/requirements.txt"; done
touch apps/api/alembic.ini apps/agent/alembic.ini
printf '.venv/\ndist/\n.ikan-version.json\n.ikan-version.json.nouveau\n' > .gitignore
echo '{}' > apps/client/package.json; echo '{}' > apps/dashboard/package.json
git add -A; git commit -qm c1; C1="$(git rev-parse --short HEAD)"
echo v2 > fichier; git add -A; git commit -qm c2; C2="$(git rev-parse --short HEAD)"
git switch -qc hors-main; echo x > autre; git add -A; git commit -qm hors; HORS="$(git rev-parse --short HEAD)"; git switch -q main
git clone -q --bare "$T/source" "$T/origin.git"
git clone -q "$T/origin.git" "$T/ikan"; git -C "$T/ikan" checkout -q "$C1"; git -C "$T/ikan" branch -qf main "$C1"; git -C "$T/ikan" checkout -q main
for a in api agent veille; do
  mkdir -p "$T/ikan/apps/$a/.venv/bin"
  printf '#!/usr/bin/env bash\nexit 0\n' > "$T/ikan/apps/$a/.venv/bin/pip"
  printf '#!/usr/bin/env bash\necho "%s $*" >> "%s"\n' "$a" "$T/alembic.log" > "$T/ikan/apps/$a/.venv/bin/alembic"
  chmod +x "$T/ikan/apps/$a/.venv/bin/"*
done

export PATH="$T/bin:$PATH" FAUX_RACINE="$T/ikan" FAUX_JOURNAL_RESTART="$T/restart.log"
export IKAN_RACINE="$T/ikan" IKAN_DOSSIER_DASHBOARD="$T/www/ikan-dashboard" IKAN_JOURNAL_DEPLOIEMENTS="$T/deploiements.log"
mkdir -p "$T/www"
lancer() { ( cd "$T" && bash "$T/ikan/scripts/deployer-ec2.sh" ) > "$T/sortie.txt" 2>&1; }
commit_version() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' "$1" "$2"; }

echo "1. Déploiement normal ($C1 → $C2)"
IKAN_DEPLOYE_PAR=github-actions:testeur IKAN_EXECUTION=https://github.com/TontonTino/ikan/actions/runs/1 lancer && r=0 || r=$?
verifier "réussit" "[ $r -eq 0 ]"
verifier "HEAD = $C2" "[ \"\$(git -C $T/ikan rev-parse --short HEAD)\" = $C2 ]"
verifier ".ikan-version.json : commit $C2" "[ \"\$(commit_version $T/ikan/.ikan-version.json commit | cut -c1-7)\" = $C2 ]"
verifier ".ikan-version.json : auteur" "[ \"\$(commit_version $T/ikan/.ikan-version.json deploye_par)\" = github-actions:testeur ]"
verifier "dashboard /version.json : commit $C2, sans auteur" "grep -q \"\\\"$C2\\\"\" $T/www/ikan-dashboard/version.json && ! grep -q deploye_par $T/www/ikan-dashboard/version.json"
verifier "migrations appliquées (api, agent)" "[ \$(grep -c upgrade $T/alembic.log) -eq 2 ]"
verifier "/health contrôlé sur les 4 services (client via PORT)" "[ \$(grep -c '/health → commit $C2' $T/sortie.txt) -eq 4 ]"
verifier "journal : RÉUSSI $C1→$C2 par github-actions:testeur" "grep -q \"RÉUSSI $C1→$C2 par=github-actions:testeur https://github.com/TontonTino/ikan/actions/runs/1\" $T/deploiements.log"

echo "2. Retour arrière vers $C1"
: > "$T/alembic.log"
IKAN_COMMIT_CIBLE="$C1" lancer && r=0 || r=$?
verifier "réussit" "[ $r -eq 0 ]"
verifier "HEAD = $C1 (détaché)" "[ \"\$(git -C $T/ikan rev-parse --short HEAD)\" = $C1 ]"
verifier "version : $C1, retour_arriere=true" "[ \"\$(commit_version $T/ikan/.ikan-version.json commit | cut -c1-7)\" = $C1 ] && grep -q '\"retour_arriere\": true' $T/ikan/.ikan-version.json"
verifier "aucune migration lancée" "[ ! -s $T/alembic.log ]"
verifier "dashboard précédent conservé" "[ -d $T/www/ikan-dashboard.precedent ]"

echo "3. Commit absent de main : refusé"
IKAN_COMMIT_CIBLE="$HORS" lancer && r=0 || r=$?
verifier "échoue" "[ $r -ne 0 ] && grep -q \"n'appartient pas\" $T/sortie.txt"
verifier "rien n'a bougé (toujours $C1)" "[ \"\$(git -C $T/ikan rev-parse --short HEAD)\" = $C1 ]"

echo "4. Entrée malformée : refusée avant toute action"
IKAN_COMMIT_CIBLE='abc1234;id' lancer && r=0 || r=$?
verifier "commit malformé refusé" "[ $r -ne 0 ] && grep -q 'IKAN_COMMIT_CIBLE invalide' $T/sortie.txt"
# shellcheck disable=SC2016  # chaîne littérale voulue : tentative d'injection
IKAN_DEPLOYE_PAR='x$(id)' lancer && r=0 || r=$?
verifier "auteur malformé refusé" "[ $r -ne 0 ] && grep -q 'IKAN_DEPLOYE_PAR invalide' $T/sortie.txt"

echo "5. Un service tourne sur une autre version : échec, journal, consigne de retour arrière"
FAUX_COMMIT=deadbee lancer && r=0 || r=$?
verifier "échoue" "[ $r -ne 0 ]"
verifier "consigne de retour arrière affichée" "grep -q 'Retour arrière : GitHub → Actions → Déployer' $T/sortie.txt"
verifier "journal : ÉCHEC" "tail -1 $T/deploiements.log | grep -q ÉCHEC"

echo "6. Retour arrière vers un commit ancien qui n'expose pas sa version : accepté"
FAUX_COMMIT=absent IKAN_COMMIT_CIBLE="$C1" lancer && r=0 || r=$?
verifier "réussit" "[ $r -eq 0 ] && grep -q \"n'affiche pas encore sa version\" $T/sortie.txt"

echo "7. Déploiement normal suivant : retour sur main ($C2)"
lancer && r=0 || r=$?
verifier "réussit, HEAD = $C2" "[ $r -eq 0 ] && [ \"\$(git -C $T/ikan rev-parse --short HEAD)\" = $C2 ]"

echo; echo "$OK vérification(s) réussie(s), $KO en échec."
[ "$KO" -eq 0 ] || { echo "--- dernière sortie du script :"; cat "$T/sortie.txt"; exit 1; }
