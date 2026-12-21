"""Build the hosted demo in docs/, for GitHub Pages.

The hosted copy needs no server: every answer the app would give is saved as JSON. Claude is not
called; the saved readings in ai_cache/ are replayed. The "tell Claude something new" box is
disabled there, since it needs a live call.

The handover agent page gets the sample PDFs (docs/packets/) and the recorded agent runs
(agent_runs/ -> docs/data/agent/), which it replays step by step. Uploading a PDF needs the local
version.

    python tools/build_static.py
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ownermemory import agent, packet, pipeline, server  # noqa: E402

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
    (OUT / "data" / "agent").mkdir()
    (OUT / "packets").mkdir()
    dump("agent/samples.json", server.samples())
    for c in firm["clients"]:
        shutil.copy(packet.make_packet(c["id"]), OUT / "packets")
        run = agent.RUNS_DIR / f"{c['id']}.json"
        if run.exists():
            dump(f"agent/{c['id']}.json", json.loads(run.read_text(encoding="utf-8")))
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
