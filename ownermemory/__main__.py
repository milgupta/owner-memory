"""Command line.

    python -m ownermemory build-firm          write the invented practice to firm/
    python -m ownermemory read [--client ID]  Claude reads each client's files (cached in ai_cache/)
    python -m ownermemory evaluate [--live]   score the saved readings against what was planted
    python -m ownermemory serve [--port N]    the review app at http://127.0.0.1:N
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
    elif a.cmd == "serve":
        from . import server
        server.serve(a.port, offline=a.offline)
    return 0


if __name__ == "__main__":
    sys.exit(main())
