# iMac16,2 (Late 2015) Internal Speakers Fix for Linux

Ubuntu sees the sound card, the level meter moves, and the built-in speakers stay
silent. On this machine there are two reasons: the stock `snd_hda_intel` driver
never tells the CS4208 to use 2-channel I²S framing and never switches on the
speaker depop FETs, and the four TAS5758L amplifiers latch into shutdown whenever
the codec is re-initialised.

This repo fixes both at the register level with a small root daemon, then puts a
PipeWire crossover in front of the four amplifiers so each driver only gets the
band it can play. The crossover follows Apple's own speaker DSP, decoded from
`AppleHDA.kext`.

**Tested on** Ubuntu 26.04.1 LTS, kernel `7.0.0-44-generic`, one iMac16,2 (21.5",
CS4208, SSID `0x106b8100`). The register fix is deterministic; the crossover
values are tuned to these particular drivers.

![GNOME sound settings showing iMac Built-in Speakers](assets/hero.png)

---

### Install

```bash
cd ~/Downloads
sudo apt-get install -y git alsa-tools
git clone https://github.com/punkyard/imac162-linux-audio.git
cd imac162-linux-audio
./install.sh
```

`alsa-tools` is what provides `hda-verb`; a bare Ubuntu has neither it nor `git`.
`install.sh` asks for sudo once and writes:

| Repo file | Installed as |
|---|---|
| `imac162-speakers.sh` | `/usr/local/sbin/imac162-speakers.sh` |
| `imac162-speakers.service` | `/etc/systemd/system/imac162-speakers.service` |
| `60-imac-crossover.conf` | `~/.config/pipewire/pipewire.conf.d/` |
| `51-imac-speakers.conf` | `~/.config/wireplumber/wireplumber.conf.d/` |
| — (created by the script) | `/etc/sudoers.d/50-imac-audio` |

Then **log out and back in once** — the amplifiers latch off on a cold codec init
— open **Settings → Sound**, select **“iMac Built-in Speakers”**, and play
something.

The clone is just the installer. The fix keeps working if you delete it; keep it
for the checks below, for re-tuning, and for uninstalling.

---

### Check

```bash
cd ~/Downloads/imac162-linux-audio && ./install.sh --check
```

It only reads. Expected (card number and volume will differ):

```
codec card: 1
GPIO mask: 0x31
GPIO data: 0x21
conv 0x0a:  0x1
conv 0x0b:  0x1
imac162-speakers: active
crossover sink:   id NN, volume 0.xx
```

`GPIO mask: 0x3` instead of `0x31` means the daemon is not doing its job. `GPIO
data: 0x31` instead of `0x21` is also fine — the two measure the same once the
amplifiers are un-latched (see Verifying on your machine).

---

### Verifying on your machine

`--check` tells you the registers look right. These two tools tell you whether the
amplifiers are actually making sound, and let you test a register value without
rebooting. Both need the codec to themselves — stop the desktop stack first, and
remember the CS4208 is **card 0** on some machines and **card 1** on others
(`hwC0D0` vs `hwC1D0`), so find it instead of assuming:

```bash
systemctl --user stop pipewire pipewire-pulse wireplumber
sudo systemctl stop imac162-speakers.service
grep -l 106b8100 /proc/asound/card*/codec#*     # tells you the card number
```

**`tools/ampstart.py`** — talks to the CS4208's private I²C bus (vendor node
`0x24`) and to the GPIO block.

```bash
sudo python3 tools/ampstart.py --status   # registers, I²C enabled, amps ACK?
sudo python3 tools/ampstart.py --probe    # address-ack only, no writes
sudo python3 tools/ampstart.py --pulse    # SPKR_AMP_SD low -> high (un-latch)
sudo python3 tools/ampstart.py --start    # amplifier init registers, 0x01=0xfd
sudo python3 tools/ampstart.py --stop     # 0x01=0xff to all four
```

Expected on a working iMac16,2: `coef 0x00 = 0xbc`, `coef 0x17 = 0x20` (last
transaction complete), all four amplifiers acknowledging at
`0xd8/0xda/0xdc/0xde`. Two findings worth knowing before you trust the register
writes: `--stop` really does silence the drivers, but `--start` does **not** bring
a latched amplifier back — only `--pulse` does, because the amps need the pin edge
and ignore their own registers. See the note on `0x21` vs `0x31` below.

Every verb is validated against an allowlist before it reaches the codec, on
purpose: a malformed verb (a doubled `0x`, say) times out the HDA controller, drops
it to `single_cmd` mode, and from then on every verb returns `0xffffffff` until the
module is reloaded.

**`tools/measure.py`** — plays a 440 Hz tone in one PCM slot at a time on `hw:0,0`
and records the built-in microphone, comparing the level of the played tone
(Goertzel) against its 330/1150 Hz neighbours.

```bash
python3 tools/measure.py                 # both GPIO data values, all four slots
python3 tools/measure.py --data 0x21     # one value
python3 tools/measure.py --dry-run       # is the audio path alive at all?
```

A clean run looks like this — noise floor single digits, two loud slots (the
woofers) and two quiet ones (the tweeters), the roughly 15× gap the crossover
implies:

```
 data slot  driver              tone   noise  ratio      rms  verdict
0x21    0  left tweeter         191       0  719.7      145  PLAYS
0x21    1  left woofer         3742       5  685.9     2801  PLAYS
0x21    2  right tweeter        279       1  303.7      209  PLAYS
0x21    3  right woofer        3386       5  678.7     2579  PLAYS
```

The microphone is a **single capsule**, so these numbers separate *channels*, not
left from right — the driver names are inherited from Apple's layout, not measured.
If a slot reads silent while the others play, pulse `SPKR_AMP_SD` and measure
again before concluding anything is broken: a latched amplifier produces exactly
that signature, and it is the single most misleading state on this machine.

**`0x21` or `0x31`?** Both work. The GPIO data byte carries the depop FET lines
(bit 4 `DFET_OPENUS`, bit 5 `DFET_OPENCH`) plus bit 0; measured on a clean un-latch
the two values differ by under 3 %, inside run-to-run noise. `0x31` is what the
daemon and the other CS4208 fixups use. Because this bit has no value unless the
amplifiers are un-latched, the same GPIO byte can look "wrong" when the real fault
is a latched amp.

When you are done, put the desktop back — **including `pipewire-pulse`**, which is
a separate service and is what most applications actually talk to:

```bash
sudo systemctl start imac162-speakers.service
systemctl --user start pipewire-pulse.socket wireplumber
systemctl --user is-active pipewire pipewire-pulse wireplumber   # expect 3x active
```

If the speakers are still silent at this point while the registers read `mask 0x31`,
the amplifiers are latched: `sudo python3 tools/ampstart.py --pulse`.

---

### Sound

The amplifiers have **no volume register** — they are either on or off. All
loudness is software: the sink volume (your slider) and the gain inside the
crossover.

The crossover is generated, so tuning is one edit plus three commands, from the
repo folder:

```bash
cd ~/Downloads/imac162-linux-audio
nano tools/make_filter_chain.py          # the constants at the top are the tuning
python3 tools/make_filter_chain.py
cp 60-imac-crossover.conf ~/.config/pipewire/pipewire.conf.d/
systemctl --user restart pipewire pipewire-pulse wireplumber
```

| Stage | Value |
|---|---|
| Input highpass | 60 Hz, 2 sections |
| Resonance cuts | 120, 165, 200, 320, 630, 1 k, 2.1 k, 8 k |
| Pre-gain | `0.56` (−5 dB) |
| Woofer | 100 Hz highpass, 1.4 kHz lowpass ×3 (6th order), cuts at 233/336/547 Hz, notch 2.5 kHz |
| Tweeter | 2.4 kHz highpass ×2 (4th order, Q 0.82), boosts at 1.87/2.0 kHz, `0.60` gain |

Two things here are not obvious, and both come from Apple's tuning. Equalisation
is almost entirely **cuts** at cabinet resonances — boosting bass is what makes
these drivers sound harsh. And the crossover is **asymmetric**: a wide gap between
the woofer's lowpass and the tweeter's highpass, filled with peaking boosts, where
a symmetric 800 Hz split leaves 1–3 kHz far too loud.

The ceiling is the woofers. `PRE_GAIN` buys headroom: `0.7` is louder, distortion
returns above ~0.75; `0.45` is cleaner. At 100 % volume with full-scale input,
3rd-harmonic distortion measures 2.0 % at 440 Hz and 6.5 % at 110 Hz.

---

### Headphones

Plugging headphones in **switches the card to a stereo profile**, which destroys the
4-channel sink both filter chains target — so the speakers stop working until you
switch back. That is a known limitation, not a fault. The headphone amp is also muted
by default, because `soft-mixer = true` (needed for the speakers) stops anything from
programming codec amps.

Listen on headphones:

```sh
wpctl set-profile 52 2          # 52 = alsa_card.pci-0000_00_1b.0, from `wpctl inspect`
I=$(wpctl status | awk '/iMac Headphones/{gsub(/\./,"",$1); print $1; exit}')
wpctl set-default "$I"
amixer -c0 cset numid=2 on      # Headphone Playback Switch
amixer -c0 cset numid=1 108     # Headphone Playback Volume (max 127)
```

Back to the speakers:

```sh
wpctl set-profile 52 8
wpctl set-default 37
sudo systemctl kill -s HUP imac162-speakers
```

One trap worth stating: while the crossover is active, the headphone pin receives only
slot 0 of the 4-channel stream — the **left tweeter**, highpassed at 2.4 kHz. A 440 Hz
test tone is filtered out completely and the headphones sound broken while working
fine. Test with 3 kHz or with music.

---

### If something is wrong

| Symptom | Fix |
|---|---|
| Silent after boot, works after logout/login | `sudo systemctl restart imac162-speakers` |
| Silent after a jack event, `suspend`/`resume`, or a codec reload | `sudo systemctl kill -s HUP imac162-speakers` — forces the un-latch without a restart |
| No sound in any application, and nothing appears under `wpctl status` → Streams | `systemctl --user start pipewire-pulse.socket pipewire-pulse` — the PulseAudio shim is a separate service from `pipewire`, and most applications talk to it |
| One application silent while others are fine, and it has no stream in `wpctl status` | it started while `pipewire-pulse` was down and never reconnected: quit and reopen it (browsers are the usual case — a window close is not enough, the child processes linger) |
| Audible but far quieter than the slider says | `python3 tools/fix_saved_volume.py`, then restart PipeWire — WirePlumber had cached a low volume |
| Volume jumps back up after you lower it | `systemctl --user list-unit-files \| grep imac162` should show nothing |
| Harsh or distorted at high volume | lower `PRE_GAIN` (see Sound) |
| No `imac_speakers` sink in `wpctl status` | `journalctl --user -u pipewire --since -2min \| grep -i filter` |
| `GPIO mask` stuck at `0x3` | `sudo apt-get install -y alsa-tools`, then restart the service |

`fix_saved_volume.py` exists because WirePlumber re-applies a remembered volume at
every start, and during development that value was once saved at 0.195 — the
speakers came back five times too quiet with every slider at maximum. It repairs
the saved state once and never touches the live volume: anything that *forces*
the volume in a loop fights your slider, which was a bug in an earlier version of
this fix.

---

### Uninstall

```bash
sudo systemctl disable --now imac162-speakers.service
sudo rm /etc/systemd/system/imac162-speakers.service /usr/local/sbin/imac162-speakers.sh
sudo rm /etc/sudoers.d/50-imac-audio
sudo systemctl daemon-reload
rm ~/.config/pipewire/pipewire.conf.d/60-imac-crossover.conf
rm ~/.config/wireplumber/wireplumber.conf.d/51-imac-speakers.conf
systemctl --user restart pipewire pipewire-pulse wireplumber
```

---

### Credits

Many thanks to **Mircea Ungureanu (EasierIT)** — <https://easierit.com.au/imac-linux-audio-fix.html>
— who documented the CS4208 private I²C bus and the amplifier sequence before
anyone else, then sent the DKMS source when asked. Two things in this fix came
straight from his work: the amplifier register map, and the finding that GPIO0
alone was not enough. He also took the `SPKR_AMP_SD` pulse on report and shipped
it as v0.3 of his driver, with a 500 ms hold measured here. His C code is not
used in this repo; the sequence and the measurements are our own.

---

### References

- [Apple's speaker DSP, decoded](https://github.com/MrHogun/imac-a2115-linux-audio) — `layout16-dsp.json`, the crossover/gain structure used here
- [davidjo/snd_hda_macbookpro #179](https://github.com/davidjo/snd_hda_macbookpro/issues/179) — how `DspEqualization32` blocks decode to biquads
- [MacBook8,1 fix, same CS4208](https://github.com/ukbodypilot/macbook8-1-linux-speaker-fix)
- [zerofox3d/iMac16-2-linux](https://github.com/zerofox3d/imac16-2-linux)
- [EasierIT iMac audio fix](https://easierit.com.au/imac-linux-audio-fix.html)

---

### License

MIT, Copyright (c) 2026 punkyard — see [LICENSE](LICENSE).

---

<p align="center"><sub>made with ⏳ by <a href="https://github.com/punkyard">punkyard</a></sub></p>
