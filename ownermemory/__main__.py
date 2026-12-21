"""Command line.

    python -m ownermemory build-firm          write the invented practice to firm/
    python -m ownermemory read [--client ID]  Claude reads each client's files (cached in ai_cache/)
    python -m ownermemory evaluate [--live]   score the saved readings against what was planted
    python -m ownermemory serve [--port N]    the review app at http://127.0.0.1:N
    python -m ownermemory packets             write each client's handover PDF to packets/
    python -m ownermemory agent --client ID   run the handover agent on that client's PDF (saved in agent_runs/)
"""

from __future__ import annotations

import argparse
import json
import sys

from . import evaluate, reader, synth


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ownermemory")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build-firm")
    r = sub.add_parser("read")
    r.add_argument("--client")
    r.add_argument("--offline", action="store_true", help="use saved readings only; never call the API")
    e = sub.add_parser("evaluate")
    e.add_argument("--live", action="store_true", help="call the API for readings that are not saved")
    e.add_argument("--json", action="store_true")
    e.add_argument("--oracle", action="store_true", help="score the planted facts themselves (checks the checker)")
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8767)
    s.add_argument("--offline", action="store_true")
    sub.add_parser("packets")
    g = sub.add_parser("agent")
    g.add_argument("--client", action="append", help="client id; repeat for several, or omit for all")
    g.add_argument("--pdf", help="any PDF instead of a client's packet (not saved)")
    g.add_argument("--out", help="folder for the saved runs (default agent_runs/)")
    a = p.parse_args(argv)

    if a.cmd == "build-firm":
        print(synth.build())
    elif a.cmd == "read":
        ids = [a.client] if a.client else [c["id"] for c in reader.firm()["clients"]]
        results = reader.read_all(offline=a.offline) if not a.client else {a.client: reader._safe_read(a.client, a.offline, reader.FIRM_DIR)}
        for cid in ids:
            res = results[cid]
            if res.get("error"):
                print(f"{cid}: {res['error']}")
            else:
                call = res.get("call") or {}
                print(f"{cid}: {len(res['facts'])} facts ({'saved' if res.get('cached') else 'new'}; "
                      f"{call.get('seconds')}s, {call.get('input_tokens')} in / {call.get('output_tokens')} out)")
    elif a.cmd == "evaluate":
        readings = evaluate.oracle_readings() if a.oracle else reader.read_all(offline=not a.live)
        result = evaluate.score(readings)
        print(json.dumps(result, indent=2) if a.json else evaluate.report(result))
    elif a.cmd == "packets":
        from . import packet
        for c in reader.firm()["clients"]:
            print(packet.make_packet(c["id"]))
    elif a.cmd == "agent":
        from concurrent.futures import ThreadPoolExecutor
        from pathlib import Path
        from . import agent, packet

        def show(cid):
            return lambda e: print(f"[{cid} {e['t']:>6}s] {e['type']}: "
                                   f"{(e.get('text') or e.get('error') or e.get('action') or '')[:150]}", flush=True)

        if a.pdf:
            res = agent.run(Path(a.pdf).read_bytes(), show("pdf"))
            print(json.dumps({k: res[k] for k in ("finished", "seconds", "usage", "cost_usd")}))
            return 0
        ids = a.client or [c["id"] for c in reader.firm()["clients"]]

        def one(cid):
            res = agent.run(packet.make_packet(cid).read_bytes(), show(cid))
            agent.save_run(res, cid, Path(a.out) if a.out else agent.RUNS_DIR)
            return cid, res
        with ThreadPoolExecutor(max_workers=8) as pool:
            for cid, res in pool.map(one, ids):
                print(f"{cid}: finished={res['finished']} {res['seconds']}s ${res['cost_usd']} "
                      f"facts={len(res['state']['facts'])} problems={len(res['state']['problems'])}")
    elif a.cmd == "serve":
        from . import server
        server.serve(a.port, offline=a.offline)
    return 0


if __name__ == "__main__":
    sys.exit(main())
