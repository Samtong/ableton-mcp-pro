# FabFilter Saturn 2 over MCP

Checked on 2026-12-06 in Live 12.0.15 (VST3).

- Inventory: [saturn-2.params.json](saturn-2.params.json).
- Configuration: `configs/VST3s/FabFilter/Saturn 2/Default.appc`.

## Loading

URI: `query:Plugins#VST3:FabFilter:Saturn%202`. It is an audio effect.

The load call returns before the device exists, so re-read `get_track_info`.

## What exists vs what Live sees

The plug-in has 956 parameters, mostly modulation: 6 XLFOs with step sequences, 50 modulation slots,
envelope generators and followers, and XY controllers.

The default configuration exposes **96**:

- **Global (7):** `Input Gain`, `Output Gain`, `Mix`, `Bypass`, `Input Pan`, `Output Pan`,
  `Channel Mode`.
- **Bands 1–6 (15 each, 14 for band 6):** `Enabled`, `Style`, `Drive`, `Dynamics`,
  `Feedback Amount`, `Feedback Frequency`, `Bass`, `Mid`, `Treble`, `Presence`, `Mix`, `Level`,
  `Pan`, `Crossover Frequency`, `Crossover Slope`.
  - Band 6 has no crossover: band N's crossover is its upper edge.

**Not automatable:** `Processing Mode` and `High Quality Mode` (Off / Good / Superb). Set them in
the plug-in window.

**Not exposed:** the modulation (XLFO, EG, EF, slots, XY). Saturn's modulation routing is not a
parameter either: set it in the plug-in window.

## Bands

**The number of bands is not a parameter.** A fresh Saturn has one band, yet `Band 1`–`Band 6
Enabled` all read `Enabled`. `Enabled` is the band's on/off switch, not whether it exists. Every
`Crossover Frequency` reads 40 Hz on a single-band instance.

Add or remove bands in the plug-in window (click on the band bar). Then set band N's crossover,
which is its upper edge. With one band, only the `Band 1` parameters matter.

**Counting the bands over MCP:** with N bands, `Band 1`…`Band N−1 Crossover Frequency` hold real
values and every later crossover reads 40 Hz (the last band has no upper edge). A band added in the
window copies its neighbour's settings (style, drive, mix); bands that do not exist keep the
defaults (Clean Tube, drive 0 %). Checked on 2026-12-06: after the user added two bands, the
crossovers read 229.58 Hz and 2257.1 Hz, and `Band 3 Crossover Frequency` read 40 Hz.

## Mapping

Values are normalized 0–1 in Live.

| Parameter | 0 | 0.25 | 0.5 | 0.75 | 1 | Rule |
|---|---|---|---|---|---|---|
| Drive, Mix (global and band) | 0 % | 25 % | 50 % | 75 % | 100 % | linear |
| Dynamics | −1 | −0.5 | 0 | +0.5 | +1 | linear: 2v − 1 |
| Bass, Mid, Treble, Presence | −24 dB | −12 | 0 | +12 | +24 dB | linear: 48v − 24 |
| Input Gain, Output Gain | −36 dB | −18 | 0 | +18 | +36 dB | linear: 72v − 36 |
| Band Level | −inf | −18 dB | 0 dB | +18 dB | +36 dB | not linear at the bottom: bisect |
| Feedback Frequency | 10 Hz | 31.6 Hz | 100 Hz | 316 Hz | 1 kHz | log: 10 × 100^v |
| Feedback Amount | 0 % | 5 % | 16 % | 50 % | 100 % | not linear: bisect |
| Crossover Frequency | 40 Hz | 184 Hz | 849 Hz | 3908 Hz | 18 kHz | log: 40 × 450^v |

### Selectors

A selector with N choices: choice i sits at i / (N − 1).

**Style** (28):
- Tube: Subtle Tube, Clean Tube, Warm Tube, Broken Tube.
- Tape: Subtle Tape, Clean Tape, Warm Tape, Old Tape.
- Amp: American Tweed Amp, American Plexi Amp, British Rock Amp, British Pop Amp, Smooth Amp,
  Crunchy Amp, Lead Amp, Screaming Amp, Power Amp.
- Saturation: Subtle Saturation, Gentle Saturation, Heavy Saturation.
- Transformer: Subtle Transformer, Gentle Transformer, Warm Transformer.
- FX: Smudge, Breakdown, Foldback, Rectify, Destroy.

Example: Warm Tape = 6/27 = 0.2222.

**Other selectors:**

| Selector | Choices |
|---|---|
| Crossover Slope (5) | 6, 12, 24, 36, 48 dB/oct |
| Channel Mode (2) | Left/Right, Mid/Side |
| Enabled, Bypass | off / on |
