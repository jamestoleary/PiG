#!/usr/bin/env bash
set -euo pipefail

source_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
app="$HOME/.local/share/pig-pedal"
units="$HOME/.config/systemd/user"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT

endpoints=$(wpctl status --name)
capture=$(awk '/alsa_input\.usb-Focusrite_Scarlett_Solo_USB.*\.HiFi__Mic2__source[[:space:]]/ { for(i=1;i<=NF;i++) if($i ~ /^alsa_input\./) {print $i; exit}}' <<<"$endpoints")
playback=$(awk '/alsa_output\.usb-Focusrite_Scarlett_Solo_USB.*\.HiFi__Line1__sink[[:space:]]/ { for(i=1;i<=NF;i++) if($i ~ /^alsa_output\./) {print $i; exit}}' <<<"$endpoints")
if [[ -z "$capture" || -z "$playback" ]]; then
  printf 'Connect the Scarlett Solo before installing.\n' >&2
  exit 1
fi

(
  cd "$scratch"
  apt-get -qq download ladspa-sdk swh-plugins
  for archive in ./*.deb; do dpkg-deb -x "$archive" packages; done
)
include="$scratch/packages/usr/include"
gcc -std=c11 -Wall -Wextra -Werror -O3 -fPIC -shared -I"$include" "$source_dir/dsp/pig_stage.c" -lm -o "$scratch/pig_stage.so"
gcc -std=c11 -Wall -Wextra -Werror -O3 -fPIC -shared -I"$include" "$source_dir/amp/pig_amp.c" -lm -o "$scratch/pig_amp.so"
python3 "$source_dir/amp/make_amp.py" "$scratch"
python3 "$source_dir/make_graph.py" "$capture" "$playback" "$scratch/audio.conf" "$app/amp/british-cab.wav"
python3 -m py_compile "$source_dir/"{dashboard,diagnostics,loop_store,make_graph,tuner,wait_audio}.py "$source_dir/amp/"{amp_control,make_amp}.py

for service in pig-pedal.service pig-amp.service pig-pedal-audio.service; do
  if systemctl --user is-active --quiet "$service"; then systemctl --user stop "$service"; fi
done
if systemctl --user is-enabled --quiet pig-amp.service; then
  systemctl --user disable pig-amp.service
fi
mkdir -p "$app/amp" "$units"
install -m 0644 "$source_dir/"{dashboard.py,diagnostics.py,loop_store.py,tuner.py,wait_audio.py,board.json,index.html,style.css,app.js} "$app/"
install -m 0644 "$scratch/"{audio.conf,pig_stage.so,pig_amp.so} "$scratch/packages/usr/lib/ladspa/flanger_1191.so" "$app/"
install -m 0644 "$source_dir/amp/amp_control.py" "$scratch/british-cab.wav" "$app/amp/"
install -m 0644 "$source_dir/services/"*.service "$units/"
systemctl --user daemon-reload
systemctl --user enable --now pig-pedal.service
if [[ "$(loginctl show-user "$USER" -p Linger --value)" != yes ]]; then
  loginctl --no-ask-password enable-linger "$USER" || printf 'Enable lingering with sudo loginctl enable-linger %s for startup before login.\n' "$USER"
fi
systemctl --user is-active pig-pedal.service pig-pedal-audio.service
