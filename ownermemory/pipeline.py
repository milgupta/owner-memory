"""Put one client together: the owner's files, Claude's memory, and this month's flags."""

from __future__ import annotations

from pathlib import Path

from . import checker, reader


def client_view(cid: str, offline: bool = True, note: str = "", firm_dir: Path = reader.FIRM_DIR) -> dict:
    firm_info = reader.firm(firm_dir)
    client = reader.load_client(cid, firm_dir, note)
    try:
        reading = reader.read_client(cid, offline=offline, firm_dir=firm_dir, note=note)
        error = None
    except reader.AIUnavailable as exc:
        reading, error = {"facts": []}, str(exc)
    facts = reader.memory_for(cid, reading, client)
    # Flags are computed for every fact. Each names its fact, so the page can drop the flags of a
    # fact the accountant rejects, or of one whose evidence was not found, without asking again.
    flags = checker.check_month(facts, client["month"], client["history"], firm_info["month"])
    return {
        "info": client["info"],
        "firm": {k: firm_info[k] for k in ("name", "seller", "close_date", "month", "history")},
        "files": client["files"],
        "month": client["month"],
        "facts": facts,
        "flags": flags,
        "call": reading.get("call"),
        "error": error,
        "note": note,
    }


def firm_summary(offline: bool = True, firm_dir: Path = reader.FIRM_DIR) -> dict:
    firm_info = reader.firm(firm_dir)
    rows = []
    for c in firm_info["clients"]:
        view = client_view(c["id"], offline=offline, firm_dir=firm_dir)
        used = {f["id"] for f in view["facts"] if f["verified"]}
        flagged = {fl["line"] or ("missing", fl["fact"]) for fl in view["flags"] if fl["fact"] in used}
        rows.append({**c, "facts": len(view["facts"]), "verified": len(used), "flags": len(flagged),
                     "error": view["error"]})
    out = {**{k: firm_info[k] for k in ("name", "seller", "close_date", "month", "history")}, "clients": rows}
    if (firm_dir / "truth.json").exists():  # the invented firm's answer key, shown as a scorecard
        from . import evaluate
        out["scorecard"] = evaluate.score(reader.read_all(offline=True, firm_dir=firm_dir), firm_dir)["totals"]
    return out
