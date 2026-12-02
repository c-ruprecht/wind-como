#!/usr/bin/env bash
# Kurzer Zustand: Dienste, Zeitpläne, letzte Ausgaben
systemctl --no-pager --lines=0 status wind-stationen.service | head -5
systemctl --no-pager list-timers 'wind-*'
echo "--- letzte Zeilen Stationsarchiv"
journalctl -u wind-stationen.service -n 15 --no-pager -o cat
echo "--- Stromversorgung (0x0 = alles gut; 0x50000/0x50005 = Unterspannung seit dem Start -> Netzteil prüfen)"
vcgencmd get_throttled 2>/dev/null; uptime -s | sed 's/^/läuft seit /'
echo "--- Temperatur/Speicher"
vcgencmd measure_temp 2>/dev/null; free -h | head -2; df -h / | tail -1
