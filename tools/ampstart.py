#!/usr/bin/env python3
"""CS4208 private I2C bus: address-acknowledge probe.

Stage 1 of the amplifier bring-up work. This resets the codec's private I2C
controller and asks each TAS5758L on it to acknowledge its address. It does
NOT write any amplifier register, so it cannot mute or reconfigure anything.

The controller lives on vendor node 0x24 (not 0x59-0x5e, which is where the
earlier write-up looked and where the coefficients read back as zero):

    0x24 coef 0x00  control/enable, bit 0x08 enables the I2C block
    0x24 coef 0x14  target (8-bit write address: 0xd8 0xda 0xdc 0xde)
    0x24 coef 0x15  data
    0x24 coef 0x16  control: 0x14 address phase, 0x06 continue, 0x02 stop
    0x24 coef 0x17  status: address ack = (v & 0x14) == 0x14, done = 0x20

Sequence documented by Mircea Ungureanu (EasierIT); the driver-side reference
is sound/hda/codecs/cirrus/cs420x.c in his DKMS 0.2 package.

Run it while the codec is runtime-resumed. When the codec is idle the verbs
time out (0xffffffff) and this script refuses to continue.

    ./ampstart.py --status          # read the controller state, no writes
    ./ampstart.py --probe           # reset + address-ack for all four amps
"""

import argparse
import subprocess
import sys
import time

DEVICE = "/dev/snd/hwC0D0"
VENDOR_NID = 0x24
GPIO_NID = 0x01

# --- verbs, as 12-bit codes. Anything else is refused before it reaches the
# --- codec: a malformed verb (verb 0x000 on the AFG) puts the HDA controller
# --- into single_cmd mode and every later verb returns 0xffffffff until reload.
SET_COEF_INDEX = 0x500
SET_PROC_COEF = 0x400
GET_PROC_COEF = 0xC00
SET_CVT_CHAN_COUNT = 0x72D
GET_CVT_CHAN_COUNT = 0xF2D
SET_GPIO_MASK = 0x716
SET_GPIO_DIR = 0x717
SET_GPIO_DATA = 0x715
GET_GPIO_MASK = 0xF16
GET_GPIO_DIR = 0xF17
GET_GPIO_DATA = 0xF15
ALLOWED_VERBS = {
    SET_COEF_INDEX, SET_PROC_COEF, GET_PROC_COEF,
    SET_CVT_CHAN_COUNT, GET_CVT_CHAN_COUNT,
    SET_GPIO_MASK, SET_GPIO_DIR, SET_GPIO_DATA,
    GET_GPIO_MASK, GET_GPIO_DIR, GET_GPIO_DATA,
}

# --- private bus coefficients
COEF_CTRL = 0x00
COEF_ADDR = 0x14
COEF_DATA = 0x15
COEF_CONTROL = 0x16
COEF_STATUS = 0x17
I2C_ENABLE = 0x08
I2C_ADDR_START = 0x14
I2C_STOP = 0x02
I2C_ADDR_ACK = 0x14
I2C_COMPLETE = 0x20

# --- amplifier 8-bit write addresses: U6400 LT, U6401 LW, U6500 RT, U6501 RW
TARGETS = {0xD8: "left tweeter (U6400)", 0xDA: "left woofer (U6401)",
           0xDC: "right tweeter (U6500)", 0xDE: "right woofer (U6501)"}

SILENT = 0xFFFFFFFF


class CodecSilent(RuntimeError):
    pass


def verb(nid, code, param=0):
    """Validate and send one verb. Returns the codec's response."""
    if not 0 <= nid <= 0xFF:
        raise ValueError(f"nid 0x{nid:x} out of range")
    if code not in ALLOWED_VERBS:
        raise ValueError(f"verb 0x{code:03x} is not in the allowlist")
    if not 0 <= param <= 0xFFFF:
        raise ValueError(f"param 0x{param:x} out of range")
    cmd = ["sudo", "-n", "hda-verb", DEVICE,
           f"0x{nid:02x}", f"0x{code:03x}", f"0x{param:04x}"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    out = res.stdout.strip().splitlines()
    for line in reversed(out):
        if line.startswith("value ="):
            value = int(line.split("=")[1].strip(), 16)
            if value == SILENT:
                raise CodecSilent(
                    f"no response to nid 0x{nid:02x} verb 0x{code:03x} "
                    f"param 0x{param:04x} (codec suspended?)")
            return value
    raise RuntimeError(f"unparseable hda-verb output: {res.stdout!r} {res.stderr!r}")


def coef_get(index):
    verb(VENDOR_NID, SET_COEF_INDEX, index)
    return verb(VENDOR_NID, GET_PROC_COEF, 0)


def coef_set(index, value):
    verb(VENDOR_NID, SET_COEF_INDEX, index)
    verb(VENDOR_NID, SET_PROC_COEF, value)


def status():
    """Read-only: controller state plus the speaker path registers."""
    ctrl = coef_get(COEF_CTRL)
    print(f"  coef 0x00 (enable)   = 0x{ctrl:04x}"
          f"   I2C {'enabled' if ctrl & I2C_ENABLE else 'DISABLED'}")
    print(f"  coef 0x14 (address)  = 0x{coef_get(COEF_ADDR):04x}")
    print(f"  coef 0x15 (data)     = 0x{coef_get(COEF_DATA):04x}")
    print(f"  coef 0x16 (control)  = 0x{coef_get(COEF_CONTROL):04x}")
    print(f"  coef 0x17 (status)   = 0x{coef_get(COEF_STATUS):04x}")
    mask = verb(GPIO_NID, GET_GPIO_MASK, 0)
    direction = verb(GPIO_NID, GET_GPIO_DIR, 0)
    data = verb(GPIO_NID, GET_GPIO_DATA, 0)
    print(f"  GPIO mask/dir/data   = 0x{mask:02x} / 0x{direction:02x} / 0x{data:02x}")
    tx1 = verb(0x0A, GET_CVT_CHAN_COUNT, 0)
    tx2 = verb(0x0B, GET_CVT_CHAN_COUNT, 0)
    print(f"  converter chan count = 0x0a:0x{tx1:x}  0x0b:0x{tx2:x}")
    return ctrl


def reset(control):
    """Clear and restore the I2C enable bit, 20 ms each side."""
    coef_set(COEF_CTRL, control & ~I2C_ENABLE)
    time.sleep(0.021)
    coef_set(COEF_CTRL, control)
    time.sleep(0.021)


def address_ack(target, control, verbose=False):
    """Reset, address `target`, poll for its ACK. No register is written."""
    reset(control)
    coef_set(COEF_ADDR, target)
    coef_set(COEF_CONTROL, I2C_ADDR_START)
    for attempt in range(20):
        value = coef_get(COEF_STATUS)
        if verbose:
            print(f"    status[{attempt:2d}] = 0x{value:04x}")
        if value & I2C_ADDR_ACK == I2C_ADDR_ACK:
            return value
        time.sleep(0.0015)
    return None


def probe(control, verbose=False):
    results = {}
    for target in TARGETS:
        value = address_ack(target, control, verbose)
        results[target] = value
        if value is None:
            print(f"  0x{target:02x} {TARGETS[target]:22s} NO ACK")
        else:
            print(f"  0x{target:02x} {TARGETS[target]:22s} ACK "
                  f"(status 0x{value:04x})")
    reset(control)
    coef_set(COEF_CONTROL, I2C_STOP)
    return results


COMMON_INIT = ((0x01, 0xFF), (0x02, 0xC4), (0x04, 0xCF),
               (0x06, 0x51), (0x08, 0x10))
SPEAKER_PATH = {"cvt": (0x01, 0x01), "gpio_mask": 0x31, "gpio_dir": 0x31,
                "gpio_data": 0x21}


def write_reg(target, register, value, control):
    """One complete private-bus write: reset, address, reg, value, stop."""
    reset(control)
    coef_set(COEF_ADDR, target)
    coef_set(COEF_CONTROL, I2C_ADDR_START)
    for _ in range(20):
        if coef_get(COEF_STATUS) & I2C_ADDR_ACK == I2C_ADDR_ACK:
            break
        time.sleep(0.0015)
    else:
        raise RuntimeError(f"amp 0x{target:02x} did not acknowledge")

    coef_set(COEF_DATA, register)
    coef_set(COEF_CONTROL, 0x06)
    coef_set(COEF_DATA, value)
    coef_set(COEF_CONTROL, I2C_STOP)
    for _ in range(20):
        if coef_get(COEF_STATUS) & 0xFFFF == I2C_COMPLETE:
            return
        time.sleep(0.0015)
    raise RuntimeError(f"amp 0x{target:02x} reg 0x{register:02x} did not complete")


def prime_speaker_path():
    """CVT + GPIO, before the amplifiers: the order the driver insists on."""
    for nid in (0x0A, 0x0B):
        verb(nid, SET_CVT_CHAN_COUNT, SPEAKER_PATH["cvt"][1])
    verb(GPIO_NID, SET_GPIO_MASK, SPEAKER_PATH["gpio_mask"])
    verb(GPIO_NID, SET_GPIO_DIR, SPEAKER_PATH["gpio_dir"])
    verb(GPIO_NID, SET_GPIO_DATA, SPEAKER_PATH["gpio_data"])


def ampstart(control):
    prime_speaker_path()
    for target in TARGETS:
        for register, value in COMMON_INIT:
            write_reg(target, register, value, control)
    for index, target in enumerate(TARGETS):
        write_reg(target, 0x03, 0x81 if index & 1 else 0x80, control)
    for target in TARGETS:
        write_reg(target, 0x01, 0xFD, control)


def ampstop(control):
    for target in TARGETS:
        write_reg(target, 0x01, 0xFF, control)


def pulse(hold=0.5):
    """SPKR_AMP_SD low -> high: the un-latch edge the TAS5758L needs."""
    verb(GPIO_NID, SET_GPIO_MASK, SPEAKER_PATH["gpio_mask"])
    verb(GPIO_NID, SET_GPIO_DIR, SPEAKER_PATH["gpio_dir"])
    verb(GPIO_NID, SET_GPIO_DATA, SPEAKER_PATH["gpio_data"] & ~0x01)
    time.sleep(hold)
    verb(GPIO_NID, SET_GPIO_DATA, SPEAKER_PATH["gpio_data"])


def main(argv=None):
    global DEVICE
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--device", default=DEVICE)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--status", action="store_true",
                       help="read the controller and speaker-path registers")
    group.add_argument("--probe", action="store_true",
                       help="reset the bus and ask each amplifier to acknowledge")
    group.add_argument("--start", action="store_true",
                       help="write the amplifier init sequence and start all four")
    group.add_argument("--stop", action="store_true",
                       help="write 0x01=0xff to all four (discrete shutdown)")
    group.add_argument("--pulse", action="store_true",
                       help="drive SPKR_AMP_SD low then high (un-latch the amps)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    DEVICE = args.device

    try:
        print(f"{DEVICE}")
        control = status()
        if args.status:
            return 0
        if not control & I2C_ENABLE:
            print("  I2C block is disabled; refusing to write", file=sys.stderr)
            return 2
        if args.probe:
            print("\naddress-acknowledge probe (writes no amplifier register)")
            results = probe(control, args.verbose)
            acked = [t for t, v in results.items() if v is not None]
            print(f"\n{len(acked)}/4 amplifiers acknowledged")
            return 0 if len(acked) == 4 else 1
        if args.start:
            print("\nstarting amplifiers: 5 init registers x4, channel, 0x01=0xfd")
            action = lambda: ampstart(control)  # noqa: E731
        elif args.pulse:
            print("\npulsing SPKR_AMP_SD low -> high")
            action = pulse
        else:
            print("\nstopping amplifiers: 0x01=0xff x4")
            action = lambda: ampstop(control)  # noqa: E731
        started = time.monotonic()
        try:
            action()
        finally:
            print(f"  {time.monotonic() - started:.1f}s")
        print("done")
        return 0
    except (CodecSilent, RuntimeError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 3

if __name__ == "__main__":
    sys.exit(main())
