#!/usr/bin/env python3
"""Pair e-sign request notices with their completion notices. Read-only.

Used by the scheduled task ora-signature-watch, so that pairing and business-day
counting are done by code, not by a model reading a list.

  esign-pending.py --mail FILE --today YYYY-MM-DD [--min-days 5]
      FILE: JSON list of {"subject", "sender", "received"} (extra keys are kept).
      Prints one JSON object: pending (at or over --min-days), young (under it),
      ended (expired, declined or canceled in the last 14 days without a signature),
      unclassified (e-sign mail whose subject matched no pattern), check_unclassified
      (subjects a person should open: unclassified ones that mention signing, and
      signing notices from an address not listed below), closed and ignored (counts;
      ignored = rows from an address not listed below).
  esign-pending.py --age DATE --today YYYY-MM-DD
      Prints the business days between two dates. DATE may be a full ISO timestamp
      from the mailbox (UTC), which is converted to an Eastern date first.

Exit 0 = nothing to report, 2 = a pending, ended or check_unclassified item, 1 = bad
input or arguments. Business days are Monday to Friday; holidays are not removed.
"""
import argparse
import datetime as dt
import json
import re
import sys

ESIGN_DOMAINS = ("adobesign.com", "echosign.com", "docusign.net", "docusign.com")
QUOTES = "\"'“”‘’"
# Order matters: closing patterns are tried before request patterns, because a DocuSign
# completion reads "Completed: Complete with Docusign: <title>".
COMPLETED = [
    r"^completed:\s*you['’]re copied on\s+(?P<t>.+)$",
    r"^completed:\s*(?P<t>.+)$",
]
SIGNED = [r"^you signed:\s*(?P<t>.+)$"]
ENDED = [
    r"^(?:voided|declined|canceled|cancelled|expired):\s*(?P<t>.+)$",
    r"^(?P<t>.+?)\s+(?:has been|was|has)\s+(?:canceled|cancelled|declined|voided|expired)\b.*$",
]
REMINDER = r"^reminder:\s*"
PREFIX = r"^(?:reminder:\s*)?(?:action required:\s*)?"
REQUEST = [
    PREFIX + r"signature requested(?: on\s+|:\s*)(?P<t>.+)$",
    PREFIX + r"(?:complete with docusign:|please docusign:?|please sign:)\s*(?P<t>.+)$",
]
COPIED = [r"^.+? has copied you on\s+(?P<t>.+)$"]


def norm(title):
    t = re.sub(r"\s+", " ", title).strip().rstrip(".").strip().strip(QUOTES).strip()
    return t.lower()


def classify(subject):
    s = re.sub(r"\s+", " ", subject or "").strip()
    for kind, pats in (("completed", COMPLETED), ("signed", SIGNED), ("ended", ENDED),
                       ("request", REQUEST), ("copied", COPIED)):
        for p in pats:
            m = re.match(p, s, re.I)
            if m:
                if kind in ("completed", "signed", "ended"):
                    # Closing notices can repeat the whole request subject.
                    inner = next(filter(None, (re.match(q, m.group("t"), re.I) for q in REQUEST)), None)
                    m = inner or m
                return kind, m.group("t").strip().rstrip(".").strip(QUOTES + " ")
    return "unclassified", s


def parse_when(value):
    w = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    return w if w.tzinfo else w.replace(tzinfo=dt.timezone.utc)


def et_date(when):
    try:
        from zoneinfo import ZoneInfo
        return when.astimezone(ZoneInfo("America/New_York")).date()
    except Exception:  # no tz database on this host: EST is within an hour of right
        return when.astimezone(dt.timezone(dt.timedelta(hours=-5))).date()


def business_days(start, end):
    """Weekdays after start, up to and including end."""
    n, d = 0, start
    while d < end:
        d += dt.timedelta(days=1)
        n += d.weekday() < 5
    return n


def is_esign(sender):
    if "@" not in (sender or ""):  # a display name would silently hide the message
        raise ValueError("sender %r is not an email address" % (sender,))
    dom = sender.lower().rsplit("@", 1)[-1].strip("> ")
    return any(dom == d or dom.endswith("." + d) for d in ESIGN_DOMAINS)


def pair(events):
    """Walk one title's notices in time order. Titles get reused, so each closing notice
    settles only the oldest request still open. Returns (open requests, unsigned endings, reused)."""
    hour = dt.timedelta(hours=1)
    waiting, ended, asked, settled = [], [], 0, 0
    signed_alone, last_completed = 0, None
    for when, kind, title, m in sorted(events, key=lambda e: e[0]):
        if kind in ("request", "copied"):
            if waiting and re.match(REMINDER, m["subject"].strip(), re.I):
                continue  # a reminder is not a new request
            if waiting and waiting[-1][1] != kind and when - waiting[-1][0] <= hour:
                if kind == "request":  # request and copy notice for one document
                    waiting[-1] = (waiting[-1][0], kind, title, m)
                continue
            waiting.append((when, kind, title, m))
            asked += 1
        elif kind == "ended":
            # signed_alone: we signed, but nobody has reported the document complete.
            if waiting or signed_alone or not settled:
                ended.append((when, title))
            waiting = waiting[1:]
        else:
            # One signing can send both "You signed" and, once everyone signs, "Completed".
            if kind == "completed" and signed_alone:
                signed_alone -= 1
                continue
            if kind == "signed" and last_completed and when - last_completed <= hour:
                last_completed = None
                continue
            if kind == "signed":
                signed_alone += 1
            else:
                last_completed = when
            settled += 1
            waiting = waiting[1:]
    return waiting, ended, asked > 1 and settled > 0


def analyze(mail, today, min_days):
    titles, unclassified, check, ignored = {}, set(), set(), 0
    for m in mail:
        esign = is_esign(m["sender"])
        kind, title = classify(m["subject"])
        if not esign:
            ignored += 1
            if kind != "unclassified":  # reads like an e-sign notice from an address not listed
                check.add(m["subject"])
        elif kind == "unclassified":
            unclassified.add(m["subject"])
            if re.search(r"sign|review|complete|expire", m["subject"], re.I):
                check.add(m["subject"])
        else:
            titles.setdefault(norm(title), []).append((parse_when(m["received"]), kind, title, m))
    pending, young, ended, closed = [], [], [], 0
    for events in titles.values():
        waiting, ends, reused = pair(events)
        for when, title in ends:
            if (today - et_date(when)).days <= 14:
                ended.append({"title": title, "ended": str(et_date(when))})
        closed += not waiting and not ends
        for when, kind, title, m in waiting:
            age = business_days(et_date(when), today)
            row = dict(m, title=title, waiting_on="us" if kind == "request" else "another signer",
                       requested=str(et_date(when)), business_days=age)
            if reused:
                row["check"] = "another document with this title was signed; this may be a different one"
            (pending if age >= min_days else young).append(row)
    pending.sort(key=lambda r: -r["business_days"])
    return {"pending": pending, "young": young, "ended": ended, "closed": closed,
            "ignored": ignored, "unclassified": sorted(unclassified),
            "check_unclassified": sorted(check)}


class Parser(argparse.ArgumentParser):
    def error(self, message):  # argparse exits 2, which callers read as "findings"
        print("ERROR: " + message, file=sys.stderr)
        sys.exit(1)


def main(argv=None):
    ap = Parser()
    ap.add_argument("--mail")
    ap.add_argument("--age")
    ap.add_argument("--today", required=True)
    ap.add_argument("--min-days", type=int, default=5)
    a = ap.parse_args(argv)
    try:
        today = dt.date.fromisoformat(a.today)
        if a.age:
            start = et_date(parse_when(a.age)) if "T" in a.age else dt.date.fromisoformat(a.age)
            print(business_days(start, today))
            return 0
        if not a.mail:
            raise ValueError("pass --mail or --age")
        with open(a.mail, encoding="utf-8-sig") as f:
            mail = json.load(f)
        if not isinstance(mail, list):
            raise ValueError("--mail must hold a JSON list")
        out = analyze(mail, today, a.min_days)
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as e:
        print("ERROR: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 1
    print(json.dumps(out, indent=1))
    return 2 if out["pending"] or out["ended"] or out["check_unclassified"] else 0


if __name__ == "__main__":
    sys.exit(main())
