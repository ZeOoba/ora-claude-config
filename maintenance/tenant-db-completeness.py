#!/usr/bin/env python3
"""Find incomplete or mislabeled rows in a Notion Tenant Database export. Read-only.

Used by the scheduled task ora-lease-terms-reconciliation (checks moved from
ora-weekly-hygiene Block J, retired 2026-12-24).

  tenant-db-completeness.py --notion-json FILE [--out FILE.md]

FILE is that task's own export: {"rows": [{"url", "Tenant Name", "Property Address",
"Suite / Unit", "Monthly Rent", "Row Retired"?}, ...]}. Retired rows are ignored.
Prints one JSON line of counts. Exit 0 = clean, 2 = findings, 1 = could not check
(unreadable file, no rows, or a needed column missing from every row).
"""
import argparse
import collections
import json
import re
import sys

ENTITY = re.compile(r"\b(LLC|L\.L\.C\.|Inc|Incorporated|Corp|Corporation|L\.P\.|LP|Partners?"
                    r"|Holdings?|Village Center)(?![\w])", re.I)
NEEDED = ("url", "Tenant Name", "Property Address", "Monthly Rent")


def live(row):
    return str(row.get("Row Retired") or "").strip().lower() not in ("__yes__", "true", "yes", "1")


def text(row, key):
    return str(row.get(key) or "").strip()


def tenant_key(name):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\b(llc|inc|incorporated|corp|corporation|ltd)\b\.?",
                                           "", name.lower()))


def rent(row):
    try:
        return round(float(str(row.get("Monthly Rent")).replace(",", "").replace("$", "")), 2)
    except ValueError:
        return None


def check(rows):
    rows = [r for r in rows if live(r)]
    blank = [r for r in rows if not text(r, "Property Address")]
    mislabel = [r for r in rows if ENTITY.search(text(r, "Property Address"))
                and not re.match(r"^\d+[\s-]", text(r, "Property Address"))]
    groups = collections.defaultdict(list)
    for r in rows:
        k, amt = tenant_key(text(r, "Tenant Name")), rent(r)
        if k and amt:  # a blank or zero rent is not evidence of a duplicate
            groups[(k, amt)].append(r)
    dup = [g for g in groups.values()
           if len({text(r, "Property Address").lower() for r in g if text(r, "Property Address")}) > 1]
    return rows, blank, mislabel, dup


def render(rows, blank, mislabel, dup):
    def line(r):
        return "- %s | %s | %s | %s" % (text(r, "Tenant Name") or "(no name)",
                                        text(r, "Property Address") or "(blank)",
                                        text(r, "Suite / Unit") or "-", r.get("url", ""))
    out = ["", "## 4. Notion Tenant Database gaps (%d live rows checked)" % len(rows), ""]
    for title, items in (("4a. No property address", blank),
                         ("4b. Property address reads as a company name", mislabel)):
        out += ["### %s: %d" % (title, len(items)), ""] + [line(r) for r in items] + [""]
    out += ["### 4c. Same tenant and rent at more than one property: %d" % len(dup), ""]
    for g in dup:
        out += [line(r) for r in g] + [""]
    return "\n".join(out) + "\n"


class Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse exits 2, which callers read as "findings"
        print("ERROR: " + message, file=sys.stderr)
        sys.exit(1)


def main(argv=None):
    ap = Parser()
    ap.add_argument("--notion-json", required=True)
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    try:
        with open(a.notion_json, encoding="utf-8-sig") as f:
            data = json.load(f)
        rows = data["rows"] if isinstance(data, dict) else data
        if not rows:
            raise ValueError("no rows in the export")
        for k in NEEDED:
            if not any(k in r for r in rows):
                raise ValueError("column %r is missing from every row" % k)
        found = check(rows)
        if not found[0]:
            raise ValueError("no live rows in the export")
        if a.out:
            with open(a.out, "w", encoding="utf-8", newline="\n") as f:
                f.write(render(*found))
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as e:
        print("ERROR: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 1
    kept, blank, mislabel, dup = found
    n = len(blank) + len(mislabel) + len(dup)
    print(json.dumps({"rows": len(kept), "blank_address": len(blank),
                      "entity_address": len(mislabel), "cross_property_duplicates": len(dup),
                      "total": n}))
    return 2 if n else 0


if __name__ == "__main__":
    sys.exit(main())
