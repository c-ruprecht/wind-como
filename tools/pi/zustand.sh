#!/usr/bin/env bash
# Neustart-Protokoll des Pi -> HF-Dataset pi/neustarts.csv
#   zustand.sh herzschlag   alle ~15 min (aus pi_loop.sh): Zeit, Unterspannungs-Bits, Temperatur merken
#   zustand.sh start        beim Hochfahren (Dienst wind-zustand): letzten Lauf auswerten und eintragen
#   zustand.sh stopp        beim sauberen Herunterfahren: Merker setzen
# vcgencmd get_throttled: Bit 0 = Unterspannung jetzt, Bit 16 = Unterspannung seit dem Start (-> Netzteil zu schwach)
DIR="$(cd "$(dirname "$0")/../.." && pwd)"; ST="$HOME/.local/state/wind-como"; mkdir -p "$ST"
thr() { vcgencmd get_throttled 2>/dev/null | cut -d= -f2; }
tmp() { vcgencmd measure_temp 2>/dev/null | grep -o '[0-9.]*'; }
case "$1" in
  herzschlag) echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $(thr) $(tmp)" > "$ST/herzschlag.tmp" && mv "$ST/herzschlag.tmp" "$ST/herzschlag" ;;
  stopp) date -u +%Y-%m-%dT%H:%M:%SZ > "$ST/sauber" ;;
  start)
    art="unsauber (Stromausfall, Absturz oder Watchdog)"; [ -f "$ST/sauber" ] && art="sauber (Neustart/Herunterfahren)"
    letzter=$(cat "$ST/herzschlag" 2>/dev/null || echo "- - -"); rm -f "$ST/sauber"
    for i in $(seq 1 30); do curl -fsS -m 5 https://huggingface.co >/dev/null 2>&1 && break; sleep 10; done
    "$DIR/.venv/bin/python" "$DIR/tools/pi/neustart.py" "$art" $letzter "$(cat /proc/sys/kernel/random/boot_id)"
    ;;
esac
