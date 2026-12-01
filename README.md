# iMac16,2 (Late 2015) Internal Speakers Fix for Linux (tested on Ubuntu 26.04.1 LTS)

**Hardware:** iMac16,2 (Late 2015, 21.5"), Cirrus Logic CS4208 codec, 4× TAS5758L amplifiers, SSID `0x106b8100`.

**Problem:** Internal speakers are silent on Ubuntu (and other distros) because the stock `snd_hda_intel` driver never enables the second I²S port (right woofer) and never drives the speaker depop FETs. The amplifiers also latch into shutdown after a codec reset.

**Solution:** A tiny root service re-asserts the correct converter framing and GPIO settings whenever needed, plus a PipeWire filter-chain for a proper bi-amped crossover.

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

Then log out and back in once, open **Settings → Sound**, select **“iMac Built-in
Speakers”**, and play something.

Verify later with:

```bash
cd ~/Downloads/imac162-linux-audio && ./install.sh --check
```

---

## 🛠️ Installation

Run everything from a folder you keep source code in — `~/Downloads` in the
examples below. Start by going there:

```bash
cd ~/Downloads
```

Then install the two packages this needs (`alsa-tools` is what provides
`hda-verb`; a bare Ubuntu has neither):

```bash
sudo apt-get install -y git alsa-tools
```

Clone the repo. `git clone` creates a folder named after the repository **in the
directory you are in**, so this gives you `~/Downloads/imac162-linux-audio`:

```bash
git clone https://github.com/punkyard/imac162-linux-audio.git
cd imac162-linux-audio
```

Install — asks for your sudo password once:

```bash
./install.sh
```

Nothing is installed inside that folder. `install.sh` copies the files to:

| Installed file | Purpose |
|---|---|
| `/usr/local/sbin/imac162-speakers.sh` | codec daemon |
| `/etc/systemd/system/imac162-speakers.service` | runs the daemon at boot |
| `/etc/sudoers.d/50-imac-audio` | lets the daemon use `hda-verb` without a prompt |
| `~/.config/pipewire/pipewire.conf.d/60-imac-crossover.conf` | the crossover |
| `~/.config/wireplumber/wireplumber.conf.d/51-imac-speakers.conf` | sink naming, soft mixer |

You can delete `~/Downloads/imac162-linux-audio` afterwards and the fix keeps
working. Keep it if you want to re-tune the sound or uninstall later.

### Then, once

1. **Log out and back in** (or reboot). The amplifiers latch into shutdown on a
   cold codec init; the daemon pulses them back only after the codec exists.
2. In **Settings → Sound**, pick output device **“iMac Built-in Speakers”**.
3. Play something.

### Verify any time

```bash
cd ~/Downloads/imac162-linux-audio
./install.sh --check
```

It prints the codec registers and service state, and says what the expected
values are. `--check` never changes anything.

### Manual installation

<details>
<summary>What the script does, step by step</summary>

```bash
# 1. root daemon: converter framing + GPIO + amplifier un-latch
sudo install -m 755 imac162-speakers.sh /usr/local/sbin/
sudo install -m 644 imac162-speakers.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now imac162-speakers.service

# 2. let the user (and the scripts) talk to the codec without a password
echo "$USER ALL=(root) NOPASSWD: /usr/bin/hda-verb" | sudo tee /etc/sudoers.d/50-imac-audio
sudo chmod 440 /etc/sudoers.d/50-imac-audio

# 3. crossover + WirePlumber rules
mkdir -p ~/.config/pipewire/pipewire.conf.d ~/.config/wireplumber/wireplumber.conf.d
cp 60-imac-crossover.conf ~/.config/pipewire/pipewire.conf.d/
cp 51-imac-speakers.conf  ~/.config/wireplumber/wireplumber.conf.d/

# 4. repair a stale saved volume (one-shot, does not touch the slider)
python3 tools/fix_saved_volume.py

# 5. restart audio
systemctl --user restart pipewire pipewire-pulse wireplumber
```

</details>

---

## 🔊 Volume & Tuning

The TAS5758L amplifiers have **no volume register** — they are on or off. Loudness
is therefore set entirely in software, in two places:

1. **Sink volume** (what the volume slider / media keys change).
2. **Crossover gain** in `60-imac-crossover.conf`.

### The stale-volume trap (this is what makes the speakers quiet)

WirePlumber remembers a per-node volume and re-applies it at every start. During
development that remembered value had been saved at **0.195**, so the speakers
came back ~5x too quiet even with every slider at maximum.

`tools/fix_saved_volume.py` repairs that **once** (`install.sh` runs it). It only
rewrites the saved state, never the live volume:

```bash
python3 tools/fix_saved_volume.py
systemctl --user restart pipewire pipewire-pulse wireplumber
```

> **Do not** run a daemon that keeps forcing the volume — an earlier version of
> this fix did exactly that and the volume would jump back up by itself a second
> after you turned it down. The slider is yours; nothing here overrides it.

If the sound is still quiet, check the remembered values by hand:

```bash
wpctl status | sed -n '/Sinks:/,/Sources:/p'             # live sink volumes
grep iMac ~/.local/state/wireplumber/stream-properties   # saved volumes
```

### Tuning the balance

The chain is **generated** — edit `tools/make_filter_chain.py` and re-run it:

```bash
python3 tools/make_filter_chain.py           # rewrites 60-imac-crossover.conf
cp 60-imac-crossover.conf ~/.config/pipewire/pipewire.conf.d/
systemctl --user restart pipewire pipewire-pulse wireplumber
```

Structure (all values are constants at the top of the generator):

| Stage | Value | Why |
|---|---|---|
| Input highpass | 60 Hz, 2 sections | Apple's `DspEqualization32` starts with two ~60 Hz highpasses |
| Resonance cuts | 120, 165, 200, 320, 630, 1 k, 2.1 k, 8 k | measured cabinet/cone modes; **cuts, never boosts** |
| Pre-gain | `0.56` (−5 dB) | Apple's `DspGainStage` is 0.564; this is the headroom that kills distortion |
| Woofer highpass | 100 Hz | excursion limit of these small woofers |
| Woofer lowpass | 1.4 kHz ×3 (6th order) | measured: woofer and tweeter are equally loud at ~1.4 kHz |
| Woofer cuts | 233, 336, 547 Hz, notch 2.5 kHz | Apple's woofer EQ: −7.7, −10.6, −8.8 dB, notch −24 dB |
| Tweeter highpass | 2.4 kHz ×2 (4th order), Q 0.82 | Apple uses 2.99 kHz with Q 0.82 per section; we measured the tweeter taking over at ~2.4 kHz |
| Tweeter boost | 1.87 k, 2.0 k (+5 dB) | fills the dip between the two crossover corners, as Apple does |
| Tweeter gain | `0.60` (−4.4 dB) | measured: the tweeter is ~6 dB more efficient than the woofer |

**Why asymmetric?** Apple's own crossover is: woofers 6th-order lowpass at
1.39 kHz, tweeters 4th-order highpass at 3.0 kHz, tweeter branch −2.5 dB. The
gap between the two corners is filled with peaking boosts. A symmetric 800 Hz
LP/HP pair — the obvious hand-tuned choice — makes the 1–3 kHz band too hot,
which is exactly the harsh, distorted sound you get at high volume.

### If it is still not loud enough

The ceiling is the woofers, not the software. Raise `PRE_GAIN` (e.g. `0.7`) and
regenerate; distortion comes back above ~0.75. Lower it to `0.45` for maximum
cleanliness. Measured at 100 % sink volume with the shipping values:

| Test signal | 3rd-harmonic distortion |
|---|---|
| 440 Hz at full scale | 2.0 % |
| 110 Hz at full scale | 6.5 % (was 12 % before the low-band cuts) |

---

## 🧪 Verify it works

```bash
# Check the service
systemctl status imac162-speakers.service

# Check codec state
sudo hda-verb /dev/snd/hwC1D0 0x01 0x0f16 0   # should print mask=0x31
sudo hda-verb /dev/snd/hwC1D0 0x0a 0x0f2d 0   # should print 0x1
sudo hda-verb /dev/snd/hwC1D0 0x0b 0x0f2d 0   # should print 0x1

# Play a test tone
pw-play --target imac_speakers /usr/share/sounds/freedesktop/stereo/test-speaker.wav
```

---

## 📁 Files in this repo

| File | Purpose |
|---|---|
| `imac162-speakers.sh` | Root watcher script (converters + GPIO + amp un-latch) |
| `imac162-speakers.service` | Systemd unit (system) |
| `tools/fix_saved_volume.py` | One-shot repair of a stale saved volume |
| `60-imac-crossover.conf` | Generated PipeWire crossover filter-chain |
| `tools/make_filter_chain.py` | Generator for the filter chain (edit this, not the .conf) |
| `51-imac-speakers.conf` | WirePlumber pins & soft-mixer |
| `LICENSE` | MIT License |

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

- [Apple's speaker DSP, decoded (`layout16-dsp.json`)](https://github.com/MrHogun/imac-a2115-linux-audio) — the source of the crossover/gain structure used here
- [davidjo/snd_hda_macbookpro issue #179](https://github.com/davidjo/snd_hda_macbookpro/issues/179) — how Apple's `DspEqualization32` blocks decode to biquads
- [MacBook8,1 Linux speaker fix (same CS4208)](https://github.com/ukbodypilot/macbook8-1-linux-speaker-fix)
- [zerofox3d iMac16-2 Linux](https://github.com/zerofox3d/imac16-2-linux)
- [EasierIT iMac Linux audio fix](https://easierit.com.au/imac-linux-audio-fix.html)
