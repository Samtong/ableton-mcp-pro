# Ableton MCP Pro — gotchas learned the hard way

## Reloading `AbletonMCP_Remote_Script/__init__.py` requires a FULL Ableton Live restart

Deselecting/reselecting "AbletonMCP" as the Control Surface in
**Preferences → Link/Tempo/MIDI** does **not** re-read the file from disk.
Ableton keeps the Python module already imported in memory and just
re-instantiates the control surface class from it. Any edit to
`AbletonMCP_Remote_Script/__init__.py` (new commands, bug fixes, etc.) only
takes effect after you **Quit Ableton Live completely (Cmd+Q) and reopen it**.
Toggling the preference is not enough and will silently keep running the old
code (leading to confusing "Unknown command" errors even though the source
file is correct and even though there's a real `Server thread started` /
`AbletonMCP initialized` log line in `Live x/Log.txt` — that log line just
confirms re-instantiation, not a fresh import).

The MCP server side (`MCP_Server/server.py`) is a normal persistent stdio
process managed by the MCP host (Claude Code) — editing it requires
restarting the Claude Code session (or the MCP connection) for changes to
take effect, same idea, different process.

## `Song.current_song_time` is applied asynchronously by Live's engine

Setting `self._song.current_song_time = x` and reading it back
**immediately in the same command** can return a stale/optimistic value —
sometimes even the value from the *previous* command, one call behind. A
tight retry loop with `time.sleep()` inside a single command does **not**
help, because that loop runs on Live's own main thread (via
`schedule_message`), which blocks the very thread that needs to process the
transport update.

The fix that actually works: split "move the playhead" and "act on the
current position" (e.g. `set_or_delete_cue()` to add/remove an arrangement
locator) into **two separate round-trip commands**, and confirm the position
really landed via a **separate** command (e.g. `get_arrangement_info`) rather
than trusting the return value of the command that set it. See
`_ensure_cue_at_current_time` / `_remove_cue_at_current_time` in the Remote
Script and `_goto_song_time` in `MCP_Server/server.py` for the pattern.

Also: if `get_arrangement_info` shows `"back_to_arranger": true`, the
transport can be extra flaky (likely because a session clip is still
queued/active). Call `set_back_to_arranger` + `stop_playback` first if
`set_song_time` isn't landing.

## `CuePoint.name` is READ-ONLY in the Remote Script API (this Live 12.0.15 build) — do not attempt to rename cue points via the API

Generic web research (Cycling '74 LOM docs, AbletonOSC source) suggested
`cue_point.name = "foo"` should work in Live 12. It does not, in this
Remote Script binding. Confirmed by direct introspection:

```
type(cp)  -> <class 'Song.CuePoint'>
dir(cp)   -> [..., 'add_name_listener', 'canonical_parent', 'jump', 'name',
              'name_has_listener', 'remove_name_listener', 'time',
              'time_has_listener', ...]
```

`name` exists (readable, observable via `add_name_listener`) but assigning
to it always raises `AttributeError: can't set attribute` — reproducible
100% of the time, on freshly-created cue points, regardless of timing/lag
workarounds. There is no `set_name()` or other setter method either — this
particular Python binding (`Song.CuePoint`, as exposed to Remote Scripts)
just doesn't expose a name setter, unlike whatever binding AbletonOSC or
Max for Live use.

**Practical consequence:** `add_locator`/`ensure_cue_at_current_time` can
still create a cue point at the right beat position (that part works
fine), but the `name` parameter is a no-op — the cue keeps Live's default
auto-incrementing name ("1", "2", "3", ...). If you need descriptive
locator names, the position is scriptable but the label is not: tell the
user which name goes with which beat position and have them rename each
one by hand (double-click the locator name in the Arrangement ruler — a
few seconds per locator, much faster than fighting this further).

Don't re-attempt `cp.name = x` fixes without new evidence — this was
checked directly via `dir()` on a live object, not inferred from behavior.

## ⚠️ NEVER drive arrangement RECORDING (Resampling → MIX_TEST) over MCP for the mixing render loop — it froze the transport AND destructively truncated the arrangement

Learned the very hard way in a `mixing-guide-mindpath` session (2026-07-06). The
skill's Red/Green step ("record the master to a MIX_TEST track set to input
Resampling") driven over MCP went catastrophic:

- After a few `set_record_mode` / `play_arrangement` / `stop_playback` /
  `delete_arrangement_clip` cycles, **Live's transport froze** (playhead stopped
  advancing; `get_arrangement_info` said `is_playing: true` but no audio
  rendered) and the recorded clips came out **silent (−240 dBFS)** or truncated
  to <1 s despite 45 s of wall-clock playback. An engine restart / long idle did
  NOT recover it.
- Far worse: the record/delete cycles **destructively cut the ENTIRE arrangement
  at a fixed beat (~260) across ALL tracks** — the whole techno drop
  (beats 304→432) was deleted on kick, sub, clap, hats and synth. So
  `delete_arrangement_clip` (and/or arrangement-record punch-in) behaves like a
  global *delete-time*, not a local clip delete. Only recovered because the user
  had a pre-session `.als` backup.

**Rules — do not repeat:**
1. For the Red/Green loop, **use manual export from the start** (ask the user:
   File → Export Audio, Rendered Track = Master, **Normalize OFF**, give you the
   WAV path). Do **not** automate Resampling recording over MCP. This is the
   skill's "Plan B" — treat it as Plan A.
2. **Never** run rapid `record_mode`/`play`/`stop`/`delete_arrangement_clip`
   cycles on a real project. There is no safe MCP "move arrangement clip" tool
   either — clip timing nudges are the user's job (by ear).
3. Restarting Ableton **clears undo history** → you cannot undo the truncation
   afterwards. Recovery = the user's `.als` backups (project root + `Backup/`).
   Find an intact one by `gzip`-decompressing the `.als` and regexing
   `CurrentStart`/`CurrentEnd` values to see how far the arrangement extends.

## Tempo automation makes transport position + metering unreadable over MCP

> Correction (2026-10-02): the dead meters below were most likely the `back_to_arranger`
> bug (see further down), not tempo automation. With the fix, meters and captures work
> fine outside the tempo ramp.

On a set with tempo automation (e.g. 128→135 BPM), during playback:
- `get_arrangement_info.current_song_time` returns **garbage/near-frozen** beat
  values (jumps around, doesn't advance linearly).
- `set_song_time` / `play_arrangement` **return-strings are wrong** (e.g. asked
  305, echoed "403.4") — the actual set may still be correct; **confirm with a
  separate `get_arrangement_info`** (same async gotcha as `current_song_time`
  above).
- `get_track_output_meter` returns **−120 dB constantly** — NOT a reliable
  "is audio playing" indicator.

Ground truth for "did audio actually render" = **the exported/recorded WAV on
disk** (analyze with soundfile), nothing else.

## MCP parameter mappings for mixing (verified this session)

- **Group / Return / Main tracks**: `get_track_info` and `get_arrangement_clips`
  **error** ("... have no Arm state / arrangement clips"). That's how you detect
  a group. You can still read/write their **devices** via
  `get_device_parameters(track, device_index)` (e.g. Utility+Bass Mono on a LOW
  group works fine).
- **`set_track_panning` expects 0.0–1.0** (0.5 = centre), NOT −1..1 — but
  `get_track_info.panning` **reads back −1..1** (0 = centre). Set `0.575` → reads
  `+0.15`. (Sending `-0.15` errors "Panning must be between 0.0 and 1.0".)
- **EQ Eight** per band: `N Filter On A` / `N Filter Type A` / `N Frequency A` /
  `N Gain A` / `N Resonance A`. Filter Type is quantised 0–7:
  **0=48dB low-cut, 1=12dB low-cut, 2=low-shelf, 3=bell, 4=notch, 5=high-shelf,
  6=12dB high-cut, 7=48dB high-cut.** Normalised `k/7` tends to **floor**
  (0.1428→value 0); use `(k+0.5)/7` to land value `k` reliably.
- **EQ Eight Frequency** is a raw 0–1 param (no Hz readback). Log map:
  `normalised ≈ ln(Hz/10) / ln(2205)` (~10 Hz–22 kHz). 100 Hz≈0.30, 300 Hz≈0.44,
  500 Hz≈0.51, 2 kHz≈0.69, 7 kHz≈0.85, 27 Hz≈0.13.
- **Glue Compressor**: Ratio stepped (0=2:1, 1=4:1, 2=10:1). Attack/Release
  stepped 0–6 (Attack value 6 = 30 ms; Release value 6 = Auto).
- **Limiter**: Ceiling is a *sample* ceiling — inter-sample **true-peak
  overshoots it by ~0.2–0.3 dB**, so set ceiling **−1.5** to keep true-peak
  ≤ −1.0 dBTP. Integrated LUFS tracks the Limiter input **Gain ~1:1** (peaks
  barely move LUFS) → `new_gain = gain + (target_LUFS − measured_LUFS)`.
- **Loading a device appends to the end** of the chain. Master often already has
  `Project Timer` (0) + `Monitoring Rack` (1); a LOW/BASS group often has a
  `Monitoring Rack` (0). So your loaded device lands at index 2+ / 1+. Re-read
  the chain; the `set_device_parameter` return echoes the resolved param name —
  use it to confirm you hit the intended device/band.

## Mixing lessons (mixing-guide-mindpath)

- **Macro-dynamic test** needs the export window to include a **loudness
  transition** (the entry into the drop), or a steady loop fails (<1.5 dB). But
  don't drag in too much sparse intro — it dilutes the octave spectrum. Pick the
  smallest window that has both full density AND one transition.
- **Shared-track EQ conflicts are unsolvable by EQ.** If two sounds on the same
  track need opposite treatment in the same band (here: a house lead too full at
  500 Hz vs a techno acid too scooped at 500 Hz), no master/track EQ satisfies
  both. Fix = **routing**: split them onto separate tracks (user does the
  arrangement split; then EQ each independently). This was the whole unlock of
  the mix.
- **Simulate the Limiter offline** (numpy: apply gain, clip to ceiling, re-measure
  LUFS/true-peak with pyloudnorm) on the last export before asking for a
  re-export — predictions are close enough to save a manual-export round-trip.
- True-peak ≤ −1 dBTP wants ceiling −1.5 (see Limiter note). LUFS premaster
  target −14..−10; leave it conservative (~−13) for a real mastering pass.

## Ne jamais croire un message d'erreur de version sans l'avoir vérifié sur ce build

`create_arrangement_midi_clip` échouait avec « Live version does not support
Track.create_midi_clip; need Live 11+ ». Le message était faux sur les deux points :
la méthode n'existe **pas** avant Live **12.1.10** (notes de version Live 12), et ce
build est **12.0.15**. La page LOM de Cycling '74 liste les méthodes du Live le plus
récent sans dire depuis quand elles existent — elle ne prouve donc rien sur ce build.

Trois réflexes, dans cet ordre :

1. **La version du build** :
   `defaults read "/Applications/Ableton Live 12 Suite.app/Contents/Info.plist" CFBundleShortVersionString`
2. **Ce que ce binaire expose vraiment**, sans redémarrer Live ni écrire de device M4L :
   `strings -n 6 "/Applications/Ableton Live 12 Suite.app/Contents/MacOS/Live"` puis
   chercher le nom de la méthode — les docstrings Python sont dans le binaire, groupées
   par classe (les méthodes de `Track` sont à côté de `delete_clip`, `duplicate_clip_slot`).
   C'est comme ça qu'on a établi que `create_audio_clip`, `delete_clip` et
   `duplicate_clip_to_arrangement` sont là en 12.0.15, mais pas `create_midi_clip`.
3. **Depuis quelle version** : les notes de version d'Ableton
   (ableton.com/en/release-notes/live-12/ et live-12-beta), pas la doc LOM.
   Attention aux fausses pistes : l'entrée « create_audio_clip / create_midi_clip » de
   12.2 concerne `TakeLane`, pas `Track`, et un fil de forum qui parle de « 12.0.5 »
   parlait de `ClipSlot.create_audio_clip` (Session), pas de la version Arrangement.

Corollaire : un `hasattr(...)` suivi d'un `raise` est un **constat**, jamais une preuve
de la version requise. Quand une méthode manque, chercher le chemin de repli qui existe
sur ce build (ici : clip Session temporaire + `duplicate_clip_to_arrangement`) plutôt que
de renvoyer « mets à jour Live ».

## Avant Live 12.2, `Track.create_midi_clip` / `create_audio_clip` ne renvoient rien

Le retour du clip créé n'est arrivé qu'en 12.2b13. Sur les versions antérieures l'appel
renvoie `None` : les notes n'étaient donc jamais écrites, en silence, même sur les builds
où la méthode existe (12.1.10 → 12.1.x). Ne pas se fier à la valeur de retour — retrouver
le clip dans `track.arrangement_clips` par sa position de départ (`_arrangement_clip_at`).

## La doc du repo dérive et finit par mentir

CLAUDE.md, README.md et NEXT_STEPS.md affirmaient « Arrangement is read-only » alors que
trois outils d'écriture d'arrangement existaient et étaient documentés ailleurs dans le
même README. Quand une capacité change, corriger **tous** les fichiers d'un coup :
`CLAUDE.md`, `README.md` (features + Known Limitations + prérequis), `NEXT_STEPS.md`,
`DEVELOPMENT.md`, les docstrings de `MCP_Server/server.py` et `FEATURES.md`.
Un `grep -rn` sur la formule périmée avant de clore, ça évite d'en oublier.

## `play_arrangement` / `set_back_to_arranger` wrote `back_to_arranger = True` — that is the wrong way round

`Song.back_to_arranger` reads **True while the arrangement is overridden** (a session
clip was launched, or `stop_all_clips` stopped the tracks). Writing **False** is the
"Back to Arrangement" button. The script wrote `True` in four places, right after
`stop_all_clips()`: every track was left stopped, so `play_arrangement` played silence
and every meter read 0 (night of 2026-10-02, time_do_not_travel). Fixed in the code
(all four now write `False`); needs a Live restart to load. Until then the only way back
is the button in Live's transport bar.

Related transport facts, same session:
- `start_playback` (`Song.start_playing`) starts from the **arrangement start marker**,
  not from `current_song_time`. `set_song_time(x)` then `start_playback` plays from the
  top. There is no `continue_playing` command yet.
- Parameter readback does **not** show arrangement automation: a parameter with a known
  lane (EQ gain −10 dB over bars 77–85) read its manual value both stopped and playing.
  So arrangement automation cannot be verified over the API — only by ear or in the `.als`.

## Meter deflection → dBFS: `dBFS = 76 × deflection − 70`

Calibrated by stepping a group fader in known dB steps (0 to −48 dB) and reading
`get_track_output_meter`: the deflection is linear in dB over the whole range at
76 dB per unit, and 1.0 is the +6 dB top of Live's meter (so 0 dBFS ≈ 0.921). This
replaces the narrower `70.75 × d − 66.44` fit. Readings on looping material still move
±1.5 dB between runs with a 2 s window — compare tracks, don't chase tenths.

Meters only work on what is actually playing: with the arrangement overridden, fire a
session scene (`fire_scene`) and read the meters against that.

## `duplicate_clip_to_arrangement`: the clean way to write the arrangement

Copies a session clip with everything it carries. Three things to know:
- **Audio clips** land with their full arrangement length (32 beats for a 16-beat loop
  here), not their loop length, and a shortened loop is ignored. Back-to-back copies trim
  each other; trim the last one by dropping a copy at the wanted end and deleting it.
- An **empty MIDI clip** (`create_arrangement_midi_clip` with no notes) is a hole: it
  replaces what is under it and splits the neighbours cleanly. That is how to cut a bar.
- `delete_arrangement_clip` was safe throughout (clip counts on every other track checked
  after each batch). The July truncation came from arrangement **recording**, not from it.

## `create_arrangement_audio_clip` auto-warps one-shots

Core Library FX samples came in warped and rounded to 4/8/16/32 beats, whatever their
real duration. To make a riser end on a downbeat, place it, read the clip's `length`
back, and re-place it at `target − length`.

## `add_locator` is an MCP-server tool, not a Remote Script command

Over raw TCP it is `set_song_time` → check with `get_arrangement_info` →
`ensure_cue_at_current_time`. Names still cannot be set (see CuePoint above).

## `fire_clip` refused empty slots, so session recording was unreachable

Firing an empty slot on an armed track is how a session recording starts — and a session
recording of a Resampling track is the safe way to capture the master (it never touches
the arrangement). The guard now lets that through; needs a Live restart.
"Start Recording on Scene Launch" is off by default, so `fire_scene` alone does not record.

## Measuring the master without arrangement recording (works, 2026-10-02)

Audio track `MIX_TEST`, input **Resampling** (`set_track_input_routing`), arm it,
`play_arrangement(start)`, then `fire_clip` on one of its **empty** slots: Live records a
session clip of the master. `stop_playback`, `delete_clip`, `set_back_to_arranger`. The
file lands in `<project>/Samples/Recorded/`. Solo a group first to capture a stem.
Forty captures in a row, arrangement clip counts unchanged on every track.

- Give it one bar of pre-roll: the slot starts recording on the next bar line.
- A transport that was stopped twice restarts from its start marker whatever
  `current_song_time` says. Start playback, **then** `set_song_time` while it plays, and
  check the position before trusting the capture.
- If a capture aborts, the slot keeps its clip and the next `fire_clip` plays it back
  instead of recording. Delete the clip first.
- `mix_tests.py` prints text before its JSON: parse from the first line starting with `{`.

Lesson from the mix itself: the meters said "basses a bit low"; the capture said "the kick
alone is as loud as the whole mix". Solo captures per group (LUFS + octave bands) find the
real imbalance in two minutes. Do that before touching a fader.

## Clip-envelope automation in the arrangement: what was learned placing a dozen of them

- A session clip's envelope **does** become arrangement automation through
  `duplicate_clip_to_arrangement` (checked by solo capture: filtered inside the region,
  open right after; pitch rising only where the clip sits).
- The region before the clip keeps the parameter's static value even when the envelope
  starts away from neutral. End the envelope on the neutral value anyway.
- `get_device_parameters` and `get_track_info` return the **automated value at the
  playhead**, not the static one. A send that "reverted" to −12 dB was an automation lane
  already in the set: move the playhead and read again before concluding anything.
  Static writes to an automated parameter do not hold — act elsewhere (the return level).
- `Utility` → `Gain` is not a linear dB parameter (range −1..1). `(target−min)/(max−min)`
  gave +35 dB. Bisect on the displayed value for anything that is not plainly linear.
- A Configure'd VST parameter is automatable, but measure what it does before using it:
  MiniFreak "Cutoff" on this patch thinned the lows instead of opening the top.

## Offline rendering from master captures

Captures start on a bar line at 48 kHz, so they can be cut on the beat grid with numpy and
written back as new audio (the radio-scan intro: band-passed, overdriven, varispeed
snippets of four sections between bursts of static). Name the file with its tempo and make
it an exact number of bars so Live's auto-warp lands on the right length.

## Before blaming one track for the master's peaks, mute it and re-capture

Claimed "the kick peaks need clipping" from the full-mix PLR alone. Solo captures said
otherwise: kick crest 7.4 dB, drum group 21 dB, stab synth 19.8 dB — and clipping those two
by 5 dB each left the full-mix PLR unchanged (13.8 → 13.8). Leave-one-out mutes found it:
the peaks are the stab landing on top of kick + bass, a sum, not any single track. That is
bus limiting, i.e. the mastering limiter's job. Do the leave-one-out first; it is one
10-second capture per group.

A long capture loop hung for 30 minutes once (Live busy exporting): keep each Bash call to a
few captures, and after any aborted run clear solo / arm and delete the leftover clip in
the MIX_TEST slot before the next one.

## Third-party plug-ins (VST3/AU) load by URI since 2026-12-05

`_find_browser_item_by_uri` never searched `browser.plugins`, so
`load_instrument_or_effect` with `query:Plugins#VST3:Valhalla%20DSP:ValhallaRoom` failed
with "Browser item ... not found" even though `get_browser_items_at_path('plugins/VST3/Valhalla DSP')`
listed it as loadable. `plugins` is now in the searched categories, and a `query:Plugins…`
URI searches it first (the sample/pack trees are huge). Depth is Plugins > VST3 > vendor >
plugin = 4, well under `max_depth=10`. Browse with `plugins/VST3/<Vendor>` or
`plugins/AUv2/<Vendor>` and pass the item's `uri` exactly as returned.

Verified in Live 12.0.15 on 2026-12-05: ValhallaRoom loads and exposes 22 parameters with
readable display values (mix, predelay, decay, HiCut, type = "Large Room", LoCut...).
The load call returns before the device exists (its device list is empty): re-read
`get_track_info`. Scaling is not linear (decay 0.019 = 2.00 s, HiCut 0.53 = 8000 Hz):
bisect on the display value and read it back. If a plug-in exposes too few parameters,
it needs **Configure** in Live's device header (see the Configure'd VST note above).

## Big plug-ins: install a default configuration instead of clicking Configure (2026-12-06)

MiniFreak V, Pro-Q 4, Saturn 2 and Addictive Drums 2 expose only `Device On` when freshly
loaded: hundreds of parameters, so Live waits for Configure. A Configure'd list is lost on
reopen unless the *set* is saved; an Arturia preset keeps the sound but not the list.
Live's "Save as Default Configuration" writes `User Library/Defaults/Plug-In
Configurations/VST3s/<Vendor>/<Plugin>/Default.appc`: JSON `{device-id, groups[0].parameters:
[{name, id, x-slot, y-slot}]}`, read at every load. We write that file ourselves
(`tools/plugin_config.py`, configs in `docs/plugins/configs/`). Traps found:
- Live ignores a plug-in folder it did not create: do the menu once by hand, then overwrite.
- VST3 `id` = the plug-in's ParamID (`tools/vst3_params.py` reads it through the factory;
  Addictive Drums 2 uses hashes and reports none, so take its ids from a Live-written file).
  device-id = `device:vst3:<instr|audiofx>:<Audio Module Class UID>?n=<name>`.
- Ids the plug-in does not flag automatable are dropped silently (Pro-Q/Saturn Processing
  Mode, MiniFreak voice Hold). Max 128.
- Prefer VST3: the VST2 MiniFreak displays raw numbers (`0.69`), VST3 shows `Destroy`, `1/4d`.
- Loading a plug-in in a Python process (pedalboard, ctypes) works for listing, but tearing
  it down crashes Python with a macOS dialog: exit with `os._exit`. MiniFreak renders
  silence offline, so it cannot be calibrated outside Live.
Sheets with mappings per plug-in: `docs/plugins/`.

## Addictive Drums 2: keymap and pattern rules (2026-12-06)

Full keymap and rules: `docs/plugins/addictive-drums-2.md` (from XLN's official keymap). The ones
that cost us before:

- Live names 60 C3, so the **AD2 kick is 36 = C1**. **60 (C3) is the Ride 1 tip**: a kick
  file at C3 plays the ride.
- **49 is a closed hi-hat**. The crashes are 77 and 79. DEVELOPMENT.md used to call 60 "C4,
  kick trigger": fixed.
- Check which project and track the notes go to before applying a convention. Only
  time_do_not_travel puts the kick at C3, on separate KICK tracks that are not AD2. On
  2026-11-04 a "hypnolove" AD2-only track got NOKICK files and lost its kick.
- Sketches go in one clip, kick included. For the mix, split into NOKICK plus a kick-only clip
  at 36.
- Kits leave slots empty (Tape 808 Dry: Ride 2, Cym 4-6, Flexi 2-3). Play a keymap test
  before judging a pattern.

## Sound design over MCP: what the Rhodes / AD2 / 808 session taught (2026-12-06)

Recipes and mappings are in `docs/plugins/`. Traps that cost time:

- **Capture sync.** Fire the empty record slot *first*. Wait one bar (about 2.3 s at 120 BPM),
  then fire the source clip.
  - Firing both in one go started the recording a bar late. A one-note-per-piece keymap test then
    looked like an octave-shifted kit.
  - Stop every clip on the source track first: a held or looping note leaks into the start.
  - Put the loudest note first, so the analysis can align on the first onset.
- **Capture input.** Use the source track with channel `Post FX`. Use `Post Mixer` to include the
  fader, or `Resampling` for the master. All three are set with `set_track_input_routing`.
  Unsaved-set takes land in `~/Music/Ableton/Live Recordings/<date> Temp Project/Samples/Recorded/`.
- **Bipolar MiniFreak values.** `Osc Coarse` and every `Mod r:c` amount have their zero at **0.5**.
  - Writing 0 means "minimum": for Coarse that is −4 octaves, for a mod amount −100 %.
  - Coarse: v = 0.5 + semitones / 96, so 0.625 = +12 st, measured.
- **MiniFreak Two Op. FM ratio** is continuous: 0.24 = 1:1, 0.5 = 2:1, 0.2 = 0.9 (inharmonic).
  Measure it by capture: the display only shows 0–1.
- **808 pitch punch** = CycEnv → Pitch (`Mod 1:1`), Rise 0, Hold 0. `Fall` is very sensitive:
  - 0.15 does nothing audible;
  - 0.18–0.2 gives a short, round drop;
  - more than that leaves the note sharp for 200 ms.
- **Saturn bands cannot be created over MCP.** Once the user adds them in the window, they are all
  drivable. Count them by the crossovers: the real ones hold values, the rest read 40 Hz.
- **Racks.** After the user groups a chain (Cmd+G) and saves it, the track holds one rack device.
  `get_device_parameters` on it returns the rack, not the plug-ins inside. Add mix EQs after the
  rack.
- **"The bass doesn't take its place"** was mostly level plus masking:
  - the bass was as loud as the drums;
  - the mix had 6 dB too much at 125–250 Hz compared with the reference.
  - Fix: bass fader +2 dB, longer notes, +3 dB at 700 Hz on the bass, −3 dB at 150 Hz on the bass,
    and EQs on the Rhodes (HPF 150 Hz, −3 dB at 250 Hz) and the drums (−2.5 dB at 150 Hz).
- **Measure against the user's own reference before tuning by guesswork.** Measure note range,
  harmonics per note, note length and the mix's octave balance. Comparing harmonics note by
  note told us more than a single spectrum did.
