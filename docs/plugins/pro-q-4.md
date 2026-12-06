# FabFilter Pro-Q 4 over MCP

Checked on 2026-12-06 in Live 12.0.15 (VST3).

- Inventory: [pro-q-4.params.json](pro-q-4.params.json).
- Configuration: `configs/VST3s/FabFilter/Pro-Q 4/Default.appc`.

## Loading

URI: `query:Plugins#VST3:FabFilter:Pro-Q%204`. It is an audio effect.

The load call returns before the device exists, so re-read `get_track_info`.

## What exists vs what Live sees

The plug-in has 581 parameters: 24 bands × 23, plus global and analyzer settings. 552 can be
automated.

The default configuration exposes **110**:

- **Global (6):** `Output Level`, `Output Pan`, `Auto Gain`, `Character`, `Gain Scale`, `Bypass`.
- **Bands 1–8 (13 each):** `Used`, `Enabled`, `Frequency`, `Gain`, `Q`, `Shape`, `Slope`,
  `Stereo Placement`, `Dynamics Enabled`, `Dynamic Range`, `Threshold`, `Attack`, `Release`.

`Processing Mode` (Zero Latency / Natural Phase / Linear Phase) is not automatable: set it in the
plug-in window. The same goes for the analyzer, the side-chain options, `Spectral` and bands 9–24.

## Making a band

A band exists only when `Band N Used` = Used:

1. Write 1 to `Band N Used`.
2. Set `Shape`, `Frequency`, `Gain` and `Q`.
3. Write 0 to `Band N Used` to remove the band.

Bands are numbered in creation order, not by frequency.

## Mapping

Values are normalized 0–1 in Live. Every display is readable: write, then read the display back.

| Parameter | 0 | 0.25 | 0.5 | 0.75 | 1 | Rule |
|---|---|---|---|---|---|---|
| Frequency | 10 Hz | 74 Hz | 548 Hz | 4054 Hz | 30 kHz | log: f = 10 × 3000^v |
| Gain, Dynamic Range | −30 dB | −15 | 0 | +15 | +30 dB | linear: 60 × v − 30 |
| Q | 0.025 | 0.158 | 1.0 | 6.3 | 40 | log: 0.025 × 1600^v |
| Slope | 0 | 15 | 30 | 60 dB/oct | Brickwall | stepped, not linear: bisect |
| Threshold | −90 dB | −45 | −30 | −15 | Auto | not linear: bisect |
| Attack, Release | 0 % | 25 % | 50 % | 75 % | 100 % | linear |
| Output Level | −inf | −18 dB | 0 dB | +18 dB | +36 dB | not linear above 0: bisect |
| Gain Scale | 0 % | 50 % | 100 % | 150 % | 200 % | linear |
| Output Pan | L | | C | | R | 0.5 = centre |

So for a given frequency: v = log10(f / 10) / log10(3000). For example, 120 Hz → 0.3104.

### Selectors

A selector with N choices: choice i sits at i / (N − 1).

| Selector | Choices |
|---|---|
| Shape (10) | Bell, Low Shelf, Low Cut, High Shelf, High Cut, Notch, Band Pass, Tilt Shelf, Flat Tilt, All Pass |
| Stereo Placement (5) | Left, Right, Stereo, Mid, Side |
| Character (3) | Clean, Subtle, Warm |
| Used, Enabled, Dynamics Enabled, Auto Gain, Bypass | off / on (write 0 or 1) |

## Example: high-pass at 120 Hz, 24 dB/oct, on band 1

| Parameter | Value |
|---|---|
| `Band 1 Used` | 1 |
| `Band 1 Shape` | 2/9 (Low Cut) |
| `Band 1 Frequency` | 0.3104 |
| `Band 1 Slope` | bisect until the display reads `24 dB/oct` |
