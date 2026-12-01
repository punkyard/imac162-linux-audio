# iMac16,2 (Late 2015) Internal Speakers Fix for Linux (tested on Ubuntu 26.04.1 LTS)

**Hardware:** iMac16,2 (Late 2015, 21.5"), Cirrus Logic CS4208 codec, 4× TAS5758L
amplifiers, SSID `0x106b8100`.

**Problem:** internal speakers are silent on Linux because the stock
`snd_hda_intel` driver never sets the converters' 2-channel I²S framing and never
drives the speaker depop FETs. On top of that the TAS5758L amplifiers latch into
shutdown whenever the codec is re-initialised.

**Solution:** a small root daemon that fixes the codec at the register level,
plus a PipeWire crossover tuned like Apple's own speaker DSP.

**Tested on:** Ubuntu 26.04.1 LTS, kernel `7.0.0-44-generic`, one iMac16,2. Other
iMac16,x revisions share the codec but were not tested — the register part is
deterministic, the crossover values are tuned to these particular drivers.

![GNOME sound settings showing iMac Built-in Speakers](assets/hero.png)

---

## ⚡ Quick start

```bash
cd ~/Downloads
sudo apt-get install -y git alsa-tools
git clone https://github.com/punkyard/imac162-linux-audio.git
cd imac162-linux-audio
./install.sh
```

Then **log out and back in once**, open **Settings → Sound**, select
**“iMac Built-in Speakers”**, and play something.

Verify any time (changes nothing):

```bash
cd ~/Downloads/imac162-linux-audio && ./install.sh --check
```

`install.sh` asks for sudo once and writes five files:

| Path | Purpose |
|---|---|
| `/usr/local/sbin/imac162-speakers.sh` | codec daemon |
| `/etc/systemd/system/imac162-speakers.service` | runs it at boot |
| `/etc/sudoers.d/50-imac-audio` | lets the daemon call `hda-verb` |
| `~/.config/pipewire/pipewire.conf.d/60-imac-crossover.conf` | crossover |
| `~/.config/wireplumber/wireplumber.conf.d/51-imac-speakers.conf` | sink naming, soft mixer |

The clone folder is just the installer — delete it and the fix keeps working.
Keep it for `--check`, re-tuning or uninstalling.

---

## 🧪 Verify

```bash
cd ~/Downloads/imac162-linux-audio && ./install.sh --check
```

Expected (card number and volume will differ):

```
codec card: 1
GPIO mask: 0x31
GPIO data: 0x21
conv 0x0a:  0x1
conv 0x0b:  0x1
imac162-speakers: active
crossover sink:   id NN, volume 0.xx
```

If `GPIO mask` is `0x3` instead of `0x31`, the daemon is not doing its job — see
Troubleshooting.

---

## 🔊 Volume & Tuning

The TAS5758L amplifiers have **no volume register** — they are either on or off.
Loudness is software-only: the sink volume (your slider) and the crossover gain.

**The stale-volume trap.** WirePlumber re-applies a remembered volume at every
start. If the speakers ever come up far too quiet with the slider at maximum,
that remembered value is wrong. From the repo folder:

```bash
cd ~/Downloads/imac162-linux-audio
python3 tools/fix_saved_volume.py        # one-shot, repairs the saved state only
systemctl --user restart pipewire pipewire-pulse wireplumber
```

> Do **not** run anything in a loop to force the volume. An earlier version of
> this fix did, and the volume jumped back up a second after you turned it down.

**Tuning.** The chain is generated — edit `tools/make_filter_chain.py`, re-run it,
copy the result, restart PipeWire (again from the repo folder):

```bash
cd ~/Downloads/imac162-linux-audio
python3 tools/make_filter_chain.py
cp 60-imac-crossover.conf ~/.config/pipewire/pipewire.conf.d/
systemctl --user restart pipewire pipewire-pulse wireplumber
```

| Stage | Value | Why |
|---|---|---|
| Input highpass | 60 Hz, 2 sections | Apple's `DspEqualization32` starts with two ~60 Hz highpasses |
| Resonance cuts | 120, 165, 200, 320, 630, 1 k, 2.1 k, 8 k | measured cabinet/cone modes; **cuts, never boosts** |
| Pre-gain | `0.56` (−5 dB) | Apple's `DspGainStage` is 0.564; this headroom is what kills distortion |
| Woofer highpass | 100 Hz | excursion limit of these small woofers |
| Woofer lowpass | 1.4 kHz ×3 (6th order) | measured: woofer and tweeter are equally loud at ~1.4 kHz |
| Woofer cuts | 233, 336, 547 Hz, notch 2.5 kHz | Apple's woofer EQ: −7.7, −10.6, −8.8 dB, notch −24 dB |
| Tweeter highpass | 2.4 kHz ×2 (4th order), Q 0.82 | Apple uses 2.99 kHz with Q 0.82 per section |
| Tweeter boost | 1.87 k, 2.0 k (+5 dB) | fills the dip between the corners, as Apple does |
| Tweeter gain | `0.60` (−4.4 dB) | measured: the tweeter is ~6 dB more efficient than the woofer |

**Why asymmetric?** Apple's crossover is woofers 6th-order lowpass at 1.39 kHz,
tweeters 4th-order highpass at 3.0 kHz, tweeter branch −2.5 dB, with peaking
boosts filling the gap. A symmetric 800 Hz LP/HP pair — the obvious hand-tuned
choice — makes 1–3 kHz too hot, which is the harsh, distorted sound at volume.

**Loudness ceiling.** It's the woofers, not the software. Raise `PRE_GAIN` (e.g.
`0.7`) and regenerate; distortion returns above ~0.75. Lower to `0.45` for
maximum cleanliness. Measured at 100 % sink volume, full-scale input:

| Test signal | 3rd-harmonic distortion |
|---|---|
| 440 Hz | 2.0 % |
| 110 Hz | 6.5 % (was 12 % before the low-band cuts) |

---

## 🩺 Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Silent right after boot, works after logout/login | amplifiers latched off on cold codec init | `sudo systemctl restart imac162-speakers` |
| Audible but far too quiet | stale saved volume | `python3 tools/fix_saved_volume.py`, restart PipeWire |
| Volume snaps back up by itself | something forcing the volume | `systemctl --user list-unit-files \| grep imac162` should show nothing |
| Harsh / distorted at high volume | woofers at their limit | lower `PRE_GAIN` in `tools/make_filter_chain.py` |
| Nothing in `wpctl status` shows `imac_speakers` | crossover config not loaded | `journalctl --user -u pipewire --since -2min \| grep -i filter` |
| `install.sh --check` shows `mask=0x3` | daemon not running or `hda-verb` missing | `sudo apt-get install -y alsa-tools`, restart the service |

---

## 🗑️ Uninstall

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

## 📁 Files

| File | Purpose |
|---|---|
| `install.sh` | installer (`--check` to verify) |
| `imac162-speakers.sh` / `.service` | codec daemon: converters, GPIO, amp un-latch |
| `60-imac-crossover.conf` | generated PipeWire crossover |
| `tools/make_filter_chain.py` | generator — edit this, not the .conf |
| `tools/fix_saved_volume.py` | one-shot repair of a stale saved volume |
| `51-imac-speakers.conf` | WirePlumber pins & soft-mixer |

---

## 📜 MIT License

Copyright (c) 2026 punkyard

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

---

## 📚 References

- [Apple's speaker DSP, decoded (`layout16-dsp.json`)](https://github.com/MrHogun/imac-a2115-linux-audio) — source of the crossover/gain structure used here
- [davidjo/snd_hda_macbookpro issue #179](https://github.com/davidjo/snd_hda_macbookpro/issues/179) — how Apple's `DspEqualization32` blocks decode to biquads
- [MacBook8,1 Linux speaker fix (same CS4208)](https://github.com/ukbodypilot/macbook8-1-linux-speaker-fix)
- [zerofox3d iMac16-2 Linux](https://github.com/zerofox3d/imac16-2-linux)
- [EasierIT iMac Linux audio fix](https://easierit.com.au/imac-linux-audio-fix.html)
