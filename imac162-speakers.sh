#!/bin/bash
# iMac16,2 (CS4208 + 4x TAS5758L) internal speaker fix.
#
# The stock cs420x driver does none of this:
#   1. SET_CVT_CHAN_COUNT=1 on converters 0x0a/0x0b -> 2-channel I2S framing on
#      each data line (0x0a = left tweeter+woofer, 0x0b = right tweeter+woofer).
#   2. GPIO mask/dir/data: bit0 releases SPKR_AMP_SD, bit4/bit5 open the speaker
#      depop FETs (DFET_OPENCH/DFET_OPENUS).
# cs_automute rewrites the GPIO registers to 0x3 on jack events, and the codec
# driver resets the converter registers whenever a stream is prepared, so both
# are re-asserted while a stream runs. The TAS5758L amplifiers latch into
# shutdown after a codec re-init; a SPKR_AMP_SD pulse revives them, so that is
# done whenever the GPIO block is found reset -- and once at start-up, because a
# latched amplifier is invisible in every register we can read: mask, direction
# and data all read back correct while the speakers are silent.
#
# SIGHUP forces that full sequence (un-latch) without restarting the service:
#   sudo systemctl kill -s HUP imac162-speakers
set -u
WANT=0x21
H=""; card=""; prev=""; last=0; need_full=1
find_card() {
    local f
    for f in /proc/asound/card*/codec#*; do
        [ -r "$f" ] || continue
        if grep -q 'CS4208' "$f" 2>/dev/null; then
            echo "$f" | sed 's|/proc/asound/card\([0-9]*\)/.*|\1|'
            return 0
        fi
    done
    return 1
}
state_of() { sed -n 's/^state: //p' "/proc/asound/card$1/pcm0p/sub0/status" 2>/dev/null; }
gv() { hda-verb "$H" "$1" "$2" 0 2>/dev/null | awk -F'= ' '/^value =/{print $2}'; }
log() { printf '%s %s\n' "$(date +%H:%M:%S)" "$*" >&2; }
apply_light() {
    hda-verb "$H" 0x0a 0x72d 0x01 >/dev/null 2>&1
    hda-verb "$H" 0x0b 0x72d 0x01 >/dev/null 2>&1
    hda-verb "$H" 0x01 0x715 "$WANT" >/dev/null 2>&1
}
apply_full() {
    hda-verb "$H" 0x0a 0x72d 0x01 >/dev/null 2>&1
    hda-verb "$H" 0x0b 0x72d 0x01 >/dev/null 2>&1
    hda-verb "$H" 0x01 0x716 0x31 >/dev/null 2>&1
    hda-verb "$H" 0x01 0x717 0x31 >/dev/null 2>&1
    hda-verb "$H" 0x01 0x715 $(( WANT & ~1 )) >/dev/null 2>&1
    sleep 0.4
    hda-verb "$H" 0x01 0x715 "$WANT" >/dev/null 2>&1
}
trap 'need_full=1' HUP

while true; do
    if [ -z "$card" ]; then
        if card=$(find_card); then
            H="/dev/snd/hwC${card}D0"
            need_full=1
            log "found CS4208 on card $card ($H)"
        else
            card=""
        fi
    fi
    if [ -n "$card" ]; then
        if [ "$need_full" -eq 1 ]; then
            log "un-latch: full GPIO sequence + SPKR_AMP_SD pulse"
            apply_full
            need_full=0
            prev=""; last=$SECONDS
            got=$(gv 0x01 0x0f16)
            [ "$got" = "0x31" ] || log "warning: GPIO mask reads '$got' after apply"
        fi
        st=$(state_of "$card")
        case "$st" in
            SETUP|PREPARED|RUNNING)
                if [ "$st" != "$prev" ]; then
                    if [ "$(gv 0x01 0x0f16)" != "0x31" ]; then
                        log "GPIO block was reset -- reapplying with pulse"
                        apply_full
                    else
                        apply_light
                    fi
                    prev=$st; last=$SECONDS
                elif [ $(( SECONDS - last )) -ge 1 ]; then
                    last=$SECONDS
                    if [ "$(gv 0x01 0x0f16)" != "0x31" ]; then
                        apply_full
                    else
                        apply_light
                    fi
                fi
                ;;
            *)
                prev=$st
                # card or PCM gone (module reload, unplug): re-find next tick
                if [ ! -r "/dev/snd/hwC${card}D0" ]; then
                    log "card $card went away -- waiting for it to come back"
                    card=""; H=""; prev=""
                fi
                ;;
        esac
    fi
    sleep 0.3
done
