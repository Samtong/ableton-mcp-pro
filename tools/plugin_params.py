"""
List every automatable parameter of a VST3/AU plug-in, outside Live.

Live shows nothing but "Device On" for plug-ins with many parameters until they are
Configure'd, and the Remote Script cannot list what a plug-in *could* expose. This loads
the plug-in with Spotify's `pedalboard`, so we know the full list, which parameters are
selectors (with their exact choices) and how Live maps them: a selector with N steps
sits at normalized value i / (N - 1).

Writes JSON: {key: {name, steps, choices}}; `steps` is null for continuous parameters.
Optionally marks the ones already exposed in Live (from a get_device_parameters dump).

Usage (in a venv with `pip install pedalboard`):
  python tools/plugin_params.py "/Library/Audio/Plug-Ins/VST3/MiniFreak V.vst3" -o out.json
  python tools/plugin_params.py PLUGIN.vst3 -o out.json --exposed live_params.json
"""

import argparse
import json
import sys

CONTINUOUS = 2147483647  # pedalboard's num_steps for a continuous parameter


def dump(path, plugin_name=None):
    import pedalboard

    plugin = pedalboard.load_plugin(path, plugin_name=plugin_name)
    out = {}
    for key, p in plugin.parameters.items():
        steps = getattr(p, "num_steps", CONTINUOUS)
        entry = {"name": p.name, "steps": None if steps == CONTINUOUS else steps}
        if entry["steps"] is not None and steps <= 256:
            try:
                entry["choices"] = [str(v) for v in p.valid_values]
            except Exception:
                pass
        out[key] = entry
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("plugin")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--name", help="sub-plug-in name when the bundle holds several")
    ap.add_argument("--exposed", help="get_device_parameters JSON from Live, to mark exposed parameters")
    a = ap.parse_args()

    params = dump(a.plugin, a.name)
    exposed = set()
    if a.exposed:
        live = json.load(open(a.exposed))
        live = live.get("result", live)
        exposed = {p["name"] for p in live["parameters"]}
        for e in params.values():
            e["exposed_in_live"] = e["name"] in exposed

    json.dump(params, open(a.out, "w"), indent=1, ensure_ascii=False)
    n_sel = sum(1 for e in params.values() if e["steps"])
    print(f"{len(params)} parameters ({n_sel} selectors)"
          + (f", {sum(e['name'] in exposed for e in params.values())} exposed in Live" if a.exposed else ""),
          file=sys.stderr)


if __name__ == "__main__":
    main()
