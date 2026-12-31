#!/usr/bin/env python3
"""Local queue for Deal Sourcing Log rows Notion refused to create (block limit).

Sole writer of <dir>/deal-sourcing-local-queue.csv. Commands (all print one JSON object):
  absorb                    fold deal-sourcing-pending-notion-rows_<date>[_vNN].csv files into the
                            queue (highest version per date), then move them to <dir>/archive
  list [--all]              PENDING rows (or every row)
  upsert --rows FILE.json   JSON list of {Deal Sourcing Log property: value}; adds or updates
  mark-loaded --key KEY --page-id ID   the row now exists in Notion
Exit: 0 ok | 2 bad input or unreadable queue (nothing written) | 3 another writer holds the lock.
"""
import argparse, csv, json, os, re, sys, time
from datetime import date
from pathlib import Path

DEFAULT_DIR = r"C:\Users\Owner\OneDrive - Oxford Capital Partners\Claude_Workspace\_state"
QUEUE = "deal-sourcing-local-queue.csv"
ADDR, METRO, SF, ASK = "Deal Name / Address", "Metro", "Total SF", "Asking Price"
QCOLS = ["Queue Key", "Queue State", "Notion Page ID", "Last Seen"]
COLS = [ADDR, METRO, "Metro / Submarket", "Source", "Listing URL", "Status", ASK,
        "Ask at First Sighting", "Ask History", "First Sighted", "Date Seen", SF, "Price / SF",
        "Year Built", "Buy Box Score (100)", "Score at First Sighting", "Verdict",
        "Verdict at First Sighting", "Floor Result", "Asset Type", "Construction Type",
        "Conflict Flags", "Broker / Contact", "Notes / Flags", "Next Action"]
WRITE_ONCE = {"First Sighted", "Ask at First Sighting", "Score at First Sighting",
              "Verdict at First Sighting"}
ABBR = {"south": "s", "north": "n", "east": "e", "west": "w", "southeast": "se",
        "southwest": "sw", "northeast": "ne", "northwest": "nw", "street": "st", "road": "rd",
        "drive": "dr", "avenue": "ave", "av": "ave", "boulevard": "blvd", "lane": "ln",
        "circle": "cir", "court": "ct", "parkway": "pkwy", "place": "pl", "highway": "hwy",
        "trafficway": "tfwy", "trfwy": "tfwy", "terrace": "ter"}


class Bad(Exception):
    pass


def norm(addr):
    s = re.split(r"\s+[\u2014\u2013-]\s+|,", str(addr).strip())[0].lower()
    return " ".join(ABBR.get(w, w) for w in re.sub(r"[^\w\s-]", " ", s).split())


def num(v):
    if v in (None, ""):
        return None
    try:
        return float(re.sub(r"[$,\s]", "", str(v)))
    except ValueError:
        raise Bad(f"not a number: {v!r}")


def text(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return ", ".join(map(str, v)) if isinstance(v, list) else str(v)


def same(row, addr, metro, sf):
    if norm(row[ADDR]) != norm(addr) or row[METRO].strip().lower() != metro.strip().lower():
        return False
    a, b = num(row[SF]), num(sf)
    return a is None or b is None or abs(a - b) <= 0.02 * max(a, b)


def load(d):
    p = d / QUEUE
    if not p.exists():
        return []
    try:
        with open(p, encoding="utf-8-sig", newline="") as f:
            rd = csv.DictReader(f)
            rows = list(rd)
            missing = [c for c in QCOLS + COLS if c not in (rd.fieldnames or [])]
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise Bad(f"queue unreadable: {e}")
    if missing or any(None in r or None in r.values() for r in rows):
        raise Bad(f"queue damaged (missing columns {missing} or ragged rows)")
    return rows


def save(d, rows):
    p, tmp = d / QUEUE, d / (QUEUE + ".tmp")
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, QCOLS + COLS)
        w.writeheader()
        w.writerows(rows)
        f.flush()
        os.fsync(f.fileno())
    if p.exists():
        (d / (QUEUE + ".bak")).write_bytes(p.read_bytes())
    for i in range(5):  # OneDrive or Excel can hold the file briefly
        try:
            os.replace(tmp, p)
            break
        except PermissionError:
            if i == 4:
                raise Bad("queue file is open in another program")
            time.sleep(1)
    if load(d) != rows:
        raise Bad("queue re-read does not match what was written; see the .bak file")


def upsert(rows, incoming, today):
    out = []
    for new in incoming:
        if not isinstance(new, dict):
            raise Bad("each row must be an object")
        unknown = set(new) - set(COLS)
        if unknown:
            raise Bad(f"unknown properties: {sorted(unknown)}")
        addr, metro = text(new.get(ADDR)).strip(), text(new.get(METRO)).strip()
        if not norm(addr) or not metro:
            raise Bad(f"address and Metro are required: {new}")
        for c in (SF, ASK, "Ask at First Sighting"):
            num(new.get(c))
        hit = next((r for r in rows if same(r, addr, metro, new.get(SF))), None)
        seen = text(new.get("Date Seen")) or today
        if hit is None:
            r = {c: text(new.get(c)) for c in COLS}
            r["First Sighted"] = r["First Sighted"] or seen
            r["Date Seen"] = seen
            for once, cur in (("Score at First Sighting", "Buy Box Score (100)"),
                              ("Verdict at First Sighting", "Verdict")):
                r[once] = r[once] or r[cur]
            if num(r[ASK]) is not None:
                r["Ask History"] = r["Ask History"] or f"{seen} ${num(r[ASK]):,.0f}"
                if "PROVISIONAL-UNRESOLVED" not in r["Notes / Flags"]:
                    r["Ask at First Sighting"] = r["Ask at First Sighting"] or r[ASK]
            key = base = f"{norm(addr)}|{metro.lower()}"
            n = 2
            while any(x["Queue Key"] == key for x in rows):
                key, n = f"{base}|{n}", n + 1
            r.update({"Queue Key": key, "Queue State": "PENDING", "Notion Page ID": "", "Last Seen": seen})
            rows.append(r)
            out.append({"key": key, "result": "NEW"})
            continue
        res = {"key": hit["Queue Key"], "result": "UPDATED", "state": hit["Queue State"]}
        if hit["Queue State"] == "LOADED":
            res["result"], res["page_id"] = "LOADED-UPDATE-NOTION", hit["Notion Page ID"]
            out.append(res)
            continue
        old_ask, new_ask = num(hit[ASK]), num(new.get(ASK))
        for c, v in new.items():
            v = text(v)
            if not v or c in (ADDR, METRO, "Ask History") or (c in WRITE_ONCE and hit[c]):
                continue
            if c == "Notes / Flags" and hit[c]:
                if v not in hit[c]:
                    hit[c] = v if hit[c] in v else hit[c] + "\n" + v
                continue
            hit[c] = v
        hit["Last Seen"] = max(seen, hit["Last Seen"])
        if new_ask is not None and new_ask != old_ask:
            hit["Ask History"] = (hit["Ask History"] + "\n" + f"{seen} ${new_ask:,.0f}").strip()
            if not hit["Ask at First Sighting"]:
                hit["Ask at First Sighting"] = text(new_ask)
            if old_ask is not None:
                res["result"] = "PRICE-CUT" if new_ask < old_ask else "PRICE-RAISED"
                res.update(old_ask=old_ask, new_ask=new_ask)
        out.append(res)
    return out


def absorb(d, rows, today):
    best = {}
    for p in d.glob("deal-sourcing-pending-notion-rows_*.csv"):
        m = re.fullmatch(r"deal-sourcing-pending-notion-rows_(\d{4}-\d\d-\d\d)(?:_v(\d+))?\.csv", p.name)
        if m:
            best.setdefault(m[1], []).append((int(m[2] or 1), p))
    done, moved = [], []
    for day in sorted(best):
        src = max(best[day])[1]
        with open(src, encoding="utf-8-sig", newline="") as f:
            old = list(csv.DictReader(f))
        rich = {}
        for p in sorted(d.glob(f"deal-sourcing-notion-import_{day}*.csv")):
            with open(p, encoding="utf-8-sig", newline="") as f:
                rich.update({(norm(r[ADDR]), r[METRO]): r for r in csv.DictReader(f)})
        inc = []
        for r in old:
            if ADDR in r:
                inc.append({k: v for k, v in r.items() if k in COLS})
                continue
            try:
                x = {ADDR: r["Address"], METRO: r["Market"], SF: r["Test SF"], ASK: r["Ask"],
                     "Price / SF": r["Price/SF"], "Year Built": r["Year Built"],
                     "Floor Result": r["Floor Result"], "Verdict": r["Verdict to write"],
                     "Broker / Contact": r["Broker / Contact"], "Listing URL": r["Listing URL"],
                     "Notes / Flags": r["Notes"], "Status": "New Lead"}
            except KeyError as e:
                raise Bad(f"{src.name}: missing column {e}")
            if num(r.get("Clears at ask")):
                x["Next Action"] = f"Basis clears at about ${num(r['Clears at ask']):,.0f}."
            for k, v in rich.get((norm(x[ADDR]), x[METRO]), {}).items():
                if v and k in COLS and k != SF:
                    x[k] = v
            inc.append(x)
        for x in inc:
            x["Date Seen"] = x.get("Date Seen") or day
        res = upsert(rows, inc, day)
        done.append({"file": src.name, "rows": len(inc), "new": sum(r["result"] == "NEW" for r in res)})
        moved += [p for _, p in best[day]]
    return done, moved


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=DEFAULT_DIR)
    ap.add_argument("--today", default=date.today().isoformat())
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("absorb")
    sub.add_parser("list").add_argument("--all", action="store_true")
    sub.add_parser("upsert").add_argument("--rows", required=True)
    ml = sub.add_parser("mark-loaded")
    ml.add_argument("--key", required=True)
    ml.add_argument("--page-id", required=True)
    a = ap.parse_args(argv)
    d, lock = Path(a.dir), None
    try:
        if not d.is_dir():
            raise Bad(f"state folder not found: {d}")
        if a.cmd != "list":
            lk = d / (QUEUE + ".lock")
            if lk.exists() and time.time() - lk.stat().st_mtime > 600:
                lk.unlink()
            try:
                os.close(os.open(lk, os.O_CREAT | os.O_EXCL))
            except FileExistsError:
                print(json.dumps({"ok": False, "error": "locked by another writer"}))
                return 3
            lock = lk
        exists = (d / QUEUE).exists()
        rows = load(d)
        out = {"ok": True, "queue_exists": exists}
        if a.cmd == "list":
            out["rows"] = [r for r in rows if a.all or r["Queue State"] == "PENDING"]
        elif a.cmd == "upsert":
            try:
                inc = json.loads(Path(a.rows).read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as e:
                raise Bad(f"rows file: {e}")
            if not isinstance(inc, list):
                raise Bad("rows file must hold a JSON list")
            out["results"] = upsert(rows, inc, a.today)
            save(d, rows)
        elif a.cmd == "absorb":
            out["absorbed"], moved = absorb(d, rows, a.today)
            if moved:
                save(d, rows)
                (d / "archive").mkdir(exist_ok=True)
                for p in moved:
                    t = d / "archive" / p.name
                    n = 2
                    while t.exists():
                        t, n = d / "archive" / f"{p.stem}_dup{n}{p.suffix}", n + 1
                    os.replace(p, t)
        else:
            hit = [r for r in rows if r["Queue Key"] == a.key]
            if not hit or not a.page_id.strip():
                raise Bad(f"no such key or empty page id: {a.key}")
            hit[0].update({"Queue State": "LOADED", "Notion Page ID": a.page_id.strip()})
            save(d, rows)
        out["pending"] = sum(r["Queue State"] == "PENDING" for r in rows)
        out["total"] = len(rows)
        print(json.dumps(out))
        return 0
    except (Bad, OSError) as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        return 2
    finally:
        if lock:
            lock.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
