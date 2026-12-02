#!/usr/bin/env bash
# Git-Archiv (Branch „archiv“) direkt vom Pi aus pflegen – ersetzt die GitHub-Workflows.
#   archiv_branch.sh messungen    Live-Messungen für die App (stationen/live.json) holen, committen, pushen
#   archiv_branch.sh vorhersage   Vorhersagen archivieren (tools/archiv.js), pushen, ins HF-Dataset spiegeln
# Braucht GH_TOKEN (fein-granular, nur Repo wind-como, „Contents: Read and write“) in ~/.config/wind-como/env.
set -uo pipefail
DIR="$(cd "$(dirname "$0")/../.." && pwd)"; WT="$HOME/wind-como-archiv"
[ -n "${GH_TOKEN:-}" ] || { echo "kein GH_TOKEN – übersprungen"; exit 0; }
AUTH="http.https://github.com/.extraheader=AUTHORIZATION: basic $(printf 'x-access-token:%s' "$GH_TOKEN" | base64 -w0)"
git -C "$DIR" pull -q --ff-only || true
if [ ! -d "$WT/.git" ]; then
  git -c "$AUTH" clone -q --branch archiv --single-branch https://github.com/c-ruprecht/wind-como.git "$WT"
  git -C "$WT" config user.name "breva-archiv"
  git -C "$WT" config user.email "41898282+github-actions[bot]@users.noreply.github.com"
fi
git -C "$WT" -c "$AUTH" pull -q --rebase origin archiv || git -C "$WT" rebase --abort 2>/dev/null
cd "$DIR"
case "$1" in
  messungen)  timeout 5m node tools/messungen.js "$WT" || true; msg="Messungen $(date -u +%Y-%m-%dT%H:%MZ)" ;;
  vorhersage) timeout 15m node tools/archiv.js "$WT" || exit 1; msg="Archiv $(date -u +%Y-%m-%dT%H:%MZ) (App $(git rev-parse --short=10 HEAD), Pi)" ;;
  *) echo "unbekannt: $1"; exit 2 ;;
esac
cd "$WT"; git add -A
if git commit -q -m "$msg"; then
  for i in 1 2 3; do git -c "$AUTH" push -q origin archiv && break; git -c "$AUTH" pull -q --rebase origin archiv; sleep 20; done
fi
[ "$1" = vorhersage ] && timeout 10m "$DIR/.venv/bin/python" "$DIR/tools/hf_spiegel.py" "$WT" || true
