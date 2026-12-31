#!/usr/bin/env python3
"""Local queue for Deal Sourcing Log rows Notion refused to create (block limit).

Sole writer of <dir>/deal-sourcing-local-queue.csv. Commands (all print one JSON object):
  absorb                    fold deal-sourcing-pending-notion-rows_<date>[_vNN].csv files into the
                            queue (highest version per date), then move them to <dir>/archive
                            (a file it cannot read stays in place and is reported under "skipped")
  list [--all] [--out FILE] PENDING rows (or every row); --out writes them to FILE as JSON
  upsert --rows FILE.json   JSON list of {Deal Sourcing Log property: value}; adds or updates
  mark-loaded --key KEY --page-id ID   the row now exists in Notion
  correct-ask --key KEY --ask N --reason TEXT   our own recording error: fixes ask AND first ask
Exit: 0 ok | 2 bad input or unreadable queue (nothing written) | 3 another writer holds the lock.
"""
import argparse, copy, csv, io, json, os, re, sys, time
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


METROS = ["Columbus OH", "Cincinnati OH", "Indianapolis IN", "Kansas City MO/KS",
          "Maryland (Baltimore/DC)", "Madison WI", "Grand Rapids MI", "Richmond VA",
          "Des Moines IA", "Louisville KY", "Chicago\u2013Greater Cook County IL"]
UNIT = {"suite": "ste", "building": "bldg"}


class Bad(Exception):
    pass


def undash(s):
    return re.sub(r"[\u2010-\u2015]", "-", str(s))


def metro_key(m):
    return " ".join(undash(m).lower().split())


def metro_label(m):
    return next((x for x in METROS if metro_key(x) == metro_key(m)), str(m).strip())


def norm(addr):
    """Street address without city; number ranges ("1700 - 1710") and unit/suite are kept."""
    s = re.sub(r"(?<=\d)\s*-\s*(?=\d)", "-", undash(addr).strip().lower())
    seg = [x.strip() for x in re.split(r"\s+-\s+|,", s)]
    s = " ".join([seg[0]] + [x for x in seg[1:] if re.match(r"(unit|suite|ste|bldg|building)\b|#", x)])
    words = re.sub(r"[^\w\s#-]", " ", s.replace("#", " # ")).split()
    return " ".join(UNIT.get(w, ABBR.get(w, w)) for w in words)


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


def find(rows, addr, metro, sf, ambiguous_ok=False):
    """The stored row for this property: same address and metro, SF within 2% or unknown."""
    here = [r for r in rows if norm(r[ADDR]) == norm(addr) and metro_key(r[METRO]) == metro_key(metro)]
    b = num(sf)
    if b is not None:
        exact = [r for r in here if num(r[SF]) is not None and abs(num(r[SF]) - b) <= 0.02 * max(num(r[SF]), b)]
        here = exact or [r for r in here if num(r[SF]) is None]
    if len(here) > 1 and b is None and not ambiguous_ok:
        raise Bad(f"{addr}: several stored rows share this address; give Total SF")
    return here[0] if len(here) == 1 or (here and b is not None) else None


def provisional(notes):
    return "PROVISIONAL" in notes and "PROVISIONAL-RESOLVED" not in notes


def flags(*vals):
    return ", ".join(dict.fromkeys(f.strip() for v in vals for f in v.split(",") if f.strip()))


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


def upsert(rows, incoming, today, absorbing=False):
    out = []
    for new in incoming:
        if not isinstance(new, dict):
            raise Bad("each row must be an object")
        unknown = set(new) - set(COLS)
        if unknown:
            raise Bad(f"unknown properties: {sorted(unknown)}")
        addr, metro = text(new.get(ADDR)).strip(), metro_label(text(new.get(METRO)))
        if not norm(addr) or not metro:
            raise Bad(f"address and Metro are required: {new}")
        for c in (SF, ASK, "Ask at First Sighting"):
            num(new.get(c))
        hit = find(rows, addr, metro, new.get(SF), ambiguous_ok=absorbing)
        seen = text(new.get("Date Seen")) or today
        if hit is None:
            r = {c: text(new.get(c)) for c in COLS}
            r[METRO] = metro
            r["First Sighted"] = r["First Sighted"] or seen
            r["Date Seen"] = seen
            for once, cur in (("Score at First Sighting", "Buy Box Score (100)"),
                              ("Verdict at First Sighting", "Verdict")):
                r[once] = r[once] or r[cur]
            if num(r[ASK]) is not None:
                r["Ask History"] = r["Ask History"] or f"{seen} ${num(r[ASK]):,.0f}"
                r["Ask at First Sighting"] = r["Ask at First Sighting"] or r[ASK]
            if provisional(r["Notes / Flags"]):
                r["Ask at First Sighting"] = ""
            key = base = f"{norm(addr)}|{metro_key(metro)}"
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
        if seen < hit["Last Seen"] or (absorbing and seen == hit["Last Seen"]):
            # An older sighting (or a re-absorbed file) only fills blanks; it never changes an ask.
            for c, v in new.items():
                if c not in WRITE_ONCE and c not in (ASK, "Ask History", "Price / SF") and not hit[c]:
                    hit[c] = text(v)
            res["result"] = "OLDER-SIGHTING"
            out.append(res)
            continue
        old_ask, new_ask = num(hit[ASK]), num(new.get(ASK))
        was_provisional = provisional(hit["Notes / Flags"])
        for c, v in new.items():
            v = text(v)
            if not v or c in (ADDR, METRO, "Ask History") or c in WRITE_ONCE:
                continue
            if c == "Source" and hit[c]:
                continue
            if c == "Conflict Flags":
                hit[c] = flags(hit[c], v)
                continue
            if c == "Notes / Flags" and hit[c]:
                if v not in hit[c]:
                    hit[c] = v if hit[c] in v else hit[c] + "\n" + v
                continue
            hit[c] = v
        hit["Last Seen"] = max(seen, hit["Last Seen"])
        if new_ask is not None and new_ask != old_ask:
            hit["Ask History"] = (hit["Ask History"] + "\n" + f"{seen} ${new_ask:,.0f}").strip()
            if old_ask is not None and not was_provisional:
                res["result"] = "PRICE-CUT" if new_ask < old_ask else "PRICE-RAISED"
                res.update(old_ask=old_ask, new_ask=new_ask)
        if not hit["Ask at First Sighting"] and num(hit[ASK]) is not None and not provisional(hit["Notes / Flags"]):
            hit["Ask at First Sighting"] = hit[ASK]
        out.append(res)
    return out


def read_csv(p):
    raw = p.read_bytes()
    try:
        s = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        s = raw.decode("cp1252")
    return list(csv.DictReader(io.StringIO(s, newline="")))


def pending_rows(d, src, day, ver):
    rich = {}
    imp = d / f"deal-sourcing-notion-import_{day}{f'_v{ver:02d}' if ver > 1 else ''}.csv"
    if imp.exists():
        rich = {(norm(r[ADDR]), metro_key(r[METRO])): r for r in read_csv(imp)}
    inc = []
    for r in read_csv(src):
        if None in r or None in r.values():
            raise Bad("ragged rows")
        if ADDR in r:
            x = {k: v for k, v in r.items() if k in COLS}
        else:
            x = {ADDR: r["Address"], METRO: r["Market"], SF: r["Test SF"], ASK: r["Ask"],
                 "Price / SF": r["Price/SF"], "Year Built": r["Year Built"],
                 "Floor Result": r["Floor Result"], "Verdict": r["Verdict to write"],
                 "Broker / Contact": r["Broker / Contact"], "Listing URL": r["Listing URL"],
                 "Notes / Flags": r["Notes"], "Status": "New Lead"}
            if num(r.get("Clears at ask")):
                x["Next Action"] = f"Basis clears at about ${num(r['Clears at ask']):,.0f}."
            for k, v in rich.get((norm(x[ADDR]), metro_key(x[METRO])), {}).items():
                if v and k in COLS and k not in (SF, METRO):
                    x[k] = v
        x["Date Seen"] = x.get("Date Seen") or day
        inc.append(x)
    return inc


def absorb(d, rows, today):
    """Returns (report, files to archive, skipped files); updates rows in place."""
    by_day = {}
    for p in d.glob("deal-sourcing-pending-notion-rows_*.csv"):
        m = re.fullmatch(r"deal-sourcing-pending-notion-rows_(\d{4}-\d\d-\d\d)(?:_v(\d+))?\.csv", p.name)
        if m:
            by_day.setdefault(m[1], []).append((int(m[2] or 1), p))
    done, moved, skipped = [], [], []
    for day in sorted(by_day):
        merged = []  # newest version of a listing wins; listings only in an older version are kept
        good = []
        for ver, p in sorted(by_day[day], reverse=True):
            try:
                inc = pending_rows(d, p, day, ver)
                upsert(copy.deepcopy(rows), copy.deepcopy(inc), day, absorbing=True)
                extra = [x for x in inc if not merged or find(
                    [{**x2, SF: text(x2.get(SF))} for x2 in merged], x[ADDR], x[METRO], x.get(SF), True) is None]
            except (Bad, KeyError, ValueError, csv.Error) as e:
                skipped.append({"file": p.name, "error": f"{type(e).__name__}: {e}"})
                continue
            merged += extra
            good.append(p)
        if good:
            res = upsert(rows, merged, day, absorbing=True)
            done.append({"files": [p.name for p in good], "rows": len(merged),
                         "new": sum(r["result"] == "NEW" for r in res)})
            moved += good
    return done, moved, skipped


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=DEFAULT_DIR)
    ap.add_argument("--today", default=date.today().isoformat())
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("absorb")
    ls = sub.add_parser("list")
    ls.add_argument("--all", action="store_true")
    ls.add_argument("--out")
    sub.add_parser("upsert").add_argument("--rows", required=True)
    ml = sub.add_parser("mark-loaded")
    ml.add_argument("--key", required=True)
    ml.add_argument("--page-id", required=True)
    ca = sub.add_parser("correct-ask")
    for x in ("--key", "--ask", "--reason"):
        ca.add_argument(x, required=True)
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
            sel = [r for r in rows if a.all or r["Queue State"] == "PENDING"]
            if a.out:
                Path(a.out).write_text(json.dumps(sel, indent=1), encoding="utf-8")
                out["written_to"] = a.out
            else:
                out["rows"] = sel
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
            out["absorbed"], moved, out["skipped"] = absorb(d, rows, a.today)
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
            hit = next((r for r in rows if r["Queue Key"] == a.key), None)
            if hit is None:
                raise Bad(f"no such key: {a.key}")
            if a.cmd == "mark-loaded":
                if not a.page_id.strip():
                    raise Bad("empty page id")
                hit.update({"Queue State": "LOADED", "Notion Page ID": a.page_id.strip()})
            else:
                if num(a.ask) is None or not a.reason.strip():
                    raise Bad("a number and a reason are required")
                note = f"ASK CORRECTED {a.today}: {hit[ASK] or 'blank'} to {a.ask} ({a.reason.strip()})"
                hit[ASK] = hit["Ask at First Sighting"] = a.ask
                hit["Ask History"] = (hit["Ask History"] + f"\n{a.today} ${num(a.ask):,.0f} (correction)").strip()
                hit["Notes / Flags"] = (hit["Notes / Flags"] + "\n" + note).strip()
                if num(hit[SF]):
                    hit["Price / SF"] = f"{num(a.ask) / num(hit[SF]):.2f}"
            save(d, rows)
        out["pending"] = sum(r["Queue State"] == "PENDING" for r in rows)
        out["total"] = len(rows)
        print(json.dumps(out))
        return 0
    except (Bad, OSError, ValueError, csv.Error) as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        return 2
    finally:
        if lock:
            lock.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
