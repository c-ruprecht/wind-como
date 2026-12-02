#!/usr/bin/env bash
# Dauerlauf auf dem Raspberry Pi (systemd-Dienst wind-stationen): CML direkt alle 2,5 min, alle ~15 min Commit,
# dazu ilmeteo-Abzüge und alle 2 h das ECMWF-Ensemble. Holt bei jedem Durchgang den neuesten Code.
cd "$(dirname "$0")/../.."
PY=.venv/bin/python
git pull -q --ff-only || true
timeout 10m $PY tools/hf_ordnung.py || true
while true; do
  git pull -q --ff-only || true
  if timeout 20m $PY tools/cml_logger.py --minuten 14 --takt 150; then
    [ -n "${HC_URL:-}" ] && curl -fsS -m 10 --retry 3 "$HC_URL" >/dev/null || true   # Lebenszeichen an healthchecks.io
    bash tools/pi/zustand.sh herzschlag || true
  else
    [ -n "${HC_URL:-}" ] && curl -fsS -m 10 "$HC_URL/fail" >/dev/null || true
    sleep 60
  fi
  timeout 10m $PY tools/ilmeteo_cml.py || true
  timeout 10m $PY tools/ensemble_roh.py --abstand 120 || true
done
