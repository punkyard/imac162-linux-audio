#!/bin/bash
# Keep the crossover sink at full volume.
#
# WirePlumber restores a stale volume for the filter-chain sink (it had been
# saved at 0.195 while the speakers were being debugged) and GNOME Shell layers
# its own remembered value on top, so the speakers end up 2-5x quieter than
# requested even with every slider at maximum. This enforces 1.0 on the
# crossover node whenever it drifts.
set -u
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"

sink_id() {
    wpctl status 2>/dev/null | awk '
        index($0, "[Audio/Sink]") > 0 && /imac_speakers[[:space:]]/ {
            for (i = 1; i <= NF; i++)
                if ($i ~ /^[0-9]+\.$/) { id = $i; break }
            if (id && id != "0.") { gsub(/\./, "", id); print id; exit }
        }'
}

while true; do
    id=$(sink_id)
    if [ -n "${id:-}" ]; then
        v=$(wpctl get-volume "$id" 2>/dev/null | awk '{print $2}')
        if [ -n "${v:-}" ] && [ "$v" != "1.00" ]; then
            wpctl set-volume "$id" 1.0 >/dev/null 2>&1
        fi
    fi
    sleep 2
done
