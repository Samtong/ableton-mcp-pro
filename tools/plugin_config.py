"""
Install a plug-in's default parameter configuration for Live (what Configure +
"Save as Default Configuration" does by hand).

Every new instance of the plug-in then opens with these parameters exposed, so the
Remote Script can read and write them by name. Live keeps one file per plug-in:

  ~/Music/Ableton/User Library/Defaults/Plug-In Configurations/
      VST3s/<Vendor>/<Plugin>/Default.appc      (VST3)
      VSTs/<Plugin>/Default.appc                (VST2)

Live only picks up a plug-in folder it created itself. Do "Save as Default
Configuration" once by hand (one parameter is enough), then overwrite the file with
this tool. Changes apply to instances loaded afterwards. Live shows 4 rows per column
and at most 128 parameters.

The stored configurations live in docs/plugins/configs/ (same layout).

Usage:
  python tools/plugin_config.py install docs/plugins/configs/VST3s/FabFilter/Pro-Q\\ 4/Default.appc
  python tools/plugin_config.py install-all docs/plugins/configs
"""

import argparse
import json
import os
import shutil
import sys
import time

USER_DEFAULTS = os.path.expanduser(
    "~/Music/Ableton/User Library/Defaults/Plug-In Configurations")


def build(device_id, params):
    """params: [(id, name), ...] in display order."""
    if len(params) > 128:
        raise ValueError(f"{len(params)} parameters: Live shows at most 128")
    return {
        "id": "application/vnd.ableton.plugin-configuration",
        "version": "1.0",
        "device-id": device_id,
        "mpe-enabled": False,
        "mpe-settings": {"zone-type": 0, "first-note-channel": 1, "last-note-channel": 15},
        "groups": [{"name": "Default", "parameters": [
            {"name": n, "id": i, "x-slot": k // 4, "y-slot": k % 4}
            for k, (i, n) in enumerate(params)]}],
    }


def install(src, root):
    rel = os.path.relpath(src, root)
    dst = os.path.join(USER_DEFAULTS, rel)
    if not os.path.isdir(os.path.dirname(dst)):
        sys.exit(f"{os.path.dirname(dst)} does not exist: do 'Save as Default "
                 "Configuration' on this plug-in in Live once, then rerun.")
    if os.path.exists(dst):
        shutil.copy2(dst, dst + time.strftime(".%Y%m%d-%H%M%S.bak"))
    data = json.load(open(src))
    n = len(data["groups"][0]["parameters"])
    shutil.copy2(src, dst)
    print(f"installed {rel} ({n} parameters)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("install")
    a.add_argument("file")
    a.add_argument("--root", default="docs/plugins/configs")
    b = sub.add_parser("install-all")
    b.add_argument("root")
    args = ap.parse_args()
    if args.cmd == "install":
        install(args.file, args.root)
    else:
        for d, _, files in os.walk(args.root):
            for f in files:
                if f == "Default.appc":
                    install(os.path.join(d, f), args.root)


if __name__ == "__main__":
    main()
