#!/usr/bin/env bash
# Einen GitHub-Workflow starten (für die Teile, die ins Git-Archiv schreiben): gh_start.sh archiv.yml
# Braucht GH_TOKEN (fein-granular, nur Repo wind-como, Recht „Actions: read and write“) in ~/.config/wind-como/env
[ -n "${GH_TOKEN:-}" ] || { echo "kein GH_TOKEN – übersprungen"; exit 0; }
for i in 1 2 3 4 5; do
  code=$(curl -s -o /dev/null -w "%{http_code}" -X POST \
    -H "Authorization: Bearer $GH_TOKEN" -H "Accept: application/vnd.github+json" \
    "https://api.github.com/repos/c-ruprecht/wind-como/actions/workflows/$1/dispatches" -d '{"ref":"main"}')
  [ "$code" = "204" ] && { echo "$1 gestartet"; exit 0; }
  echo "Versuch $i: HTTP $code"; sleep 60
done
exit 1
