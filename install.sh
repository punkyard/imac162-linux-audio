#!/usr/bin/env bash
# Install the iMac16,2 built-in speaker fix.
#
#   ./install.sh          install
#   ./install.sh --check  verify only
#
# Needs sudo for the system parts (codec watcher daemon, hda-verb rule).
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
check_only=0
[ "${1:-}" = "--check" ] && check_only=1

msg() { printf '  %s\n' "$*"; }

# ---------------------------------------------------------------------------
# dependencies
# ---------------------------------------------------------------------------
need() { command -v "$1" >/dev/null 2>&1; }

deps_ok=1
if ! need hda-verb; then
    if [ "$check_only" = 1 ]; then
        echo "!! hda-verb is missing (alsa-tools package)"
        deps_ok=0
    else
        echo "!! hda-verb is missing (it comes from the alsa-tools package)"
        echo "   installing it: sudo apt-get install -y alsa-tools"
        sudo apt-get install -y alsa-tools || deps_ok=0
    fi
fi
for c in pw-play pw-record wpctl; do
    need "$c" || { echo "!! $c is missing -- this fix needs PipeWire (default on Ubuntu 22.10+)"; deps_ok=0; }
done
need python3 || { echo "!! python3 is missing -- needed by tools/fix_saved_volume.py"; deps_ok=0; }
[ "$deps_ok" = 1 ] || { echo "!! unmet dependencies, stopping"; exit 1; }
msg "dependencies ok (hda-verb, PipeWire, python3)"

find_card() {
    local f
    for f in /proc/asound/card*/codec#*; do
        [ -r "$f" ] || continue
        if grep -q 'CS4208' "$f" 2>/dev/null; then
            basename "$(dirname "$f")" | sed 's/card//'
            return 0
        fi
    done
    return 1
}

check() {
    local card
    card=$(find_card) || { echo "!! no CS4208 codec found"; return 1; }
    echo "codec card: $card"
    echo "CTL:"
    sudo hda-verb "/dev/snd/hwC${card}D0" 0x01 0x0f16 0 2>/dev/null | awk -F'= ' '/^value =/{print "  GPIO mask: "$2}'
    sudo hda-verb "/dev/snd/hwC${card}D0" 0x01 0x0f15 0 2>/dev/null | awk -F'= ' '/^value =/{print "  GPIO data: "$2}'
    sudo hda-verb "/dev/snd/hwC${card}D0" 0x0a 0x0f2d 0 2>/dev/null | awk -F'= ' '/^value =/{print "  conv 0x0a:  "$2}'
    sudo hda-verb "/dev/snd/hwC${card}D0" 0x0b 0x0f2d 0 2>/dev/null | awk -F'= ' '/^value =/{print "  conv 0x0b:  "$2}'
    echo "services:"
    echo "  imac162-speakers: $(systemctl is-active imac162-speakers.service 2>/dev/null || echo inactive)"
    echo "  volume slider:    controlled by you (no daemon forces it)"
    local id
    id=$(wpctl status 2>/dev/null | awk 'index($0,"[Audio/Sink]")>0 && /imac_speakers[[:space:]]/ {for(i=1;i<=NF;i++) if($i ~ /^[0-9]+\.$/){gsub(/\./,"",$i); print $i; exit}}')
    [ -n "$id" ] && echo "  crossover sink:   id $id, volume $(wpctl get-volume "$id" | awk '{print $2}')"
    echo "expected: GPIO mask 0x31, data 0x21, both converters 0x1, service active"
}

if [ "$check_only" = 1 ]; then
    check
    exit 0
fi

echo "== 1/5 system: codec watcher =="
sudo install -m 755 "$here/imac162-speakers.sh" /usr/local/sbin/imac162-speakers.sh
sudo install -m 644 "$here/imac162-speakers.service" /etc/systemd/system/imac162-speakers.service
sudo systemctl daemon-reload
sudo systemctl enable --now imac162-speakers.service
msg "imac162-speakers.service: $(systemctl is-active imac162-speakers.service)"

echo "== 2/5 system: passwordless hda-verb (lets the daemon work) =="
echo "$USER ALL=(root) NOPASSWD: /usr/bin/hda-verb" | sudo tee /etc/sudoers.d/50-imac-audio >/dev/null
sudo chmod 440 /etc/sudoers.d/50-imac-audio
sudo visudo -c -f /etc/sudoers.d/50-imac-audio >/dev/null && msg "sudoers rule ok"

echo "== 3/5 user: PipeWire crossover =="
mkdir -p ~/.config/pipewire/pipewire.conf.d
install -m 644 "$here/60-imac-crossover.conf" ~/.config/pipewire/pipewire.conf.d/60-imac-crossover.conf
mkdir -p ~/.config/wireplumber/wireplumber.conf.d
install -m 644 "$here/51-imac-speakers.conf" ~/.config/wireplumber/wireplumber.conf.d/51-imac-speakers.conf
msg "configs installed"

echo "== 4/5 user: repair a stale saved volume =="
# One-shot only. WirePlumber re-applies its remembered volume at every start;
# a stale low value (seen at 0.195 during development) makes the speakers ~5x
# too quiet. This never runs as a daemon -- forcing the volume continuously
# would fight the volume slider.
python3 "$here/tools/fix_saved_volume.py" | sed 's/^/  /'
msg "(the volume slider itself is left alone and works normally)"

echo "== 5/5 restart audio =="
systemctl --user restart pipewire pipewire-pulse wireplumber || true
sleep 5
check
echo
echo "Done. If it is silent, log out and back in once (the amplifiers latch off"
echo "on a cold codec init until the daemon pulses SPKR_AMP_SD)."
