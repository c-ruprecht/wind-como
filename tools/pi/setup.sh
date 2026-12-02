#!/usr/bin/env bash
# Einrichtung auf dem Raspberry Pi (Raspberry Pi OS 64 bit). Einmal ausführen, kann wiederholt werden.
#   curl -fsSL https://raw.githubusercontent.com/c-ruprecht/wind-como/main/tools/pi/setup.sh | bash
# Fragt nach: HF-Token (Schreibrecht auf das Dataset), Dataset-Name, GitHub-Token (Contents: Read and write),
# optional Weather-Underground-Key und healthchecks.io-Adresse.
set -euo pipefail
DIR="$HOME/wind-como"; CONF="$HOME/.config/wind-como"; ENVF="$CONF/env"
[ "$(uname -m)" = "aarch64" ] || echo "Achtung: kein 64-bit-System ($(uname -m)) – pyarrow braucht Raspberry Pi OS 64 bit."
sudo apt-get update -qq && sudo apt-get install -y -qq git python3-venv python3-pip curl nodejs
sudo timedatectl set-timezone Europe/Rome
if [ -d "$DIR/.git" ]; then git -C "$DIR" pull -q --ff-only || echo "git pull fehlgeschlagen – nutze vorhandenen Stand"
else git clone -q https://github.com/c-ruprecht/wind-como.git "$DIR"; fi
python3 -m venv "$DIR/.venv"
"$DIR/.venv/bin/pip" install -q --upgrade pip
"$DIR/.venv/bin/pip" install -q --prefer-binary pandas numpy pyarrow requests huggingface_hub pillow beautifulsoup4
chmod +x "$DIR/tools/pi/"*.sh

mkdir -p "$CONF"; chmod 700 "$CONF"
if [ ! -f "$ENVF" ]; then
  read -r -s -p "Hugging-Face-Token (Schreibrecht auf das Dataset): " HFT </dev/tty; echo
  read -r -p "Dataset [cruprecht/windcomo]: " HFR </dev/tty; HFR=${HFR:-cruprecht/windcomo}
  read -r -s -p "GitHub-Token (nur Repo wind-como, Contents: Read and write; leer = Git-Archiv nicht vom Pi): " GHT </dev/tty; echo
  read -r -s -p "Weather-Underground-Key (leer lassen, wenn keiner): " WUK </dev/tty; echo
  read -r -p "Ping-Adresse von healthchecks.io (leer lassen, wenn keine): " HCU </dev/tty
  umask 077
  printf 'HF_TOKEN=%s\nHF_REPO=%s\nGH_TOKEN=%s\nWU_API_KEY=%s\nHF_HUB_CACHE=/dev/shm/hf-cache\nPYTHONUNBUFFERED=1\n' "$HFT" "$HFR" "$GHT" "$WUK" > "$ENVF"
  printf 'HC_URL=%s\n' "$HCU" >> "$ENVF"
fi

U=$(id -un)
unit() { sudo tee "/etc/systemd/system/$1" >/dev/null; }
unit wind-stationen.service <<EOT
[Unit]
Description=wind-como Stationsarchiv (CML, ilmeteo, Ensemble) -> Hugging Face
After=network-online.target
Wants=network-online.target
[Service]
User=$U
EnvironmentFile=$ENVF
ExecStart=$DIR/tools/pi/pi_loop.sh
Restart=always
RestartSec=60
[Install]
WantedBy=multi-user.target
EOT
unit wind-arpa.service <<EOT
[Unit]
Description=wind-como ARPA-Archiv -> Hugging Face
[Service]
Type=oneshot
User=$U
EnvironmentFile=$ENVF
WorkingDirectory=$DIR
ExecStart=$DIR/.venv/bin/python tools/arpa_hf.py --tage 3
EOT
unit wind-arpa.timer <<EOT
[Timer]
OnCalendar=*-*-* 03:43:00
Persistent=true
[Install]
WantedBy=timers.target
EOT
unit wind-vorhersage.service <<EOT
[Unit]
Description=wind-como Vorhersagen archivieren (Branch archiv + HF)
[Service]
Type=oneshot
User=$U
EnvironmentFile=$ENVF
ExecStart=$DIR/tools/pi/archiv_branch.sh vorhersage
EOT
unit wind-vorhersage.timer <<EOT
[Timer]
OnCalendar=*-*-* 07,08,10,12,19:20:00 UTC
Persistent=true
[Install]
WantedBy=timers.target
EOT
unit wind-messungen.service <<EOT
[Unit]
Description=wind-como Live-Messungen der App (Branch archiv)
[Service]
Type=oneshot
User=$U
EnvironmentFile=$ENVF
ExecStart=$DIR/tools/pi/archiv_branch.sh messungen
EOT
unit wind-messungen.timer <<EOT
[Timer]
OnCalendar=*:02/15
[Install]
WantedBy=timers.target
EOT
# Nach Stromausfall: Pi startet von selbst, Dienste sind „enabled“. Hängt das System, startet der Hardware-Wächter neu.
sudo mkdir -p /etc/systemd/system.conf.d
printf '[Manager]\nRuntimeWatchdogSec=15s\nRebootWatchdogSec=2min\n' | sudo tee /etc/systemd/system.conf.d/watchdog.conf >/dev/null
systemctl list-unit-files NetworkManager-wait-online.service >/dev/null 2>&1 && sudo systemctl enable -q NetworkManager-wait-online.service || true
unit wind-zustand.service <<EOT
[Unit]
Description=wind-como Neustart-Protokoll (HF pi/neustarts.csv)
After=network-online.target
Wants=network-online.target
[Service]
Type=oneshot
RemainAfterExit=yes
User=$U
EnvironmentFile=$ENVF
ExecStart=$DIR/tools/pi/zustand.sh start
ExecStop=$DIR/tools/pi/zustand.sh stopp
TimeoutStartSec=10min
[Install]
WantedBy=multi-user.target
EOT
sudo usermod -aG video "$U" || true      # vcgencmd (Unterspannung, Temperatur) ohne root
sudo systemctl daemon-reload
sudo systemctl daemon-reexec
sudo systemctl enable --now wind-zustand.service wind-stationen.service wind-arpa.timer wind-vorhersage.timer wind-messungen.timer
echo
echo "Fertig. Prüfen mit:  bash $DIR/tools/pi/status.sh"
echo "Python $("$DIR/.venv/bin/python" -V 2>&1), Node $(node -v)"
