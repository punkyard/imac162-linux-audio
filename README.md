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

`GPIO mask: 0x3` instead of `0x31` means the daemon is not doing its job.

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

### If something is wrong

| Symptom | Fix |
|---|---|
| Silent after boot, works after logout/login | `sudo systemctl restart imac162-speakers` |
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
