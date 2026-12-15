"""Build the ORA Portfolio Desk dashboard datasets from the Command Center snapshot.

Read-only against oxford-command-center: fetches origin and reads
data/snapshots/portfolio.json from origin/main with `git show` (no checkout,
no working-tree writes). Writes five JSON datasets plus manifest.json to
--out, and compares their hashes with the last uploaded set in state.json.

Exit codes:
  0  datasets changed - manifest.json lists what to upload
  10 nothing changed since the last upload - do nothing
  1  failure (message on stderr)

`--record <uploads.json>` records a finished upload into state.json
(uploads.json = {"<dataset id>": "/_blob/<id>", ...}) and exits 0.
"""
import argparse, datetime, hashlib, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state.json")
REPO = r"C:\Users\Owner\oxford-command-center"


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"datasets": {}}


def build(out):
    subprocess.run(["git", "-C", REPO, "fetch", "--quiet", "origin"], check=True)
    raw = subprocess.run(["git", "-C", REPO, "show", "origin/main:data/snapshots/portfolio.json"],
                         check=True, capture_output=True).stdout
    d = json.loads(raw.decode("utf-8"))
    r = lambda x, n=2: round(x, n) if x is not None else None
    res = {p["id"] for p in d["properties"] if p["type"] == "Residence"}  # residence excluded everywhere (ruling 2026-10-30)
    pname = {p["id"]: p["name"] for p in d["properties"]}
    renew = d.get("renewalStages") or {}
    data = {
        "properties": [{
            "id": p["id"], "property": p["name"], "market": p["market"], "type": p["type"], "sf": p["sf"],
            "occupancy": p["occPct"], "tenants": p["tenantCount"], "noi": r(p["noi"]),
            "expensesBooked": (p["expenses"] or 0) > 0, "value100": r(p["estValue100"], 0),
            "oxfordShare": p["oxfordOwnPct"], "oxfordValue": r(p["oxfordValue"], 0),
            "loanBalance": r(p["loanBalance"]), "ltv": p["ltv"], "dscr": p["dscr"], "rentPerSf": r(p["rentPerSf"]),
        } for p in d["properties"] if p["id"] not in res],
        "leases": [{
            "id": l["id"], "property": pname.get(l["propertyId"], l["propertyKey"]), "propertyId": l["propertyId"],
            "unit": l["unit"], "tenant": l["company"] or l["propertyKey"], "sf": l["sf"],
            "annualRent": r(l["annualRent"]), "rentPerSf": r(l["rentPerSf"]), "leaseEnd": l["leaseEnd"],
            "monthsToExpiry": l["monthsToExpiry"], "status": l["status"],
            "renewalStage": renew.get(l["id"], "Not started"),
        } for l in d["leases"] if l["propertyId"] not in res],
        "ar-aging": [{
            "leaseId": a["leaseId"], "tenant": a["company"], "property": pname.get(a["propertyId"], a["propertyKey"]),
            "unit": a["unit"], "d30": a["d30"], "d60": a["d60"], "d90": a["d90"], "d90plus": a["d90plus"],
            "total": r(a["total"]), "asOf": a["asOfDate"][:10],
        } for a in d["arBalances"]],
        "loans": [{
            "id": l["id"], "loan": l["name"], "direction": l["direction"], "counterparty": l["counterparty"],
            "type": l["loanType"], "balance": r(l["absBalance"]), "rate": r(l["rate"], 4),
            "monthlyPayment": l["monthlyPmt"], "maturity": l["maturity"], "monthsToMaturity": l["monthsToMaturity"],
            "balloon": l["balloon"], "demand": l["isDemand"], "ltv": l["ltv"], "collateral": l.get("collateralProperty"),
        } for l in d["loans"] if (l["absBalance"] or 0) > 0],
        "cash": [{
            "entity": e["entity"], "balance": r(e["currentBalance"]), "prior": r(e["priorBalance"]),
            "change": r(e["deltaDollar"]), "share": e["pctOfPortfolio"], "asOf": d["cash"]["asOf"],
        } for e in d["cash"]["entities"]],
    }
    if not data["properties"] or not data["leases"]:
        raise SystemExit("refusing: snapshot parsed to zero properties or leases")

    meta = d["meta"]
    gen = meta["generatedAt"].replace(".000Z", "Z")
    wb_by = f"Master Workbook extract, Oxford Command Center (as of {meta['asOf']})"
    ar_asof = max((a["asOf"] for a in data["ar-aging"]), default=None)
    updated = {
        "properties": {"at": gen, "by": wb_by},
        "leases": {"at": gen, "by": wb_by},
        "loans": {"at": gen, "by": wb_by},
        "ar-aging": {"at": f"{ar_asof}T00:00:00Z" if ar_asof else gen,
                     "by": f"PM delinquency exports (latest {ar_asof})"},
        "cash": {"at": f"{d['cash']['asOf']}T00:00:00Z",
                 "by": f"Master Workbook cash tab (as of {d['cash']['asOf']})"},
    }
    os.makedirs(out, exist_ok=True)
    state = load_state()
    manifest = {"snapshot": {"asOf": meta["asOf"], "generatedAt": gen}, "changed": [], "datasets": {}}
    for ds, rows in data.items():
        body = json.dumps(rows, separators=(",", ":"))
        sha = hashlib.sha256(body.encode()).hexdigest()
        path = os.path.join(out, f"{ds}.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write(body)
        manifest["datasets"][ds] = {"file": path, "name": f"{ds}.json", "sha256": sha,
                                    "rows": len(rows), "updated": updated[ds]}
        if state["datasets"].get(ds, {}).get("sha256") != sha:
            manifest["changed"].append(ds)
    with open(os.path.join(out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    print(json.dumps({"snapshot": manifest["snapshot"], "changed": manifest["changed"],
                      "rows": {k: v["rows"] for k, v in manifest["datasets"].items()}}, indent=2))
    return 0 if manifest["changed"] else 10


def record(out, uploads_path):
    with open(os.path.join(out, "manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)
    with open(uploads_path, encoding="utf-8") as f:
        uploads = json.load(f)
    state = load_state()
    for ds, url in uploads.items():
        state["datasets"][ds] = {"sha256": manifest["datasets"][ds]["sha256"], "url": url,
                                 "recordedAt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    print("recorded", sorted(uploads))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--record")
    a = ap.parse_args()
    try:
        sys.exit(record(a.out, a.record) if a.record else build(a.out))
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        print(f"FAILED: {e!r}", file=sys.stderr)
        sys.exit(1)
