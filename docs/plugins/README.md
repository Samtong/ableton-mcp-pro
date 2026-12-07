# Third-party plug-ins over MCP

Sheets for the plug-ins we drive from Claude:

| Plug-in | Sheet | Exposed | Plug-in total |
|---|---|---|---|
| Arturia MiniFreak V | [minifreak-v.md](minifreak-v.md) | 89 (VST3), 90 (VST2) | 251 |
| FabFilter Pro-Q 4 | [pro-q-4.md](pro-q-4.md) | 110 | 581 |
| FabFilter Saturn 2 | [saturn-2.md](saturn-2.md) | 96 | 956 |
| XLN Addictive Drums 2 | [addictive-drums-2.md](addictive-drums-2.md) | 128 | 308 |

ValhallaRoom needs none of this: it has 22 parameters, and Live lists them by itself.

## Why

Live lists a plug-in's parameters automatically only when there are few of them. Above that, a fresh
instance exposes nothing but `Device On` until it is **Configure'd**. Configure is a manual click in
Live, and the list it builds is lost unless the set is saved.

**Default configurations** fix this:

- Live keeps one file per plug-in:
  `~/Music/Ableton/User Library/Defaults/Plug-In Configurations/VST3s/<Vendor>/<Plugin>/Default.appc`
  (VST2: `VSTs/<Plugin>/`).
- The file is JSON: a `device-id` plus a list of `{name, id, x-slot, y-slot}`.
- Every new instance of the plug-in opens with those parameters exposed, so the Remote Script reads
  and writes them by name.

## Prefer VST3

VST3 plug-ins give readable displays (`Destroy`, `547.72 Hz`, `Bell`, `-3.50 dB`). The VST2
MiniFreak gives raw numbers (`0.69`). Load by `query:Plugins#VST3:<Vendor>:<Plugin>`.

## Adding a plug-in

1. **Inventory.** Run `tools/plugin_params.py` (needs `pip install pedalboard`). It lists every
   parameter, which ones are selectors, and their exact choices.
   - Choice i of N sits at normalized i / (N − 1).
2. **IDs and UID.** Run `tools/vst3_params.py`. It reads the VST3 class UID and every ParamID, with
   flags; only `flags & 1` (automatable) parameters appear in Live.
   - The device-id is `device:vst3:<instr|audiofx>:<UID>?n=<url-quoted name>`.
   - IDs are often the index, but not always (Addictive Drums 2 uses hashes).
3. **Create the folder once, by hand.** In Live, Configure one parameter, then right-click the
   device title → **Save as Default Configuration**.
   - Live ignores a folder it did not create itself, even when the file inside is correct.
4. **Write and install.** Write the full list (≤ 128) to `configs/VST3s/<Vendor>/<Plugin>/Default.appc`,
   then run `python tools/plugin_config.py install <file>`.
   - The tool backs up the current file next to it.
5. **Verify.** Load a fresh instance on a scratch track, compare the names with the list, write a
   few values and read the displays back.
   - Live silently drops ids that do not exist or cannot be automated.
6. **Write the sheet.** Sample 0 / 0.25 / 0.5 / 0.75 / 1 on the main continuous parameters to give
   the scale, and list what is not a parameter at all (it must be clicked in the plug-in window).

To restore every configuration on a new machine:

```
python tools/plugin_config.py install-all docs/plugins/configs
```

This works after step 3 has been done once per plug-in on that machine.

## Manuals

Vendor PDFs go in `docs/manuals/`. They are ignored by git: the repository is public and the
manuals are copyrighted.
