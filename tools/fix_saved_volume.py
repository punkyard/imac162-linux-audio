#!/usr/bin/env python3
"""Repair a stale saved volume for the speaker sink.

WirePlumber remembers a per-node volume in
`~/.local/state/wireplumber/stream-properties` and re-applies it at every start.
While this fix was being developed that entry had been saved at 0.195, which made
the speakers ~5x too quiet no matter where the volume slider was.

This script is a one-shot repair: it raises an implausibly low saved volume for
the speaker sink to 1.0 and drops entries left over from older configs. It does
NOT touch the live volume and it never runs in a loop -- forcing the volume
continuously would fight the volume slider (that was a real bug once).

Safe to run repeatedly.
"""
import os
import re
import sys

PATH = os.path.expanduser("~/.local/state/wireplumber/stream-properties")
SPEAKER_KEY = r"Audio/Sink:media.name:iMac\sBuilt-in\sSpeakers"
STALE_PREFIXES = (
    r"Audio/Sink:media.name:iMac\sStereo",
    r"Audio/Sink:media.name:iMac\sSpeakers",
    r"Audio/Sink:media.name:Equalizer\sSink",
)
MIN_SANE = 0.5
RESET_TO = 0.7   # sane default; loud but not a surprise blast on boot


def main():
    if not os.path.exists(PATH):
        print("no %s -- nothing to do" % PATH)
        return 0

    lines = open(PATH).read().splitlines()
    out, changed = [], False
    for ln in lines:
        if any(ln.startswith(p + "=") for p in STALE_PREFIXES):
            print("dropped stale entry: %s" % ln.split("=")[0])
            changed = True
            continue
        if ln.startswith(SPEAKER_KEY + "="):
            m = re.search(r'"channelVolumes":\[([0-9.]+)', ln)
            cur = float(m.group(1)) if m else 1.0
            if cur < MIN_SANE:
                print("raising saved speaker volume %.3f -> %.1f" % (cur, RESET_TO))
                ln = (SPEAKER_KEY +
                      '={"channelMap":["FL", "FR"], "channelVolumes":[%.6f, %.6f]}'
                      % (RESET_TO, RESET_TO))
                changed = True
            else:
                print("saved speaker volume already ok (%.3f)" % cur)
        out.append(ln)

    if changed:
        backup = PATH + ".bak"
        if not os.path.exists(backup):
            open(backup, "w").write("\n".join(lines) + "\n")
        open(PATH, "w").write("\n".join(out) + "\n")
        print("updated %s (backup at %s)" % (PATH, backup))
    else:
        print("no change needed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
