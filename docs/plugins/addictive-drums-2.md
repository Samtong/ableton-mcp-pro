# Addictive Drums 2 (XLN Audio) over MCP

Checked on 2026-12-06 in Live 12.0.15 (VST3).

- Inventory: [addictive-drums-2.params.json](addictive-drums-2.params.json).
- Configuration: `configs/VST3s/XLN Audio/Addictive Drums 2/Default.appc`, chosen by hand in Live.
- Keymap: below, from XLN's official keymap (2021-06-02).

## Loading

URI: `query:Plugins#VST3:XLN%20Audio:Addictive%20Drums%202`. It is an instrument, so load it on a
MIDI track.

The load call returns before the device exists, so re-read `get_track_info`.

## What exists vs what Live sees

The plug-in has 308 parameters, all of them mixer and kit-piece settings.

**Per kit piece** (Kick, Snare, HiHat, Tom 1–4, Cym 1–4, Ride1–2, Flex1–3):
- `Level`, `Solo`, `Mute`;
- `OH Level`, `OH Pan`, `OH Width` (overheads);
- `RM Level`, `RM Pan`, `RM Width` (room);
- `PitchMain`, `PitchOhRm`;
- `Filter Lo`, `Filter Hi`.

**Mixer channels:** `Ch <piece> Level/Pan/Solo/Mute`, plus the OH, Room, Bus, Send 1/2 and Master
channels.

**Not parameters:** the kit, the samples, the beats, and the channel FX (EQ, compressor, tape,
distortion, effects returns). Choose them in the plug-in window.

The default configuration exposes **128**, Live's maximum. It was chosen by hand: levels,
OH/room levels, the low filter and pitch of the main pieces, the mixer channel levels and pans, and
the bus, room, master and send channels.

Some parameters are left out, for example `Ch Snare Level`, `Ch Kick Pan` and every Solo/Mute.
To add one, drop another from the file and reinstall it with `tools/plugin_config.py`.

**Parameter IDs are hashes** (e.g. `Kick Level` = 1692305706), not indices. Take them from the
installed `Default.appc`: this plug-in reports no parameters to `tools/vst3_params.py`.

## Mapping

Values are normalized 0–1 in Live.

| Parameter | 0 | 0.25 | 0.5 | 0.75 | 1 | Rule |
|---|---|---|---|---|---|---|
| Level, OH/RM Level, Ch Level | −inf | −23 dB | −11 dB | −0.33 dB | +10 dB | not linear: bisect (0 dB ≈ 0.755) |
| PitchMain | **+12 st** | +6 | 0 | −6 | **−12 st** | **inverted**: st = 12 − 24v |
| Filter Lo, Filter Hi | 20 Hz | 112 Hz | 632 Hz | 3557 Hz | 20 kHz | log: 20 × 1000^v |
| Pan | <100 (L) | <50 | 0 | >50 | >100 (R) | linear, 0.5 = centre |
| Width | −100 % | −50 % | 0 % | +50 % | +100 % | linear: 200v − 100 |

## Keymap

Notes are named the way **Live** names them: **60 = C3**, so 36 = C1. Always give pitches as MIDI
number + Live name.

| MIDI | Live | Piece | Stroke |
|---|---|---|---|
| **36** | **C1** | **Kick** | |
| 37 | C#1 | Snare | Rimshot |
| 38 | D1 | Snare | Open Hit |
| 39 | D#1 | Snare | Rimshot (dbl) |
| 40 | E1 | Snare | Open Hit (dbl) |
| 41 | F1 | Snare | Shallow Rimshot |
| 42 | F#1 | Snare | SideStick |
| 43 | G1 | Snare | Shallow Hit |
| 44 | G#1 | Snare | RimClick |
| 45 | A1 | Ride 1 | Tip (dbl) |
| 46 | A#1 | Cymbal 1 | Hit (dbl) |
| 47 | B1 | Flexi 1 | Hit A |
| 48 | C2 | HiHat | Pedal Closed |
| 49 / 51 | C#2 / D#2 | HiHat | Closed 1 / Closed 2, Tip |
| 50 / 52 | D2 / E2 | HiHat | Closed 1 / Closed 2, Shaft |
| 53 | F2 | HiHat | Closed Bell |
| 54–57 | F#2–A2 | HiHat | Open A–D (A = least open) |
| 58 | A#2 | HiHat | Open Bell |
| 59 | B2 | HiHat | Pedal Open |
| **60–63** | **C3–D#3** | **Ride 1** | Tip, Bell, Shaft, Choke |
| 65 / 67 / 69 / 71 | F3 / G3 / A3 / B3 | Tom 4 / 3 / 2 / 1 | Open Hit (+1 = Rimshot) |
| 73, 74, 76 | C#4, D4, E4 | Flexi 1 | Hit B, C, D |
| 75 | D#4 | Snare | Sticks |
| 77 / 78 | F4 / F#4 | Cymbal 1 | Hit / Choke |
| 79 / 80 | G4 / G#4 | Cymbal 2 | Hit / Choke |
| 81 / 82 | A4 / A#4 | Cymbal 3 | Hit / Choke |
| 84–87 | C5–D#5 | Ride 2 | Tip, Bell, Shaft, Choke |
| 89–94 | F5–A#5 | Cymbals 4, 5, 6 | Hit / Choke pairs |
| 96–99 | C6–D#6 | Flexi 2 | Hit A–D |
| 100–103 | E6–G6 | Flexi 3 | Hit A–D |
| 26–35 | D0–B0 | Snare | brushes only (sweeps) |
| 3–9 | D#-2–A-2 | CC position notes | not for patterns |

### Traps

- **60 (C3) is the Ride 1 tip, not the kick.** A kick file written at C3 plays the ride on AD2.
- **49 is a closed hi-hat, not a crash.** The crashes are 77 and 79.
- Not every kit fills every slot. For example, Reel Machines *Tape 808 Dry* has Ride 2, Cym 4–6,
  Flexi 2 and Flexi 3 empty, and Flexi 1 is "Percussion, 808".
- Before judging a pattern on a new kit, play a keymap test (one note per beat) to hear which
  pieces answer. Never use a Flexi slot as a clap without testing it.

## Writing drum patterns for AD2

- **Write the notes straight into a clip.** Use `create_clip` + `add_notes_to_clip`, read them
  back with `get_clip_notes`, then `fire_clip`. Claude cannot see inside AD2 or hear it: ask the
  user to listen.
- **Check which project and track the notes are for** before applying a convention. Ask whether
  the AD2 track has its kick or whether a separate KICK track does it.
- **Kick separate or not:**
  - while sketching, everything goes in one AD2 clip, kick included, at 36;
  - for the mix, split it into a NOKICK clip (everything but 36) and a kick-only clip at 36.
  - Only time_do_not_travel puts the kick at C3 on separate KICK tracks, because those tracks are
    not AD2.
- **Style basics:**
  - trance / techno: four-on-the-floor kick, open hat on every off-beat, clap or snare on 2 and 4;
  - keep ghost notes at velocity 60 or higher, or they disappear.
- **For a dry electronic kit** (909/808 feel), AD2's rooms and overheads make any kit sound
  acoustic. Bring the `OH Level` and `RM Level` of every piece and `Ch OH Level` / `Ch Room Level`
  down, and keep `Ch Master Level` as the gain.
