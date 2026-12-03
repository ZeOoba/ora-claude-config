#!/usr/bin/env python3
"""renewal-ladder.py -- the deterministic half of the renewal-desk agent.

Turns the Master Tenant Rent Roll (as read by
scheduled-tasks/ora-renewal-hubspot-reconcile/read_rent_roll.py, which never names the
workbook on a command line and never writes it) plus an optional HubSpot deals export
into ONE renewal ladder: every tenanted lease ending within 18 months (or already past
its end), bucketed by calendar months to Lease End (6 / 9 / 12 / 18 / past end).

Reused rules (the reconcile task's SKILL.md is the source; divergences are named):
  * HubSpot deal matching = ora-renewal-hubspot-reconcile STEP 3 (dealname contains
    "Lease Renewal"; tenant name before " — Lease Renewal" or after "Lease Renewal — ";
    compared to BOTH Company and Tenant Name; ambiguous -> AMBIGUOUS, never guessed).
  * Rent gap = the same task's STEP 6a (Gabriel-approved 2026-09-19): building-median
    proxy from executed leases in the last 12 months, n >= 2, size-adjusted DOWN only at
    7% per doubling capped at 30%, gap floored at 0, TREND DOWN guard. It is NOT a
    market rent and NOT a price recommendation. Where STEP 6a is silent this script
    decides: the TREND DOWN second gap takes the same size adjustment as the median
    gap; a tie on the newest Lease Start takes the lowest $/SF; bucket gap totals use
    the newest-lease gap on TREND DOWN rows.
  * Coverage = STEP 3: only OPEN deals attach, and only an open deal for the coming
    expiry counts: RENEWED, DEAL OPEN rows count in no_deal. A closed deal never covers the coming
    expiry (reconcile writes closedate = the new Lease End on a win, so a closedwon deal
    is the one that produced the CURRENT term); closed deals are only counted. An open
    deal whose target is more than 31 days before the roster's Lease End is a renewal
    already done with the deal left open: status RENEWED, DEAL OPEN, listed under
    hubspot_hygiene (also for leases off the ladder).
  * VACATING rows (Notice to Vacate = Yes) are always listed, bucketed by the move-out
    date when the roster has one, else by Lease End; past 18 months -> "beyond 18".

Usage:
  python renewal-ladder.py <rr.json> [--deals deals.json] [--facts facts.json]
                           [--today YYYY-MM-DD] [--out ladder.json] [--md]

deals.json: a list of deals (or {"results": [...]}, HubSpot's shape), each with
dealname, dealstage, closedate, hs_lastmodifieddate (flat or under "properties").
facts.json: tenant facts the caller read from Notion or the lease, a list of
{"property", "unit", "tenant"?, "notice_by"?: "YYYY-MM-DD" | "notice_days"?: int,
 "note"?, "ar_as_of"?: "YYYY-MM-DD"}, each with at least one of notice_by, notice_days
or ar_as_of. Matched on the roster's exact Property + Unit; when two roster rows share
a unit, "tenant" is required. Option deadlines are computed for RENEWAL rows only.
The script, not the caller, does the date arithmetic:
notice_by = Lease End - notice_days, days_to_notice, passed, and ar_stale (AR as-of
more than 90 days before today).

Prints RESULT_JSON=<json> as its last line. Exit 0 = ladder built; 2 = bad input
(reader not ok, gate failed, workbook as-of stale > 7 days or in the future, malformed
file) with a "BAD INPUT:" line. Read-only: writes only --out.
"""
import argparse
import calendar
import datetime as dt
import json
import math
import re
import statistics
import sys

STALE_DAYS = 7
DEAL_STALE_DAYS = 30
OPEN_EXCLUDE = {"closedwon", "closedlost"}
COMMON_TOKENS = {"enterprises", "enterprise", "performance", "services", "group", "industries",
                 "holdings", "company", "llc", "inc"}
SUFFIXES = {"llc", "inc", "ltd", "co", "corp", "corporation", "company", "lp", "llp", "pllc"}
ALIASES = {  # reconcile STEP 3 known aliases: deal-name form -> roster form
    "pups dog training": "pups dog obedience training",
    "corsets and cogs": "austin walter ventures ltd corsets and cogs",
    "hermiston": "scott d and lauren payne hermiston",
    "mo department of agriculture": "state of missouri department of agriculture",
}
BASIS = [("red branch", "NNN"), ("northwood", "gross plus utilities"),
         ("29000 information", "modified gross"), ("rarig", "modified gross"),
         ("9620 state", "gross")]
STANDING = {  # reconcile STEP 4 standing exclusions (Gabriel 2026-09-18 / 09-21)
    "adkins towing": "standing exclusion: month-to-month at an intentional rate (2026-09-18)",
    "anibal morales": "standing exclusion: ORA gave notice (2026-09-18); re-check, the roster now shows a term",
    "insite build": "standing exclusion: $50/mo sign licence, month-to-month (2026-09-21)",
}
ACTIONS = {
    "past end": "Past lease end: confirm where the tenant stands and get the renewal papered now",
    "6": "Offer should be out: send or chase the renewal offer (document-assembly)",
    "9": "Price the scenarios (renewal_economics.py) and prepare the offer",
    "12": "Open or verify the HubSpot deal; check the renewal option and notice window",
    "18": "Plan: confirm lease options and notice dates; set the renewal strategy",
}
CATEGORY_ACTIONS = {
    "VACATING": "Re-lease: tenant gave notice (vacancy-listing-packager for the listing)",
    "MTM": "Month-to-month: decide whether to paper a term",
    "EXPIRED": "Expired in the roster: confirm whether the tenant is month-to-month or gone",
}
GAP_LABEL = ("building-median proxy from executed leases in the last 12 months (small n) - "
             "NOT a market rent and NOT a price recommendation")


class BadInput(Exception):
    pass


def parse_date(v):
    if isinstance(v, dt.date):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
        if v > 1e11:            # epoch milliseconds (HubSpot)
            return dt.datetime.fromtimestamp(v / 1000, dt.timezone.utc).date()
        if 20000 < v < 80000:   # Excel serial day (1954..2119)
            return dt.date(1899, 12, 30) + dt.timedelta(days=int(v))
        return None
    if not isinstance(v, str):
        return None
    s = v.strip()[:10]
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        return None


def add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12)
    y += d.year
    m += 1
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)) and math.isfinite(v):
        return float(v)
    return None


def text(v):
    return "" if v is None else str(v).strip()


def unit_text(v):
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return text(v)


ABBREV = {"assoc": "association", "assn": "association", "dept": "department",
          "intl": "international", "svcs": "services", "svc": "service", "mfg": "manufacturing",
          "bros": "brothers", "mgmt": "management", "natl": "national"}


def norm(name):
    s = text(name).casefold().replace("&", " and ")
    s = re.sub(r"[^0-9a-z ]+", " ", s)
    raw = [t for t in s.split() if t]
    toks, run = [], []
    for t in raw + [""]:
        if len(t) == 1:
            run.append(t)
            continue
        if len(run) >= 2:
            toks.append("".join(run))
        else:
            toks.extend(run)
        run = []
        if t:
            toks.append(ABBREV.get(t, t))
    while toks and toks[-1] in SUFFIXES:
        toks.pop()
    return " ".join(toks)


def bucket_for(end, today):
    if end < today:
        return "past end"
    for n in (6, 9, 12, 18):
        if end <= add_months(today, n):
            return str(n)
    return None


def category(r):
    status = text(r.get("Status")).casefold()
    ltype = text(r.get("Lease Type")).casefold()
    if text(r.get("Notice to Vacate")).casefold() == "yes":
        return "VACATING"
    if "mtm" in status or ltype in ("mtm", "month-to-month", "month to month"):
        return "MTM"
    if status.startswith("expired"):
        return "EXPIRED"
    return "RENEWAL"


def tenant_of(r):
    return text(r.get("Company")) or text(r.get("Tenant Name"))


def has_tenant(r):
    t = tenant_of(r)
    return bool(t) and not t.casefold().startswith("vacant")


def basis_for(prop):
    p = text(prop).casefold()
    for key, label in BASIS:
        if key in p:
            return label
    return "basis unverified"


def in_place_psf(r):
    psf = num(r.get("Rent / SF"))
    if psf is not None:
        return psf
    sf, ann = num(r.get("Sq Ft")), num(r.get("Annual Rent"))
    return ann / sf if sf and ann is not None else None


def rent_gap(target, rows, today):
    prop = text(target.get("Property"))
    comps = []
    for r in rows:
        if text(r.get("Property")) != prop:
            continue
        mr, sf, psf = num(r.get("Monthly Rent")), num(r.get("Sq Ft")), num(r.get("Rent / SF"))
        start = parse_date(r.get("Lease Start"))
        if not (mr and mr > 0 and sf and sf > 0 and psf is not None):
            continue
        if text(r.get("Notice to Vacate")).casefold() == "yes":
            continue
        if text(r.get("Status")) not in ("Active", "Expiring Soon"):
            continue
        if start is None or start > today or (today - start).days > 365:
            continue
        comps.append((start, psf, sf))
    out = {"n": len(comps), "basis": basis_for(prop), "label": GAP_LABEL, "proxy_psf": None,
           "adjusted_proxy_psf": None, "ref_sf": None, "gap_per_year": None, "below_10pct": None,
           "trend_down": False, "newest_psf": None, "gap_per_year_vs_newest": None}
    sf, ip = num(target.get("Sq Ft")), in_place_psf(target)
    out["in_place_psf"] = ip
    if len(comps) < 2 or not sf or ip is None:
        return out
    proxy = statistics.median(c[1] for c in comps)
    ref = statistics.median(c[2] for c in comps)
    adj = proxy * (1 - min(0.30, 0.07 * math.log2(sf / ref))) if sf > ref else proxy
    out.update(proxy_psf=proxy, ref_sf=ref, adjusted_proxy_psf=adj, vs_proxy_pct=ip / adj - 1,
               gap_per_year=round(max(0.0, (adj - ip) * sf), 2), below_10pct=ip < 0.90 * adj)
    latest = max(c[0] for c in comps)
    newest = min(c[1] for c in comps if c[0] == latest)   # tie: lowest $/SF, order-independent
    if newest < 0.95 * proxy:
        adj_newest = newest * adj / proxy                  # same size adjustment as the median
        out.update(trend_down=True, newest_psf=newest, adjusted_newest_psf=adj_newest,
                   gap_per_year_vs_newest=round(max(0.0, (adj_newest - ip) * sf), 2))
    return out


def load_deals(path):
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:
        raise BadInput(f"deals file unreadable: {e}")
    if isinstance(raw, dict) and isinstance(raw.get("results"), list):
        raw = raw["results"]
    if not isinstance(raw, list):
        raise BadInput("deals file must be a list of deals or {\"results\": [...]}")
    deals = []
    for i, d in enumerate(raw):
        if not isinstance(d, dict):
            raise BadInput(f"deal {i} is not an object")
        p = dict(d.get("properties") or {}) if isinstance(d.get("properties"), dict) else {}
        p.update({k: v for k, v in d.items() if k != "properties"})
        if not isinstance(p.get("dealname"), str):
            raise BadInput(f"deal {i} has no string dealname")
        p.setdefault("id", d.get("id") or d.get("hs_object_id"))
        deals.append(p)
    return deals


def load_facts(path):
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError) as e:
        raise BadInput(f"facts file unreadable: {e}")
    if not isinstance(raw, list):
        raise BadInput("facts file must be a list")
    out = []
    for i, o in enumerate(raw):
        if not isinstance(o, dict) or not text(o.get("property")) or o.get("unit") is None:
            raise BadInput(f"fact {i} needs property and unit")
        f = {"i": i, "property": text(o["property"]), "unit": unit_text(o["unit"]),
             "tenant": text(o.get("tenant")) or None, "note": text(o.get("note")),
             "notice_by": None, "notice_days": None, "ar_as_of": None}
        if o.get("notice_by") is not None:
            nb = parse_date(o["notice_by"]) if isinstance(o["notice_by"], str) else None
            if nb is None:
                raise BadInput(f"fact {i} notice_by {o['notice_by']!r} is not YYYY-MM-DD")
            f["notice_by"] = nb
        if o.get("notice_days") is not None:
            nd = o["notice_days"]
            if isinstance(nd, bool) or not isinstance(nd, int) or nd < 0:
                raise BadInput(f"fact {i} notice_days {nd!r} is not a whole number of days")
            f["notice_days"] = nd
        if o.get("ar_as_of") is not None:
            ad = parse_date(o["ar_as_of"]) if isinstance(o["ar_as_of"], str) else None
            if ad is None:
                raise BadInput(f"fact {i} ar_as_of {o['ar_as_of']!r} is not YYYY-MM-DD")
            f["ar_as_of"] = ad
        if f["notice_by"] is None and f["notice_days"] is None and f["ar_as_of"] is None:
            raise BadInput(f"fact {i} carries none of notice_by, notice_days, ar_as_of")
        out.append(f)
    return out


def deal_tenant(dealname):
    m = re.match(r"^\s*Lease Renewal\s*[—–-]\s*(.+?)\s*$", dealname, re.I)
    if m:
        return m.group(1)
    m = re.match(r"^\s*(.+?)\s*[—–-]\s*Lease Renewal\b.*$", dealname, re.I)
    return m.group(1) if m else None


def name_hits(dn, r):
    names = {norm(r.get("Company")), norm(r.get("Tenant Name"))} - {""}
    for cand in {dn, ALIASES.get(dn, dn)}:
        if not cand:
            continue
        if cand in names:
            return True
        toks = cand.split()
        if len(toks) < 2 or all(t in COMMON_TOKENS for t in toks):
            continue
        pat = r"(^| )" + re.escape(cand) + r"( |$)"
        if any(re.search(pat, n) for n in names):
            return True
    return False


def match_deals(deals, rows, today):
    attached = {id(r): [] for r in rows}
    ambiguous = set()
    unmatched = []

    def miss(d, stage, reason):
        if stage not in OPEN_EXCLUDE:
            unmatched.append({"dealname": d["dealname"], "stage": stage, "reason": reason})

    for d in deals:
        if "lease renewal" not in d["dealname"].casefold():
            continue
        stage = text(d.get("dealstage"))
        t = deal_tenant(d["dealname"])
        if t is None:
            miss(d, stage, "name not parseable")
            continue
        n = norm(t)
        toks = n.split()
        if toks and all(tk in COMMON_TOKENS for tk in toks) and n not in ALIASES:
            miss(d, stage, "common token")
            continue
        hits = [r for r in rows if has_tenant(r) and name_hits(n, r)]
        if len(hits) == 1:
            attached[id(hits[0])].append(d)
        elif len(hits) > 1:
            ambiguous.update(id(r) for r in hits)
            miss(d, stage, f"ambiguous: {len(hits)} roster rows")
        else:
            miss(d, stage, "no roster row")
    hygiene = []
    result = {"_unmatched": unmatched, "_hygiene": hygiene}
    for r in rows:
        end = parse_date(r.get("Lease End"))
        mine = attached[id(r)]
        closed_n = sum(text(d.get("dealstage")) in OPEN_EXCLUDE for d in mine)
        open_ds = [d for d in mine if text(d.get("dealstage")) not in OPEN_EXCLUDE]
        if not open_ds:
            result[id(r)] = {"status": "AMBIGUOUS" if id(r) in ambiguous else "NO DEAL",
                             "closed_deals": closed_n}
            continue
        d = max(open_ds, key=lambda x: parse_date(x.get("hs_lastmodifieddate")) or dt.date.min)
        mod = parse_date(d.get("hs_lastmodifieddate"))
        target = parse_date(d.get("closedate"))
        noticed = category(r) == "VACATING"
        renewed = (not noticed and end is not None and target is not None
                   and (end - target).days > 31)
        if renewed or noticed:
            hygiene.append({"dealname": d["dealname"], "stage": text(d.get("dealstage")),
                            "deal_target": target.isoformat() if target else None,
                            "roster_lease_end": end.isoformat() if end else None,
                            "property": text(r.get("Property")), "unit": unit_text(r.get("Unit")),
                            "reason": ("tenant gave notice; reconcile should close-lost" if noticed else
                                       "roster already shows a later Lease End; reconcile should close-won")})
        result[id(r)] = {"status": "RENEWED, DEAL OPEN" if renewed else "MATCHED",
                         "deal_id": d.get("id"), "dealname": d["dealname"],
                         "stage": text(d.get("dealstage")), "closedate": text(d.get("closedate"))[:10],
                         "last_modified": mod.isoformat() if mod else None,
                         "stale": mod is None or (today - mod).days > DEAL_STALE_DAYS,
                         "open_deals": len(open_ds), "closed_deals": closed_n}
    return result


def build(rr, deals, today, facts=None):
    if not isinstance(rr, dict) or not isinstance(rr.get("rows"), list):
        raise BadInput("rent-roll JSON has no 'rows' list (expected read_rent_roll.py output)")
    if rr.get("ok") is not True:
        raise BadInput("rent-roll reader did not report ok: true")
    if rr.get("gate_failures"):
        raise BadInput(f"rent-roll reader gate failed: {rr['gate_failures']}")
    as_of = parse_date(rr.get("as_of"))
    if as_of is None:
        raise BadInput("rent-roll as_of missing or not a date")
    if as_of > today:
        raise BadInput(f"rent-roll as_of {as_of} is after today {today}")
    if (today - as_of).days > STALE_DAYS:
        raise BadInput(f"rent-roll as_of {as_of} is more than {STALE_DAYS} days old")
    rows = [r for r in rr["rows"] if isinstance(r, dict)]
    hub = match_deals(deals, rows, today) if deals is not None else None
    facts_by_key = {}
    for f in facts or []:
        facts_by_key.setdefault((f["property"], f["unit"]), []).append(f)
    roster_per_key = {}
    for r in rows:
        if has_tenant(r):
            k = (text(r.get("Property")), unit_text(r.get("Unit")))
            roster_per_key[k] = roster_per_key.get(k, 0) + 1
    used_facts, dup_facts, name_miss = set(), set(), set()
    three_years_ago = add_months(today, -36)
    ar_cutoff = today - dt.timedelta(days=90)
    ladder, unparseable = [], []
    for r in rows:
        if not has_tenant(r):
            continue
        end = parse_date(r.get("Lease End"))
        if end is None:
            if text(r.get("Lease End")):
                unparseable.append({"property": text(r.get("Property")), "unit": unit_text(r.get("Unit")),
                                    "tenant": tenant_of(r), "lease_end": text(r.get("Lease End"))})
            continue
        cat = category(r)
        move_out = parse_date(r.get("Move-Out Date (if not Lease End)")) if cat == "VACATING" else None
        b = bucket_for(move_out or end, today)
        if b is None:
            if cat != "VACATING":
                continue
            b = "beyond 18"
        note = next((v for k, v in STANDING.items()
                     if k in norm(r.get("Company")) or k in norm(r.get("Tenant Name"))), None)
        start = parse_date(r.get("Lease Start"))
        esc = parse_date(r.get("Escalation Date"))
        key = (text(r.get("Property")), unit_text(r.get("Unit")))
        mine = []
        for f in facts_by_key.get(key, []):
            if f["tenant"]:
                if name_hits(norm(f["tenant"]), r):
                    mine.append(f)
                else:
                    name_miss.add(f["i"])
            elif roster_per_key.get(key, 0) > 1:
                dup_facts.add(f["i"])
            else:
                mine.append(f)
        used_facts.update(f["i"] for f in mine)
        opt = None
        deadlines = []
        for f in (mine if cat == "RENEWAL" else []):
            nb = f["notice_by"] or (end - dt.timedelta(days=f["notice_days"]) if f["notice_days"] is not None else None)
            if nb is not None:
                deadlines.append((nb, f))
        if deadlines:
            nb, f = min(deadlines, key=lambda x: x[0])
            opt = {"notice_by": nb.isoformat(), "note": f["note"],
                   "basis": "notice_by" if f["notice_by"] else f"Lease End minus {f['notice_days']} days",
                   "days_to_notice": (nb - today).days, "passed": nb < today}
        ar_dates = [f["ar_as_of"] for f in mine if f["ar_as_of"]]
        ar_as_of = max(ar_dates) if ar_dates else None
        ladder.append({
            "bucket": b, "category": cat, "property": text(r.get("Property")),
            "unit": unit_text(r.get("Unit")), "tenant": tenant_of(r),
            "tenant_name": text(r.get("Tenant Name")), "sf": num(r.get("Sq Ft")),
            "monthly_rent": num(r.get("Monthly Rent")), "annual_rent": num(r.get("Annual Rent")),
            "in_place_psf": in_place_psf(r), "lease_start": text(r.get("Lease Start"))[:10],
            "lease_end": end.isoformat(), "days_to_end": (end - today).days,
            "status": text(r.get("Status")), "lease_type": text(r.get("Lease Type")),
            "notice_to_vacate": text(r.get("Notice to Vacate")) or None,
            "escalation_date": text(r.get("Escalation Date"))[:10] or None,
            "move_out": move_out.isoformat() if move_out else None,
            "escalation_past": esc is not None and esc < today,
            "term_years": round((today - start).days / 365.25, 2) if start and start <= today else None,
            "term_3y_plus": (start <= three_years_ago) if start else None,
            "option": opt,
            "ar_as_of": ar_as_of.isoformat() if ar_as_of else None,
            "ar_stale": (ar_as_of < ar_cutoff) if ar_as_of else None,
            "escalation_pct": num(r.get("Escalation %")),
            "rent_gap": rent_gap(r, rows, today) if cat == "RENEWAL" else None,
            "hubspot": hub[id(r)] if hub is not None else {"status": "NOT CHECKED"},
            "action": ACTIONS[b] if cat == "RENEWAL" else CATEGORY_ACTIONS[cat],
            "note": note,
        })
    ladder.sort(key=lambda x: (x["lease_end"], x["property"], x["unit"]))
    totals = {}
    for b in ("past end", "6", "9", "12", "18", "beyond 18"):
        rs = [x for x in ladder if x["bucket"] == b]
        ren = [x for x in rs if x["category"] == "RENEWAL"]
        totals[b] = {
            "renewals": len(ren), "renewal_sf": sum(x["sf"] or 0 for x in ren),
            "renewal_annual_rent": round(sum(x["annual_rent"] or 0 for x in ren), 2),
            "renewal_gap_per_year": round(sum(conservative_gap(x["rent_gap"]) for x in ren), 2),
            "vacating": sum(x["category"] == "VACATING" for x in rs),
            "mtm": sum(x["category"] == "MTM" for x in rs),
            "expired": sum(x["category"] == "EXPIRED" for x in rs),
            "no_deal": sum(x["hubspot"]["status"] in ("NO DEAL", "AMBIGUOUS", "RENEWED, DEAL OPEN")
                           for x in ren),
        }
    return {"today": today.isoformat(), "workbook_as_of": as_of.isoformat(),
            "hubspot_checked": deals is not None, "gap_label": GAP_LABEL,
            "unmatched_deals": hub["_unmatched"] if hub is not None else [],
            "hubspot_hygiene": hub["_hygiene"] if hub is not None else [],
            "unmatched_facts": [{"property": f["property"], "unit": f["unit"], "tenant": f["tenant"],
                                 "note": f["note"],
                                 "reason": ("duplicate unit: add tenant" if f["i"] in dup_facts
                                            else "tenant does not match roster Company" if f["i"] in name_miss
                                            else "no ladder row")}
                                for fs in facts_by_key.values() for f in fs if f["i"] not in used_facts],
            "options_passed": sum(1 for x in ladder if x["option"] and x["option"]["passed"]),
            "top_exposures": [{"tenant": x["tenant"], "property": x["property"], "unit": x["unit"],
                               "bucket": x["bucket"], "annual_rent": x["annual_rent"],
                               "hubspot": x["hubspot"]["status"]}
                              for x in sorted((x for x in ladder if x["category"] == "RENEWAL"),
                                              key=lambda x: -(x["annual_rent"] or 0))[:10]],
            "ladder": ladder, "totals": totals,
            "no_lease_end": rr.get("no_lease_end") or [], "unparseable": unparseable}


def conservative_gap(g):
    if not g:
        return 0.0
    if g.get("trend_down"):
        return g.get("gap_per_year_vs_newest") or 0.0
    return g.get("gap_per_year") or 0.0


def money(v):
    return "" if v is None else f"${v:,.0f}"


def markdown(res):
    out = [f"Renewal ladder, {res['today']} (workbook as of {res['workbook_as_of']}; "
           f"HubSpot {'checked' if res['hubspot_checked'] else 'NOT checked'})", "",
           "| Bucket | Renewals | SF | Annual rent | Gap/yr (proxy) | No deal | Vacating | MTM | Expired |",
           "|---|---|---|---|---|---|---|---|---|"]
    for b, t in res["totals"].items():
        out.append(f"| {b} | {t['renewals']} | {t['renewal_sf']:,.0f} | {money(t['renewal_annual_rent'])} | "
                   f"{money(t['renewal_gap_per_year'])} | {t['no_deal']} | {t['vacating']} | {t['mtm']} | {t['expired']} |")
    out += ["", "| Bucket | Category | Property | Unit | Tenant | Lease End | SF | Annual Rent | $/SF | "
                "Proxy $/SF (n) | Gap/yr | HubSpot | Action |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for x in res["ladder"]:
        g = x["rent_gap"] or {}
        proxy = (f"{g['adjusted_proxy_psf']:.2f} ({g['n']})" if g.get("adjusted_proxy_psf") is not None
                 else (f"no proxy (n={g['n']})" if g else ""))
        gap = money(g.get("gap_per_year")) if g else ""
        if g.get("trend_down"):
            gap += f" / TREND DOWN {money(g['gap_per_year_vs_newest'])}"
        h = x["hubspot"]
        hs = (h["stage"] + (" (stale)" if h["stale"] else "")) if h["status"] == "MATCHED" else h["status"]
        ip = "" if x["in_place_psf"] is None else f"{x['in_place_psf']:.2f}"
        out.append(f"| {x['bucket']} | {x['category']} | {x['property']} | {x['unit']} | {x['tenant']} | "
                   f"{x['lease_end']} | {x['sf'] or 0:,.0f} | {money(x['annual_rent'])} | {ip} | {proxy} | "
                   f"{gap} | {hs} | {x['action']} |")
    out += ["", f"Rent gap: {res['gap_label']}. Bucket gap totals use the newest-lease gap on TREND DOWN rows."]
    if res.get("hubspot_hygiene"):
        out.append("Open deals for terms already renewed: "
                   + "; ".join(f"{d['dealname']} (roster end {d['roster_lease_end']})" for d in res["hubspot_hygiene"]))
    if res.get("unmatched_deals"):
        out.append("Open renewal deals with no single roster row: "
                   + "; ".join(f"{d['dealname']} ({d['stage']}, {d['reason']})" for d in res["unmatched_deals"]))
    if res["no_lease_end"]:
        out.append(f"NO LEASE END: {res['no_lease_end']}")
    if res["unparseable"]:
        out.append(f"UNPARSEABLE LEASE END: {res['unparseable']}")
    return "\n".join(out)


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("rr")
    ap.add_argument("--deals")
    ap.add_argument("--facts")
    ap.add_argument("--today")
    ap.add_argument("--out")
    ap.add_argument("--md", action="store_true")
    a = ap.parse_args(argv)
    today = parse_date(a.today) if a.today else dt.date.today()
    if today is None:
        raise BadInput(f"--today {a.today!r} is not YYYY-MM-DD")
    try:
        with open(a.rr, encoding="utf-8") as f:
            rr = json.load(f)
    except (OSError, ValueError) as e:
        raise BadInput(f"rent-roll JSON unreadable: {e}")
    deals = load_deals(a.deals) if a.deals else None
    facts = load_facts(a.facts) if a.facts else None
    res = build(rr, deals, today, facts)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    if a.md:
        print(markdown(res))
    print("RESULT_JSON=" + json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    try:
        sys.exit(main(sys.argv[1:]))
    except BadInput as e:
        print(f"BAD INPUT: {e}")
        sys.exit(2)
    except SystemExit:
        raise
    except Exception as e:  # any crash is bad input, never a silent partial ladder
        print(f"BAD INPUT: unexpected {type(e).__name__}: {e}")
        sys.exit(2)
