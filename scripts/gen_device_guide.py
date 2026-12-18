#!/usr/bin/env python3
"""Write docs/DEVICE_SETUP_GUIDE.md from the in-app guides (frontend/src/content/deviceGuides.json).

Run after editing the guides:  python scripts/gen_device_guide.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
data = json.loads((ROOT / "frontend/src/content/deviceGuides.json").read_text())
out = ["# NetPilot — device install & setup guide", "",
       "_Generated from the in-app guides (Devices → Install & setup guides). Edit `frontend/src/content/deviceGuides.json`, "
       "then run `python scripts/gen_device_guide.py`._", "", data["intro"], "", "## Order for a new site", ""]
out += [f"{i}. [{g['title']}](#{g['id']})" for i, g in enumerate(data["guides"], 1)]
for i, g in enumerate(data["guides"], 1):
    out += ["", f'<a id="{g["id"]}"></a>', f"## {i}. {g['title']}", "", g["what"], ""]
    if g["need"]:
        out += ["**You need**", ""] + [f"- {n}" for n in g["need"]] + [""]
    for n, s in enumerate(g["steps"], 1):
        out.append(f"{n}. **{s['t']}** — {s['d']}")
        if s.get("code"):
            out += ["", "   ```", *["   " + line for line in s["code"].splitlines()], "   ```"]
    if g["check"]:
        out += ["", f"**Check it worked:** {g['check']}"]
    if g["tips"]:
        out += ["", "**Tips**", ""] + [f"- {t}" for t in g["tips"]]
(ROOT / "docs/DEVICE_SETUP_GUIDE.md").write_text("\n".join(out) + "\n")
print("wrote docs/DEVICE_SETUP_GUIDE.md")
