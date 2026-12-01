# tools

## make_filter_chain.py

Generates `../60-imac-crossover.conf`. The values at the top of the script are the
whole tuning: crossover points, resonance cuts, per-branch gains and the pre-gain
that buys headroom. Edit those, run the script, copy the result to
`~/.config/pipewire/pipewire.conf.d/`, restart PipeWire.

The structure mirrors Apple's own speaker DSP, decoded from
`AppleHDA.kext/Contents/Resources/layout16.xml.zlib` by the
[imac-a2115-linux-audio](https://github.com/MrHogun/imac-a2115-linux-audio)
project (data: `layout16-dsp.json`). Apple's crossover is asymmetric — woofers
6th-order lowpass at 1.39 kHz, tweeters 4th-order highpass at 3.0 kHz, tweeter
branch −2.5 dB — and its equaliser is almost entirely *cuts* at cabinet
resonances plus a −5 dB gain stage. That structure is what keeps these small
drivers from distorting at high volume; a symmetric hand-tuned crossover with
bass boost is what makes them sound harsh.
