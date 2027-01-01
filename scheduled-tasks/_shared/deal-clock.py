#!/usr/bin/env python3
"""deal-clock.py -- PSA contract-deadline arithmetic for ora-deal-aging-sla STEP 3f.

The scheduled task EXTRACTS each deadline rule from the executed PSA (and its
amendments) into a facts JSON; this script does every date computation, so no
deadline is ever computed in prose. Stdlib only.

Facts JSON:
  {"deals": [{
      "deal": "<name>",
      "executed": true,                          # REQUIRED bool
      "folder": "<deal folder>", "folder_fingerprint": "<from --describe-folder>",   # REQUIRED
      "instruments": [{"file": "<path>", "md5": "<hex>"}],   # required non-empty when executed:
                                                 # the controlling PSA + every executed amendment
      "absent": ["title_objection"],             # STANDARD_IDS the paper genuinely lacks
      "note": "<free text, e.g. why unexecuted>",  # printed at deal level
      "business_day_basis": "federal",           # anything else flags business-day rows
      "deadlines": [
        {"id": "effective_date", "label": "Effective Date", "date": "2026-11-02", "cite": "s1.1"},
        {"id": "feasibility_end", "label": "Feasibility ends", "anchor": "effective_date", "days": 45,
         "day_type": "calendar" | "business", "roll": "none" | "next_business_day",
         "cite": "s4.1", "satisfied": {"evidence": "<source of proof>"}},
        {"id": "closing", ...}
      ]}]}

Relative "folder" and instrument paths resolve against ROOT (the OneDrive root; override with
ORA_ONEDRIVE_ROOT), never the caller's working directory.

A deadline is a fixed "date" or "anchor" + integer "days" (negative allowed); "roll"
applies to either. An executed deal must extract or declare "absent" every STANDARD_ID;
"effective_date" and "closing" can never be absent. A missing, unparsable or cyclic
anchor makes the row UNRESOLVED -- never guessed. "satisfied" counts only as
{"evidence": "<non-blank>"}.

Row status:  SATISFIED | OVERDUE | DUE_SOON (<= 5 business days, incl. today) |
             UPCOMING (<= 30 calendar days) | LATER | UNRESOLVED
Deal status: OK | INCOMPLETE_EXTRACTION | NO_CLOCK_UNEXECUTED | PSA_UNREADABLE (IO/lock;
             transient -- keep cached facts) | PSA_CHANGED | PSA_MISSING | INVALID_FACTS
             (the last three mean: re-extract this deal)

Usage:
  python deal-clock.py facts.json [--today YYYY-MM-DD] [--markdown]
  python deal-clock.py --describe-folder <deal folder>   # recursive fingerprint + md5 of contract files
Exit: 0 computed (findings live in the output); 3 facts file is not valid JSON or not
{"deals": [...]} (caller may rebuild it); 4 did not run -- facts file unreadable or an
unexpected failure (caller keeps its cache). Python itself exits 2 when this script is
missing, which is why neither code is 2. Output is always UTF-8.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys

DUE_SOON_BUSINESS_DAYS = 5
UPCOMING_CALENDAR_DAYS = 30
STATUS_ORDER = ["OVERDUE", "UNRESOLVED", "DUE_SOON", "UPCOMING", "LATER", "SATISFIED"]
REQUIRED_EXECUTED_IDS = ("effective_date", "closing")
# Every executed deal must either extract each of these or list it in "absent", so a
# deadline the extractor skipped can never read as OK. Required ids cannot be absent.
STANDARD_IDS = ("effective_date", "deposit_due", "feasibility_end", "title_objection", "closing")
# Deliberately over-inclusive: a false match only costs one extra re-extraction, a miss
# leaves a stale clock. "terminat" added after the real-folder probe (2026-12-01) found a
# PSA termination the first pattern skipped; the sale/contract/waiver/letter terms after
# the round-2 REFUTE counted 127 instrument-like names the earlier pattern missed.
INSTRUMENT_NAME = re.compile(
    r"psa|purchase|sale agreement|agreement of sale|contract|letter agreement|waiver|"
    r"amend|addend|reinstat|revival|extension|terminat|escrow", re.I)
INSTRUMENT_EXT = (".pdf", ".docx", ".doc")
EXIT_MALFORMED = 3   # facts file is not valid JSON / schema -> caller may rebuild the cache
EXIT_DID_NOT_RUN = 4  # could not read the facts file or an unexpected failure -> keep the cache


# Cached facts store "Business/<deal>" paths relative to this root.
# A relative override would bring the working directory back in, so it is ignored.
_ENV_ROOT = os.environ.get("ORA_ONEDRIVE_ROOT", "")
ROOT = _ENV_ROOT if os.path.isabs(_ENV_ROOT) else os.path.join(
    os.path.expanduser("~"), "OneDrive - Oxford Capital Partners")


def _abs(path):
    return path if os.path.isabs(path) else os.path.join(ROOT, path)


class InputError(ValueError):
    pass


# ---------------------------------------------------------------- calendar
def _nth_weekday(year, month, weekday, n):
    d = dt.date(year, month, 1)
    d += dt.timedelta(days=(weekday - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def _last_weekday(year, month, weekday):
    d = dt.date(year + (month == 12), month % 12 + 1, 1) - dt.timedelta(days=1)
    return d - dt.timedelta(days=(d.weekday() - weekday) % 7)


def _observed(d):
    if d.weekday() == 5:
        return d - dt.timedelta(days=1)
    if d.weekday() == 6:
        return d + dt.timedelta(days=1)
    return d


def federal_holidays(year):
    """US federal holidays (observed dates) falling in a given year."""
    fixed = [dt.date(year, 1, 1), dt.date(year, 6, 19), dt.date(year, 7, 4),
             dt.date(year, 11, 11), dt.date(year, 12, 25)]
    floating = [_nth_weekday(year, 1, 0, 3), _nth_weekday(year, 2, 0, 3),
                _last_weekday(year, 5, 0), _nth_weekday(year, 9, 0, 1),
                _nth_weekday(year, 10, 0, 2), _nth_weekday(year, 11, 3, 4)]
    days = {_observed(d) for d in fixed} | set(floating)
    if year < dt.MAXYEAR:
        nxt = _observed(dt.date(year + 1, 1, 1))  # Sat New Year's -> Dec 31 of this year
        if nxt.year == year:
            days.add(nxt)
    return {d for d in days if d.year == year}


_HOL_CACHE = {}


def is_business_day(d):
    if d.weekday() >= 5:
        return False
    if d.year not in _HOL_CACHE:
        _HOL_CACHE[d.year] = federal_holidays(d.year)
    return d not in _HOL_CACHE[d.year]


def add_business_days(d, n):
    step = 1 if n >= 0 else -1
    remaining = abs(n)
    while remaining:
        d += dt.timedelta(days=step)
        if is_business_day(d):
            remaining -= 1
    return d


def next_business_day(d):
    while not is_business_day(d):
        d += dt.timedelta(days=1)
    return d


def business_days_between(start, end):
    """Business days in (start, end]; 0 when end <= start."""
    count, d = 0, start
    while d < end:
        d += dt.timedelta(days=1)
        if is_business_day(d):
            count += 1
    return count


# ---------------------------------------------------------------- files
def md5_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def describe_folder(folder):
    """Every contract-instrument-looking file under a deal folder (recursive), with md5s and
    a fingerprint of the whole set (relative path + md5). Raises OSError if unreadable."""
    real = _abs(folder)
    if not os.path.isdir(real):
        raise FileNotFoundError(real)
    files = []

    def _raise(err):  # an unlistable subfolder must not silently drop out of the fingerprint
        raise err
    for root, dirs, names in os.walk(real, onerror=_raise):
        dirs.sort()
        for name in sorted(names):
            if name.lower().endswith(INSTRUMENT_EXT) and INSTRUMENT_NAME.search(name):
                p = os.path.join(root, name)
                # report paths in the caller's form (relative stays relative)
                shown = os.path.join(folder, os.path.relpath(p, real))
                files.append({"file": shown, "md5": md5_file(p)})
    rel = [f"{os.path.relpath(f['file'], folder).replace(os.sep, '/')}|{f['md5']}" for f in files]
    fp = hashlib.sha256("\n".join(sorted(rel)).encode("utf-8")).hexdigest()
    return {"folder": folder, "folder_fingerprint": fp, "files": files}


# ---------------------------------------------------------------- compute
def _parse_date(s):
    try:
        return dt.date.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def _validate_deal(deal):
    name = deal.get("deal") if isinstance(deal, dict) else None
    if not isinstance(name, str) or not name:
        raise InputError("deal needs a non-empty string 'deal'")
    if not isinstance(deal.get("executed"), bool):
        raise InputError("'executed' is required and must be true or false")
    for k in ("folder", "folder_fingerprint"):
        if not isinstance(deal.get(k), str) or not deal[k]:
            raise InputError(f"'{k}' is required (run --describe-folder)")
    absent = deal.get("absent", [])
    if not isinstance(absent, list) or not all(isinstance(a, str) for a in absent):
        raise InputError("'absent' must be a list of deadline ids")
    if deal["executed"]:
        inst = deal.get("instruments")
        if not isinstance(inst, list) or not inst:
            raise InputError("an executed deal needs a non-empty 'instruments' list")
        for i in inst:
            if not isinstance(i, dict) or not isinstance(i.get("file"), str) or not isinstance(i.get("md5"), str) or not i["md5"]:
                raise InputError("each instrument needs string 'file' and 'md5'")
    items = deal.get("deadlines")
    if not isinstance(items, list):
        raise InputError("'deadlines' must be a list")
    seen = set()
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("id"), str) or not it["id"]:
            raise InputError("every deadline needs a string 'id'")
        tag = it["id"]
        if tag in seen:
            raise InputError(f"duplicate deadline id '{tag}'")
        seen.add(tag)
        has_date = "date" in it
        has_rule = "anchor" in it or "days" in it
        if has_date == has_rule:
            raise InputError(f"{tag}: give exactly one of 'date' or 'anchor'+'days'")
        if has_rule:
            if not isinstance(it.get("anchor"), str):
                raise InputError(f"{tag}: 'anchor' must be a string id")
            if isinstance(it.get("days"), bool) or not isinstance(it.get("days"), int):
                raise InputError(f"{tag}: 'days' must be an integer")
            if it.get("day_type", "calendar") not in ("calendar", "business"):
                raise InputError(f"{tag}: day_type must be calendar|business")
        if it.get("roll", "none") not in ("none", "next_business_day"):
            raise InputError(f"{tag}: roll must be none|next_business_day")


def _resolve(items):
    """Return {id: (date|None, rolled, reason|None)}."""
    by = {it["id"]: it for it in items}
    out, visiting = {}, set()

    def go(i):
        if i in out:
            return out[i]
        if i not in by:
            return (None, False, f"anchor '{i}' not extracted")
        if i in visiting:
            return (None, False, f"anchor cycle through '{i}'")
        visiting.add(i)
        it = by[i]
        try:
            if "date" in it:
                d = _parse_date(it["date"])
                why = None if d else f"unparsable date '{it['date']}' (need YYYY-MM-DD)"
            else:
                base, _, up = go(it["anchor"])
                if base is None:
                    d, why = None, (up if "cycle" in (up or "") else f"anchor '{it['anchor']}' unresolved: {up}")
                elif it.get("day_type", "calendar") == "business":
                    d, why = add_business_days(base, it["days"]), None
                else:
                    d, why = base + dt.timedelta(days=it["days"]), None
            rolled = False
            if d is not None and it.get("roll", "none") == "next_business_day":
                rd = next_business_day(d)
                rolled, d = rd != d, rd
            res = (d, rolled, why)
        except OverflowError:
            res = (None, False, "date out of range")
        visiting.discard(i)
        out[i] = res
        return res

    for it in items:
        go(it["id"])
    return out


def _status(due, today, satisfied):
    if satisfied:
        return "SATISFIED"
    if due < today:
        return "OVERDUE"
    if business_days_between(today, due) <= DUE_SOON_BUSINESS_DAYS:
        return "DUE_SOON"
    if (due - today).days <= UPCOMING_CALENDAR_DAYS:
        return "UPCOMING"
    return "LATER"


def _provenance_status(deal):
    """(status, reason): PSA_MISSING / PSA_CHANGED / PSA_UNREADABLE / None, from the
    folder fingerprint and each instrument's md5. An IO error stays per-deal."""
    try:
        if not os.path.isdir(_abs(deal["folder"])):
            return "PSA_MISSING", f"deal folder not found: {_abs(deal['folder'])}"
        if describe_folder(deal["folder"])["folder_fingerprint"] != deal["folder_fingerprint"]:
            return "PSA_CHANGED", "contract-file set in the deal folder changed since extraction"
        for i in deal.get("instruments") or []:
            path = _abs(i["file"])
            if not os.path.isfile(path):
                return "PSA_MISSING", f"instrument not found: {i['file']}"
            if md5_file(path).lower() != i["md5"].lower():
                return "PSA_CHANGED", f"instrument changed: {i['file']}"
    except OSError as e:
        return "PSA_UNREADABLE", f"{type(e).__name__}: {e}"
    return None, None


def compute_deal(deal, today):
    name = deal.get("deal") if isinstance(deal, dict) and isinstance(deal.get("deal"), str) else "<unnamed deal>"
    note = deal.get("note") if isinstance(deal, dict) and isinstance(deal.get("note"), str) else None
    result = {"deal": name, "deal_status": "OK", "reason": None, "note": note, "deadlines": []}
    try:
        _validate_deal(deal)
    except InputError as e:
        result.update(deal_status="INVALID_FACTS", reason=str(e))
        return result
    try:
        return _compute_valid(deal, today, result)
    except Exception as e:  # never let one deal blind the file
        result.update(deal_status="INVALID_FACTS", reason=f"{type(e).__name__}: {e}", deadlines=[])
        return result


def _compute_valid(deal, today, result):
    prov, why = _provenance_status(deal)
    if not deal["executed"]:
        result.update(deal_status=prov or "NO_CLOCK_UNEXECUTED", reason=why)
        return result
    stale = prov in ("PSA_CHANGED", "PSA_MISSING")
    unverified = prov == "PSA_UNREADABLE"
    if prov:
        result.update(deal_status=prov, reason=why)
    ids = {it["id"] for it in deal["deadlines"]}
    absent = set(deal.get("absent", [])) - set(REQUIRED_EXECUTED_IDS)
    missing = [i for i in STANDARD_IDS if i not in ids and i not in absent]
    if missing and not stale:
        gap = "neither extracted nor declared absent: " + ", ".join(missing)
        if unverified:  # keep the unreadable status (it leads) but never hide the gap
            result["reason"] = f"{why}; {gap}"
        else:
            result.update(deal_status="INCOMPLETE_EXTRACTION", reason=gap)

    basis = str(deal.get("business_day_basis", "federal")).strip().lower()
    resolved = _resolve(deal["deadlines"])
    for it in deal["deadlines"]:
        due, rolled, why = resolved[it["id"]]
        flags = ["STALE_EXTRACTION"] if stale else (["PROVENANCE_UNVERIFIED"] if unverified else [])
        if basis != "federal" and (it.get("day_type") == "business" or it.get("roll") == "next_business_day"):
            flags.append("VERIFY_BUSINESS_DAY_BASIS")
        sat = it.get("satisfied")
        evidence = sat.get("evidence") if isinstance(sat, dict) else None
        has_evidence = isinstance(evidence, str) and evidence.strip() != ""
        if sat and not has_evidence:
            flags.append("SATISFIED_WITHOUT_EVIDENCE")
        row = {"id": it["id"], "label": it.get("label", it["id"]), "cite": it.get("cite", ""),
               "due": due.isoformat() if due else None, "rolled": rolled, "flags": flags,
               "evidence": evidence if has_evidence else None}
        if due is None:
            row.update(status="UNRESOLVED", days_remaining=None, reason=why)
        else:
            row.update(status=_status(due, today, has_evidence), days_remaining=(due - today).days)
        result["deadlines"].append(row)
    return result


def compute(payload, today):
    if not isinstance(payload, dict) or not isinstance(payload.get("deals"), list):
        raise InputError("top level must be an object with a 'deals' list")
    deals = [compute_deal(d, today) for d in payload["deals"]]
    summary = {s: 0 for s in STATUS_ORDER}
    for d in deals:
        for r in d["deadlines"]:
            summary[r["status"]] += 1
    return {"as_of": today.isoformat(), "deals": deals, "summary": summary}


def _cell(v):
    return re.sub(r"[\r\n]+", " ", str(v)).replace("|", "\\|")


def to_markdown(out):
    lines = [f"PSA contract clock as of {out['as_of']}", "",
             "| Deal | Deadline | Due | Days | Status | Cite | Flags |",
             "|---|---|---|---|---|---|---|"]
    rows = []
    for d in out["deals"]:
        for r in d["deadlines"]:
            rows.append((STATUS_ORDER.index(r["status"]), r["due"] or "9999", d["deal"], r))
    for _, _, name, r in sorted(rows, key=lambda x: (x[0], x[1])):
        days = "" if r["days_remaining"] is None else str(r["days_remaining"])
        flags = ", ".join(r["flags"] + ([r["reason"]] if r.get("reason") else []))
        due = (r["due"] or "-") + (" (rolled)" if r["rolled"] else "")
        cells = [name, r["label"], due, days, r["status"], r["cite"], flags]
        lines.append("| " + " | ".join(_cell(c) for c in cells) + " |")
    notes = [f"- {_cell(d['deal'])}: {d['deal_status']}"
             + (f" ({_cell(d['reason'])})" if d.get("reason") else "")
             + (f" -- note: {_cell(d['note'])}" if d.get("note") else "")
             for d in out["deals"] if d["deal_status"] != "OK" or d.get("note")]
    if notes:
        lines += ["", "Deal-level:"] + notes
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("facts", nargs="?")
    ap.add_argument("--today")
    ap.add_argument("--markdown", action="store_true")
    ap.add_argument("--describe-folder")
    a = ap.parse_args(argv)
    # Scheduled runs redirect stdout; on Windows that defaults to cp1252, and a label with
    # an arrow or section sign crashed every run (round-2 REFUTE). Always emit UTF-8.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    try:
        if a.describe_folder:
            text = json.dumps(describe_folder(a.describe_folder), indent=2, ensure_ascii=False)
        else:
            if not a.facts:
                raise InputError("facts file required")
            today = dt.date.fromisoformat(a.today) if a.today else dt.date.today()
            try:
                with open(a.facts, encoding="utf-8") as f:
                    payload = json.load(f)
            except (json.JSONDecodeError, UnicodeDecodeError) as e:
                raise InputError(f"facts file is not valid JSON: {e}")
            out = compute(payload, today)
            text = to_markdown(out) if a.markdown else json.dumps(out, indent=2, ensure_ascii=False)
        sys.stdout.write(text + "\n")
        sys.stdout.flush()
    except InputError as e:
        print(f"deal-clock: malformed facts: {e}", file=sys.stderr)
        return EXIT_MALFORMED
    except Exception as e:  # IO/lock/unexpected: did not run -- the caller keeps its cache
        print(f"deal-clock: did not run: {type(e).__name__}: {e}", file=sys.stderr)
        return EXIT_DID_NOT_RUN
    return 0


if __name__ == "__main__":
    sys.exit(main())
