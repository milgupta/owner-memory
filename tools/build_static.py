"""Build the hosted demo in docs/, for GitHub Pages.

The hosted copy needs no server: every answer the app would give is saved as JSON. Claude is not
called; the saved readings in ai_cache/ are replayed. The "tell Claude something new" box is
disabled there, since it needs a live call.

    python tools/build_static.py
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ownermemory import pipeline  # noqa: E402

OUT = ROOT / "docs"


def main() -> int:
    firm = pipeline.firm_summary(offline=True)
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "data" / "clients").mkdir(parents=True)
    dump = lambda name, obj: (OUT / "data" / name).write_text(json.dumps(obj, separators=(",", ":")))
    dump("firm.json", firm)
    for c in firm["clients"]:
        dump(f"clients/{c['id']}.json", pipeline.client_view(c["id"], offline=True))
    page = (ROOT / "ownermemory" / "web" / "index.html").read_text(encoding="utf-8")
    page = page.replace("<style>", "<script>window.OM_STATIC = true; "
                        "document.documentElement.classList.add('light');</script>\n<style>", 1)
    (OUT / "index.html").write_text(page, encoding="utf-8")
    (OUT / ".nojekyll").write_text("")
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()) / 1e6
    print(f"built docs/ ({size:.1f} MB, {len(firm['clients'])} clients)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
