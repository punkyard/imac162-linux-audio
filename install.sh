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
    echo "  imac162-volume:   $(systemctl --user is-active imac162-volume.service 2>/dev/null || echo inactive)"
    local id
    id=$(wpctl status 2>/dev/null | awk 'index($0,"[Audio/Sink]")>0 && /imac_speakers[[:space:]]/ {for(i=1;i<=NF;i++) if($i ~ /^[0-9]+\.$/){gsub(/\./,"",$i); print $i; exit}}')
    [ -n "$id" ] && echo "  crossover sink:   id $id, volume $(wpctl get-volume "$id" | awk '{print $2}')"
    echo "expected: GPIO mask 0x31, data 0x21, both converters 0x1, both services active, volume 1.00"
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

echo "== 4/5 user: volume keeper =="
mkdir -p ~/.local/bin ~/.config/systemd/user
install -m 755 "$here/imac162-volume.sh" ~/.local/bin/imac162-volume.sh
install -m 644 "$here/imac162-volume.service" ~/.config/systemd/user/imac162-volume.service
systemctl --user daemon-reload
systemctl --user enable --now imac162-volume.service
msg "imac162-volume.service: $(systemctl --user is-active imac162-volume.service)"

echo "== 5/5 restart audio =="
systemctl --user restart pipewire pipewire-pulse wireplumber || true
sleep 5
check
echo
echo "Done. If it is silent, log out and back in once (the amplifiers latch off"
echo "on a cold codec init until the daemon pulses SPKR_AMP_SD)."
