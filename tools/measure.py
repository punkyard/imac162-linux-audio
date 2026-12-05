#!/usr/bin/env python3
"""Per-slot microphone measurement of the iMac16,2 speaker path.

Plays a 440 Hz tone in one PCM slot at a time on hw:0,0 (4 channels), records
the built-in microphone, and reports the level of the played tone against the
330/1150 Hz neighbours, the method used in the post-mortem (section 14).

Needs the codec exclusively: stop PipeWire and the speaker daemon first.

    ./measure.py                     # both GPIO data values, all four slots
    ./measure.py --data 0x21         # one value
    ./measure.py --dry-run           # check the audio path, play a short tone
"""

import argparse
import math
import os
import struct
import subprocess
import sys
import tempfile
import time
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ampstart  # noqa: E402  (validated verb helper, same allowlist)

RATE = 48000
TONE = 440.0
NOISE = (330.0, 1150.0)
SLOTS = {0: "left tweeter", 1: "left woofer",
         2: "right tweeter", 3: "right woofer"}


def make_tone(path, slot, seconds, freq=TONE, level=0.30):
    peak = int(level * 32767)
    step = 2.0 * math.pi * freq / RATE
    with wave.open(path, "wb") as out:
        out.setnchannels(4)
        out.setsampwidth(2)
        out.setframerate(RATE)
        frames = bytearray()
        for index in range(int(RATE * seconds)):
            value = int(peak * math.sin(step * index))
            samples = [0, 0, 0, 0]
            samples[slot] = value
            frames += struct.pack("<4h", *samples)
        out.writeframes(bytes(frames))


def read_wav(path):
    with wave.open(path, "rb") as source:
        channels = source.getnchannels()
        raw = source.readframes(source.getnframes())
    samples = struct.unpack(f"<{len(raw) // 2}h", raw)
    return [samples[ch::channels] for ch in range(channels)]


def goertzel_amplitude(samples, freq):
    """Amplitude of `freq` in int16 units (sinusoid peak)."""
    coeff = 2.0 * math.cos(2.0 * math.pi * freq / RATE)
    s1 = s2 = 0.0
    for value in samples:
        s0 = value + coeff * s1 - s2
        s2 = s1
        s1 = s0
    power = s1 * s1 + s2 * s2 - coeff * s1 * s2
    return 2.0 * math.sqrt(max(power, 0.0)) / len(samples)


def rms(samples):
    if not samples:
        return 0.0
    return math.sqrt(sum(float(v) * v for v in samples) / len(samples))


def set_path(data):
    ampstart.verb(ampstart.GPIO_NID, ampstart.SET_GPIO_MASK, 0x31)
    ampstart.verb(ampstart.GPIO_NID, ampstart.SET_GPIO_DIR, 0x31)
    ampstart.verb(ampstart.GPIO_NID, ampstart.SET_GPIO_DATA, data)
    for nid in (0x0A, 0x0B):
        ampstart.verb(nid, ampstart.SET_CVT_CHAN_COUNT, 0x01)


def capture_slot(slot, seconds, workdir):
    tone_file = os.path.join(workdir, f"slot{slot}.wav")
    rec_file = os.path.join(workdir, f"slot{slot}-rec.wav")
    make_tone(tone_file, slot, seconds)
    player = subprocess.Popen(
        ["aplay", "-q", "-D", "hw:0,0", "-c", "4", "-f", "S16_LE",
         "-r", str(RATE), tone_file],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    time.sleep(0.20)
    try:
        if player.poll() is not None:
            raise RuntimeError(
                f"aplay could not open hw:0,0: {player.stderr.read().strip()}")
        subprocess.run(
            ["arecord", "-q", "-D", "hw:0,0", "-f", "S16_LE", "-r", str(RATE),
             "-c", "2", "-d", str(max(1, math.ceil(seconds))), rec_file],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            text=True)
    finally:
        player.terminate()
        try:
            player.wait(timeout=5)
        except subprocess.TimeoutExpired:
            player.kill()
    channels = read_wav(rec_file)
    best = None
    for samples in channels:
        tone = goertzel_amplitude(samples, TONE)
        noise = max(goertzel_amplitude(samples, f) for f in NOISE)
        level = rms(samples)
        if best is None or tone > best[0]:
            best = (tone, noise, level)
    return best


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=lambda v: int(v, 0), action="append",
                        help="GPIO data value(s) to test, e.g. --data 0x21")
    parser.add_argument("--slots", default="0,1,2,3")
    parser.add_argument("--seconds", type=float, default=2.0)
    parser.add_argument("--device", default=ampstart.DEVICE)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    ampstart.DEVICE = args.device
    values = args.data or [0x21, 0x31]
    slots = [int(s) for s in args.slots.split(",")]
    seconds = 0.8 if args.dry_run else args.seconds

    subprocess.run(["amixer", "-c", "0", "sset", "Capture", "63"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    if subprocess.run(["pgrep", "-x", "pipewire"],
                      stdout=subprocess.DEVNULL).returncode == 0:
        print("pipewire is running: stop it (and the daemon) first",
              file=sys.stderr)
        return 2

    print(f"{'data':>5} {'slot':>4}  {'driver':15s} {'tone':>8} {'noise':>7} "
          f"{'ratio':>6} {'rms':>8}  verdict")
    with tempfile.TemporaryDirectory() as workdir:
        try:
            for data in values:
                set_path(data)
                for slot in slots:
                    tone, noise, level = capture_slot(slot, seconds, workdir)
                    ratio = tone / noise if noise else 0.0
                    plays = tone > 100 and ratio > 20
                    print(f"0x{data:02x} {slot:4d}  {SLOTS[slot]:15s} "
                          f"{tone:8.0f} {noise:7.0f} {ratio:6.1f} {level:8.0f}"
                          f"  {'PLAYS' if plays else 'silent'}")
        except (ampstart.CodecSilent, RuntimeError,
                subprocess.CalledProcessError) as err:
            print(f"error: {err}", file=sys.stderr)
            return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
