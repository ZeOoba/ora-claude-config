"""Deterministic scoring half of the research-citation-verifier agent (2026-12-02).

The agent reads a research output (market brief, market-monitor report, the daily brief's
market and regulatory sections, a deal-recon brief, COMPS output, an IC memo's market
section), lists every factual claim, fetches the source each one cites and records what
that page says. This script assigns every verdict, so no model decides one: it classifies
each source, compares numbers, checks dates and freshness, and applies ORA's sourcing rule
(primary sources with name and date; aggregators last resort; vendor reports directional
only; internal ORA files never sufficient on their own).

What it can and cannot guarantee: every number, precision and sign the agent records must
appear as written in the claim text (report side) or the quote (page side), and nothing
the agent supplies can raise a verdict above what those records support. It cannot detect
a quote the agent invented; that is what the agent's read-only, independent setup and a
human spot-check of the quotes are for.

USAGE:  python maintenance/citation-verify-score.py <claims.json>

claims.json:
  {"report": "<path or title>", "as_of": "YYYY-MM-DD (the report's date, not in the future)",
   "claims": [{
     "id": "C1", "text": "<the claim as the report states it, numbers as written>",
     "location": "<section/row>",
     "kind": "statistic | event | rule",
         statistic = ONE number (vacancy, rent, absorption, a cap rate, a rate, employment,
                     a listing count); needs a PRIMARY source (government, or the issuing
                     firm's own publication), a value and a data period.
         event     = a news item (a sale, a lease, a plant announcement); press is enough.
         rule      = a law, bill, regulation or tax rule; needs a government source.
     "frequency": "daily | weekly | snapshot | monthly | quarterly | annual | none"
         how often the underlying series is published (sets the staleness limit); snapshot
         = a point-in-time count such as active listings. A statistic may not use none, and
         annual needs "frequency_reason" quoting the publisher's cycle.
     "role": "current | prior_period"   (optional; prior_period = a comparison figure such
         as "Q1 2026: 4.0%"; needs "compares_to": the id of a current, cited statistic at the
         same location, same unit, later period, which itself scores VERIFIED, DISCLOSED or
         STALE. It is checked against its own period and never marked STALE)
     "stated": {"value": <number>, "value_high": <number, for a range "3.90-5.00">,
                "op": "= | > | >= | < | <="  (for a bound such as "flex >$10/SF"; not with
                                              a range),
                "unit": "pct|usd|usd_psf|sf|count|x|number",
                "rounded_to": <the precision the report writes the number at>,
                "period_end": "YYYY-MM-DD or null"}
         value, unit and rounded_to are required for a statistic; value (and value_high) must
         appear in "text" written at exactly that precision (4.6% -> 0.046 at 0.001; $6.95 ->
         6.95 at 0.01; 1.1M SF -> 1100000 at 100000). A null period_end means the report
         gives no date.
     "cited_url": "<http(s) url the report cites, file:/// for an internal ORA file, or null>",
     "cited_name": "<source the report names, or null>",
     "fetch": {"url": "<page actually checked: on the same site as cited_url; null only for
                       not_located>",
               "status": "ok | blocked | paywalled | not_found | superseded | not_located |
                          error"   (superseded = the edition was replaced by a later one;
                                    not_located = the named publication could not be found),
               "support": "supports | contradicts | absent"   (required when status is ok),
               "quote": "<= 30 words from the page"           (required unless absent),
               "found_value": <number; required when it supports a statistic; must appear in
                               the quote at found_rounded_to precision and with its sign>,
               "found_value_high": <number; required when it supports a range>,
               "found_rounded_to": <precision the page writes the number at>,
               "found_period_end": "YYYY-MM-DD, optional", "page_date": "YYYY-MM-DD, optional"},
     "primary_trace": <optional, same shape as fetch: a PRIMARY page the agent located behind
                       the cite>,
     "class_override": {"class": <class>, "reason": "<why>"}   (optional; allowed ONLY when
                       the source is unclassified),
     "disclosure_tag": "<optional: the report's own tag admitting a weak source, written
                       [SPECULATIVE ...], [EST ...] or [DIRECTIONAL ...], naming the source's
                       class or host (e.g. [SPECULATIVE — aggregator/Crexi]); must appear
                       verbatim in text. Never accepted for an internal source, or for a
                       vendor statistic>",
     "newer_print": {"period_end": "YYYY-MM-DD", "url": "<url>"}   (optional)}]}

NUMBERS AS WRITTEN: a number token's value and precision come from how it is written:
  decimals, then a suffix (% or percent x0.01, bps x0.0001, K x1e3, M/MM/million/msf x1e6,
  B x1e9), and its sign (a leading minus or dash, $-, or a closing accounting parenthesis).
  Dates, quarter labels (Q2, 2Q26, '26) and bare 4-digit years are not numbers; a number
  followed by a comma and a non-3-digit group (4,6) is ambiguous and ignored. A usd or
  usd_psf figure must be written with $; a token written with $ is never a percentage. For
  a pct claim a bare token may also be read as a percentage (a table cell under a % header).
  A quote that names a quarter (Q2 2026, 2Q26) fixes the page's period to that quarter.

SOURCE CLASSES, weakest wins:
  primary_gov    *.gov, *.mil, FRED and Fed banks
  primary_issuer the publishing firm's own research (CBRE, C&W, JLL, Colliers, Newmark,
                 CoStar research, DOI-registered publications, ...). Press-release wires
                 and operators are NOT listed: override with a reason naming the issuer.
  press          trade and general press (Business Journals, GlobeSt, CoStar articles, ...)
  unclassified   anything else; never primary unless overridden with a reason
  self_published user-hosted pages (GitHub, Google Docs, Medium, Substack, ...): never
                 overridable, accepted for nothing
  internal       ORA's own files and workspaces (file:///, SharePoint, OneDrive, Notion,
                 HubSpot, oxfordra.net) and cites named for them; accepted for nothing
  aggregator     listing portals and data aggregators (LoopNet, Crexi, Statista, ...)
  vendor         self-interested "state of the market" content (directional only)
  The cite_url's class, the checked page's class (same site), and the class the cited
  name implies (internal or a weak source by name) are combined, weakest wins. A name-only
  cite reaches the checked page's own class only when the name contains that site's name
  ("Cushman & Wakefield" -> cushmanwakefield.com); otherwise it is at best unclassified.

DATES: a statistic must carry a data period in the report (else UNDATED) and on the page
  (found_period_end, else page_date; neither = UNDATED). A page period different from the
  report's, a page published before the stated period ended, or any date after as_of is
  MISDATED. Dates are strictly YYYY-MM-DD. Staleness: age = as_of - data date; limits
  daily 5, weekly 14, snapshot 30, monthly 75, quarterly 200, annual 550 days. A newer_print later than the data date, or a
  cited edition marked superseded, is STALE too, even when the cited page could not be read.

PRIMARY TRACE: when the cite is readable, a trace that contradicts it, or disagrees on the
  number or the period, decides MISMATCH / MISDATED. When the cite is unreadable, a trace
  on the cited site stands in for it; a trace on another site leaves a primary cite
  UNVERIFIABLE and a non-primary cite WEAK_SOURCE (re-cite the primary).

VERDICTS (one per claim, in this precedence):
  UNCITED        no cited_url and no cited_name
  MISMATCH       contradicted, a number outside the report's rounding or the wrong side of
                 a bound (judged at the edge of the page's rounding), the report more
                 precise than the source, or a primary trace that disagrees
  NOT_IN_SOURCE  the cited page was read and does not contain the claim
  MISDATED       the dates do not agree (see DATES)
  UNDATED        a statistic with no data period in the report or on the page
  WEAK_SOURCE    supported, but the cite is below the class the claim kind needs
  STALE          supported, but older than the frequency limit or superseded
  UNVERIFIABLE   the cited page could not be read; NOT a defect, but not clean
  DISCLOSED      a weak source the report itself tags (disclosure_tag); NOT a defect
  VERIFIED       supported by an adequate, current, dated source

EXIT: 0 = no defect | 1 = at least one defect (anything but VERIFIED, DISCLOSED,
  UNVERIFIABLE) | 2 = bad input or any crash (stdout says BAD INPUT: <reason>, and nothing
  else is printed).
  Exit 0 is NOT "clean": summary.clean is true only when there is at least one claim and
  every claim is VERIFIED or DISCLOSED.
  Stdout: a markdown table (defects first), then a RESULT_JSON= line.
Stdlib only. Read-only: reads claims.json, writes nothing.
"""
import datetime as dt
import json
import math
import re
import sys
from urllib.parse import urlparse

KINDS = ("statistic", "event", "rule")
FREQ_MAX_AGE = {"daily": 5, "weekly": 14, "snapshot": 30, "monthly": 75, "quarterly": 200,
                "annual": 550, "none": None}
UNITS = ("pct", "usd", "usd_psf", "sf", "count", "x", "number")
STATUSES = ("ok", "blocked", "paywalled", "not_found", "superseded", "not_located", "error")
SUPPORTS = ("supports", "contradicts", "absent")
OPS = ("=", ">", ">=", "<", "<=")
ROLES = ("current", "prior_period")
RANK = {"primary_gov": 0, "primary_issuer": 1, "press": 2, "unclassified": 3,
        "self_published": 4, "internal": 5, "aggregator": 6, "vendor": 7}
CLASSES = tuple(RANK)
PRIMARY = ("primary_gov", "primary_issuer")
ACCEPTS = {"statistic": PRIMARY, "event": PRIMARY + ("press",), "rule": ("primary_gov",)}
MAX_QUOTE_WORDS = 30
TAG_RE = re.compile(r"^\[(SPECULATIVE|EST|DIRECTIONAL)\b[^\]]*\]$", re.I)
LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
INTERNAL_NAME_RE = re.compile(r"\b(ora|oxford|master workbook|workbook|notion|sharepoint|"
                              r"hubspot|sourcing pass|acquisition-underwriting|"
                              r"market-monitor)\b", re.I)
DATE_RE = re.compile(r"(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}/\d{1,2}/\d{2,4}|\b[1-4][QH]\s?'?\d{2,4}\b|"
                     r"\b[QH][1-4]\b|'\d{2}\b)", re.I)
QLABEL_RE = re.compile(r"\b(?:Q([1-4])\s?(20\d\d)|([1-4])Q\s?'?(\d{2}|20\d\d))\b", re.I)
ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MINUS = "-\u2212\u2013\u2012\uff0d"
MULTI_SUFFIX = ("co.uk", "com.au", "co.nz", "com.br", "co.jp", "github.io", "netlify.app",
                "vercel.app", "blogspot.com", "herokuapp.com", "pages.dev", "web.app",
                "wordpress.com", "substack.com", "medium.com", "sites.google.com")

HOSTS = {
    "primary_gov": ("stlouisfed.org", "newyorkfed.org"),
    "primary_issuer": (
        "cbre.com", "cbre.us", "cushmanwakefield.com", "jll.com", "colliers.com", "nmrk.com",
        "avisonyoung.com", "avisonyoung.us", "leeassociates.com", "naiglobal.com",
        "marcusmillichap.com", "costar.com", "naiop.org", "doi.org"),
    "press": (
        "bizjournals.com", "globest.com", "reuters.com", "wsj.com", "bloomberg.com",
        "connectcre.com", "rebusinessonline.com", "commercialobserver.com", "cpexecutive.com",
        "bisnow.com", "therealdeal.com", "apnews.com", "nytimes.com", "cnbc.com",
        "supplychaindive.com", "constructiondive.com", "freightwaves.com", "rejournals.com"),
    "self_published": (
        "github.com", "github.io", "gitlab.com", "docs.google.com", "drive.google.com",
        "sites.google.com", "medium.com", "substack.com", "wordpress.com", "blogspot.com",
        "netlify.app", "vercel.app", "pages.dev", "web.app", "linkedin.com", "x.com",
        "twitter.com", "facebook.com", "reddit.com"),
    "internal": (
        "sharepoint.com", "onedrive.live.com", "1drv.ms", "notion.so", "notion.site",
        "notion.com", "hubspot.com", "oxfordra.net"),
    "aggregator": (
        "loopnet.com", "crexi.com", "commercialcafe.com", "commercialedge.com", "statista.com",
        "wikipedia.org", "tradingeconomics.com", "macrotrends.net", "propertyshark.com",
        "matthews.com", "ycharts.com", "cityfeet.com", "showcase.com", "reonomy.com"),
    "vendor": ("warespace.com",),
}
SUFFIX_RE = re.compile(r"\s?(%|percent\b|bps\b|bp\b|basis points\b|thousand\b|million\b|"
                       r"billion\b|msf\b|MSF\b|MM\b|K\b|k\b|M\b|B\b)")
SCALE = {"%": 0.01, "percent": 0.01, "bps": 1e-4, "bp": 1e-4, "basis points": 1e-4,
         "thousand": 1e3, "k": 1e3, "million": 1e6, "msf": 1e6, "mm": 1e6, "m": 1e6,
         "billion": 1e9, "b": 1e9}


class BadInput(Exception):
    pass


# ---------- hosts and classes ----------

def host_of(url):
    return (urlparse(url).hostname or "").lower().rstrip(".")


def classify(url):
    p = urlparse(url)
    if p.scheme == "file":
        return "internal"
    h = (p.hostname or "").lower().rstrip(".")
    if h.endswith(".gov") or h.endswith(".mil"):
        return "primary_gov"
    for cls, domains in HOSTS.items():
        for d in domains:
            if h == d or h.endswith("." + d):
                if d == "costar.com" and p.path.lower().startswith("/article"):
                    return "press"
                return cls
    return "unclassified"


def site(url):
    if urlparse(url).scheme == "file":
        return url
    h = host_of(url)
    labels = h.split(".")
    for suf in MULTI_SUFFIX:
        if h == suf or h.endswith("." + suf):
            return ".".join(labels[-(suf.count(".") + 2):])
    return ".".join(labels[-2:])


def site_stem(url):
    return site(url).split(".")[0]


def word_in(word, s):
    return bool(word) and re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(word.lower()),
                                    s.lower()) is not None


def norm(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def name_class(name, fetch_url):
    """The class a name-only cite carries; (class, anchored to fetch_url)."""
    by_name = name_weak_class(name)
    fetch_cls = classify(fetch_url) if fetch_url else None
    anchored = bool(fetch_url) and urlparse(fetch_url).scheme != "file" and \
        len(site_stem(fetch_url)) >= 3 and site_stem(fetch_url) in norm(name)
    floor = None if anchored else "unclassified"
    return weaker(by_name, fetch_cls, floor), anchored


def name_weak_class(name):
    """internal or a weak class implied by a source name, else None."""
    if not name:
        return None
    if INTERNAL_NAME_RE.search(name):
        return "internal"
    n = norm(name)
    weak = None
    for cls in ("press", "self_published", "aggregator", "vendor"):
        for d in HOSTS[cls]:
            stem = d.split(".")[0]
            if len(stem) >= 4 and stem in n and (weak is None or RANK[cls] > RANK[weak]):
                weak = cls
    return weak


def weaker(*classes):
    cs = [c for c in classes if c]
    return max(cs, key=lambda c: RANK[c]) if cs else "unclassified"


def check_url(u, what):
    if not isinstance(u, str) or not u.strip():
        raise BadInput("%s must be a url string" % what)
    p = urlparse(u.strip())
    if p.scheme == "file":
        if not p.path:
            raise BadInput("%s has no path: %r" % (what, u))
        return
    if p.scheme not in ("http", "https"):
        raise BadInput("%s must be http(s) or file: %r" % (what, u))
    if "\\" in p.netloc or "@" in p.netloc or "%" in p.netloc or not p.hostname:
        raise BadInput("%s has an unusable host: %r" % (what, u))
    labels = p.hostname.lower().rstrip(".").split(".")
    if len(labels) < 2 or not all(LABEL_RE.match(x) for x in labels):
        raise BadInput("%s has an unusable host: %r" % (what, u))


# ---------- numbers as written ----------

def tokens(s):
    """(value, step) for every number written in s."""
    out = []
    last = None
    s = DATE_RE.sub(lambda m: " " * len(m.group()), s)
    for m in re.finditer(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", s):
        i = m.start()
        prev = s[i - 1] if i else ""
        if prev.isalpha() or prev in ".,_'":
            continue
        if re.match(r",\d", s[m.end():m.end() + 2]):
            continue
        raw = m.group()
        digits, _, dec = raw.replace(",", "").partition(".")
        sm = SUFFIX_RE.match(s, m.end())
        suf = sm.group(1).lower() if sm else ""
        if not dec and not suf and "," not in raw and re.fullmatch(r"(19|20)\d\d", digits):
            continue
        j = i - 1
        neg = False
        dollar = False
        if j >= 0 and s[j] in MINUS and j > 0 and s[j - 1] == "$":
            neg, dollar = True, True
            j -= 2
        elif j >= 0 and s[j] == "$":
            dollar = True
            j -= 1
        if j >= 0 and s[j] in MINUS and not (j > 0 and (s[j - 1].isdigit() or s[j - 1] in "%$")):
            neg = True
        if j >= 0 and s[j] == " " and j > 0 and s[j - 1] in MINUS and \
                not (j > 1 and (s[j - 2].isdigit() or s[j - 2] in "%$")):
            neg = True
        end = sm.end() if sm else m.end()
        if j >= 0 and s[j] == "(" and end < len(s) and s[end] == ")":
            neg = True
        # The upper end of a dollar range ("$3.90-5.00", "$3.90 to 5.00") is in dollars too.
        if not dollar and last and last[1] and \
                re.fullmatch(r"\s*(?:[-–‒−]|to)\s*", s[last[0]:i]):
            dollar = True
        scale = SCALE.get(suf, 1.0)
        val = float(digits + ("." + dec if dec else "")) * scale
        step = 10.0 ** -len(dec) * scale
        out.append(((-val if neg else val), step, bool(suf), dollar))
        last = (end, dollar)
    return out


def written(s, value, step, unit):
    for v, st, has_suf, dollar in tokens(s):
        if unit in ("usd", "usd_psf") and not dollar:
            continue
        if unit == "pct" and dollar:
            continue
        cands = [(v, st)]
        if unit == "pct" and not has_suf:
            cands.append((v * 0.01, st * 0.01))
        for cv, cs in cands:
            if math.isclose(cv, value, rel_tol=1e-9, abs_tol=1e-12) and \
                    math.isclose(cs, step, rel_tol=1e-6):
                return True
    return False


# ---------- validation ----------

def quote_period(q):
    """The quarter-end a quote names (Q2 2026, 2Q26), if exactly one is named."""
    ends = set()
    for m in QLABEL_RE.finditer(q or ""):
        qn = int(m.group(1) or m.group(3))
        yr = m.group(2) or m.group(4)
        yr = int(yr) if len(yr) == 4 else 2000 + int(yr)
        month = qn * 3
        day = 31 if month in (3, 12) else 30
        ends.add(dt.date(yr, month, day))
    return ends.pop() if len(ends) == 1 else None


def date(s, what, required=False):
    if s is None:
        if required:
            raise BadInput("%s is required" % what)
        return None
    if not isinstance(s, str) or not ISO_RE.match(s):
        raise BadInput("%s is not YYYY-MM-DD: %r" % (what, s))
    try:
        return dt.date.fromisoformat(s)
    except (TypeError, ValueError):
        raise BadInput("%s is not YYYY-MM-DD: %r" % (what, s))


def num(v, what, required=False):
    if v is None:
        if required:
            raise BadInput("%s is required" % what)
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise BadInput("%s is not a number: %r" % (what, v))
    return float(v)


def text(v, what, required=False):
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise BadInput("%s is required" % what)
        return None
    if not isinstance(v, str):
        raise BadInput("%s must be a string" % what)
    return v.strip()


def check_page(f, cid, label, stat):
    if not isinstance(f, dict):
        raise BadInput("%s: %s must be an object" % (cid, label))
    st = f.get("status")
    if st not in STATUSES:
        raise BadInput("%s: %s.status must be one of %s" % (cid, label, "|".join(STATUSES)))
    if st == "not_located" and f.get("url") is None and label == "fetch":
        pass
    else:
        check_url(f.get("url"), "%s %s.url" % (cid, label))
    date(f.get("found_period_end"), "%s %s.found_period_end" % (cid, label))
    date(f.get("page_date"), "%s %s.page_date" % (cid, label))
    fv = num(f.get("found_value"), "%s %s.found_value" % (cid, label))
    fvh = num(f.get("found_value_high"), "%s %s.found_value_high" % (cid, label))
    fr = num(f.get("found_rounded_to"), "%s %s.found_rounded_to" % (cid, label),
             required=fv is not None)
    if fr is not None and fr <= 0:
        raise BadInput("%s: %s.found_rounded_to must be positive" % (cid, label))
    if st != "ok":
        return
    sup = f.get("support")
    if sup not in SUPPORTS:
        raise BadInput("%s: %s.support must be one of %s when status is ok"
                       % (cid, label, "|".join(SUPPORTS)))
    if sup != "absent":
        q = text(f.get("quote"), "%s %s.quote" % (cid, label), required=True)
        if len(q.split()) > MAX_QUOTE_WORDS:
            raise BadInput("%s: %s.quote is over %d words" % (cid, label, MAX_QUOTE_WORDS))
    if sup == "supports" and stat:
        if fv is None:
            raise BadInput("%s: %s supports a statistic but has no found_value; transcribe the "
                           "page's number (never null the report's)" % (cid, label))
        if not written(f["quote"], fv, fr, stat["unit"]):
            raise BadInput("%s: %s.quote does not contain found_value %r written at %r"
                           % (cid, label, fv, fr))
        if stat.get("value_high") is not None:
            if fvh is None:
                raise BadInput("%s: %s supports a range but has no found_value_high"
                               % (cid, label))
            if fvh < fv:
                raise BadInput("%s: %s.found_value_high is below found_value" % (cid, label))
            if not written(f["quote"], fvh, fr, stat["unit"]):
                raise BadInput("%s: %s.quote does not contain found_value_high %r written at %r"
                               % (cid, label, fvh, fr))


def validate(doc):
    if not isinstance(doc, dict):
        raise BadInput("top level must be an object")
    as_of = date(doc.get("as_of"), "as_of", required=True)
    if as_of > dt.date.today():
        raise BadInput("as_of %s is in the future" % as_of)
    claims = doc.get("claims")
    if not isinstance(claims, list):
        raise BadInput("claims must be a list")
    by_id = {}
    for c in claims:
        if not isinstance(c, dict) or not c.get("id"):
            raise BadInput("every claim needs an id")
        cid = str(c["id"])
        if cid in by_id:
            raise BadInput("duplicate claim id %s" % cid)
        by_id[cid] = c
    for c in claims:
        cid = str(c["id"])
        for holder, key in ((c, "cited_url"), (c.get("fetch"), "url"),
                            (c.get("primary_trace"), "url"), (c.get("newer_print"), "url")):
            if isinstance(holder, dict) and isinstance(holder.get(key), str):
                holder[key] = holder[key].strip()
        kind = c.get("kind")
        if kind not in KINDS:
            raise BadInput("%s: kind must be one of %s" % (cid, "|".join(KINDS)))
        freq = c.get("frequency")
        if freq not in FREQ_MAX_AGE:
            raise BadInput("%s: frequency must be one of %s" % (cid, "|".join(FREQ_MAX_AGE)))
        claim_text = text(c.get("text"), cid + " text", required=True)
        stated = c.get("stated")
        if stated is None:
            stated = {}
        if not isinstance(stated, dict):
            raise BadInput("%s: stated must be an object" % cid)
        for k in ("value", "value_high", "rounded_to"):
            num(stated.get(k), "%s stated.%s" % (cid, k))
        if stated.get("op", "=") not in OPS:
            raise BadInput("%s: stated.op must be one of %s" % (cid, " ".join(OPS)))
        if stated.get("unit") is not None and stated["unit"] not in UNITS:
            raise BadInput("%s: stated.unit must be one of %s" % (cid, "|".join(UNITS)))
        stat = None
        if kind == "statistic":
            if freq == "none":
                raise BadInput("%s: a statistic needs a publication frequency, not none" % cid)
            if freq == "annual":
                text(c.get("frequency_reason"), cid + " frequency_reason (annual)",
                     required=True)
            sv = num(stated.get("value"), cid + " stated.value", required=True)
            if stated.get("unit") is None:
                raise BadInput("%s: stated.unit is required for a statistic" % cid)
            sr = num(stated.get("rounded_to"), cid + " stated.rounded_to", required=True)
            if sr <= 0:
                raise BadInput("%s: stated.rounded_to must be positive" % cid)
            if not written(claim_text, sv, sr, stated["unit"]):
                raise BadInput("%s: text does not contain stated.value %r written at %r"
                               % (cid, sv, sr))
            svh = num(stated.get("value_high"), cid + " stated.value_high")
            if svh is not None:
                if svh < sv:
                    raise BadInput("%s: stated.value_high is below stated.value" % cid)
                if stated.get("op", "=") != "=":
                    raise BadInput("%s: a range cannot also carry an op" % cid)
                if not written(claim_text, svh, sr, stated["unit"]):
                    raise BadInput("%s: text does not contain stated.value_high %r written at %r"
                                   % (cid, svh, sr))
            stat = stated
        spe = date(stated.get("period_end"), cid + " stated.period_end")
        role = c.get("role", "current")
        if role not in ROLES:
            raise BadInput("%s: role must be one of %s" % (cid, "|".join(ROLES)))
        if role == "prior_period":
            if kind != "statistic":
                raise BadInput("%s: role prior_period applies to statistics only" % cid)
            ref = by_id.get(str(c.get("compares_to")))
            if ref is None or ref is c:
                raise BadInput("%s: prior_period needs compares_to naming another claim" % cid)
            rst = ref.get("stated") or {}
            if ref.get("kind") != "statistic" or ref.get("role", "current") != "current" \
                    or rst.get("unit") != stated.get("unit") \
                    or str(ref.get("location", "")).strip() != str(c.get("location", "")).strip() \
                    or not str(c.get("location", "")).strip():
                raise BadInput("%s: compares_to must be a current statistic at the same location "
                               "in the same unit" % cid)
            rpe = date(rst.get("period_end"), cid + " compares_to period_end")
            if spe is None or rpe is None or not rpe > spe:
                raise BadInput("%s: a prior_period figure needs a period earlier than the "
                               "claim it compares to" % cid)
        if c.get("cited_url") is not None:
            check_url(c["cited_url"], cid + " cited_url")
        name = text(c.get("cited_name"), cid + " cited_name")
        if c.get("cited_url") or name:
            f = c.get("fetch")
            check_page(f, cid, "fetch", stat)
            if c.get("cited_url") and f.get("url") and \
                    site(f["url"]) != site(c["cited_url"]):
                raise BadInput("%s: fetch.url %s is not on the cited site %s; a moved page is "
                               "a primary_trace, not the fetch" % (cid, f["url"], c["cited_url"]))
        tr = c.get("primary_trace")
        if tr is not None:
            check_page(tr, cid, "primary_trace", stat)
            if classify(tr["url"]) not in PRIMARY:
                raise BadInput("%s: primary_trace %s is %s, not a primary source"
                               % (cid, tr["url"], classify(tr["url"])))
        ov = c.get("class_override")
        if ov is not None:
            if not isinstance(ov, dict) or ov.get("class") not in CLASSES:
                raise BadInput("%s: class_override.class must be one of %s"
                               % (cid, "|".join(CLASSES)))
            text(ov.get("reason"), cid + " class_override.reason", required=True)
        tag = c.get("disclosure_tag")
        if tag is not None:
            tag = text(tag, cid + " disclosure_tag", required=True)
            if not TAG_RE.match(tag):
                raise BadInput("%s: disclosure_tag must be a [SPECULATIVE ...], [EST ...] or "
                               "[DIRECTIONAL ...] tag" % cid)
            if tag.lower() not in claim_text.lower():
                raise BadInput("%s: disclosure_tag must appear verbatim in text" % cid)
        if "max_age_days" in c:
            raise BadInput("%s: max_age_days is not supported; staleness follows frequency"
                           % cid)
        np_ = c.get("newer_print")
        if np_ is not None:
            if not isinstance(np_, dict):
                raise BadInput("%s: newer_print must be an object" % cid)
            date(np_.get("period_end"), cid + " newer_print.period_end", required=True)
            check_url(np_.get("url"), cid + " newer_print.url")
    return as_of, claims


# ---------- scoring ----------

def numbers(stated, page):
    """None when they agree, else the reason they do not."""
    sr = float(stated["rounded_to"])
    fr = float(page["found_rounded_to"])
    op = stated.get("op", "=")
    pairs = [(float(stated["value"]), float(page["found_value"]))]
    if stated.get("value_high") is not None:
        pairs.append((float(stated["value_high"]), float(page["found_value_high"])))
    if op == "=" and sr < fr * (1 - 1e-6):
        return "report writes %s at %s precision; the source shows only %s at %s" % (
            stated["value"], sr, page["found_value"], fr)
    tol = sr / 2 - 1e-12 * max(1.0, abs(pairs[0][0]))
    h = fr / 2
    for sv, fv in pairs:
        ok = {"=": abs(sv - fv) < sr / 2 - 1e-12 * max(1.0, abs(sv)) or math.isclose(sv, fv),
              ">": fv - h > sv, ">=": fv - h >= sv,
              "<": fv + h < sv, "<=": fv + h <= sv}[op]
        if not ok:
            return "report says %s %s; source shows %s (\"%s\")" % (op, sv, fv,
                                                                    page.get("quote"))
    return None


def supports(p):
    return p.get("support") == "supports"


def score(c, as_of):
    cid = str(c["id"])
    kind = c["kind"]
    stat = c.get("stated") if kind == "statistic" else None
    stated = c.get("stated") or {}
    role = c.get("role", "current")
    f = c.get("fetch") or {}
    cited_url = c.get("cited_url")
    name = text(c.get("cited_name"), "cited_name")
    trace = c.get("primary_trace")
    out = {"id": cid, "text": c.get("text", ""), "location": c.get("location", ""),
           "kind": kind, "cited": cited_url or name or "", "stated_value": stated.get("value"),
           "found_value": f.get("found_value"), "data_date": None, "age_days": None,
           "source_class": None, "verdict": None, "note": ""}
    notes = []

    def done(v, extra=None):
        if extra:
            notes.append(extra)
        out["verdict"] = v
        out["note"] = "; ".join(notes)
        return out

    if not cited_url and not name:
        return done("UNCITED", "the report gives no source")

    if cited_url:
        cls = weaker(classify(cited_url), classify(f["url"]) if f.get("url") else None,
                     name_weak_class(name))
        anchor = cited_url
    else:
        cls, anchored = name_class(name, f.get("url"))
        anchor = f.get("url") if anchored else None
    ov = c.get("class_override")
    if ov:
        if cls != "unclassified":
            raise BadInput("%s: class_override is only for unclassified sources; this one is %s"
                           % (cid, cls))
        cls = ov["class"]
        notes.append("class override to %s: %s" % (cls, ov["reason"].strip()))
    out["source_class"] = cls
    acceptable = cls in ACCEPTS[kind]
    superseded = f.get("status") == "superseded" and stat is not None and role == "current"

    trace_ok = bool(trace) and trace.get("status") == "ok"
    spe = date(stated.get("period_end"), "period_end")

    # Choose the page that decides the claim.
    if f.get("status") == "ok":
        basis = f
    elif trace_ok and anchor and site(trace["url"]) == site(anchor):
        basis = trace
        out["found_value"] = trace.get("found_value")
        notes.append("cited page %s; judged on the cited site's %s" % (f.get("status"),
                                                                      trace["url"]))
    elif trace_ok and trace.get("support") == "contradicts":
        return done("MISMATCH", "primary %s contradicts: \"%s\"" % (trace["url"],
                                                                     trace.get("quote")))
    elif trace_ok and stat and supports(trace) and numbers(stat, trace):
        return done("MISMATCH", "primary %s: %s" % (trace["url"], numbers(stat, trace)))
    elif trace_ok and not acceptable and supports(trace):
        return done("WEAK_SOURCE", "%s cite (%s) for a %s; primary found at %s, re-cite"
                    % (cls, f.get("status"), kind, trace["url"]))
    else:
        extra = "cited page %s: %s" % (f.get("url") or cited_url or name, f.get("status"))
        if trace_ok and supports(trace):
            extra += "; a different primary (%s) supports it, re-cite" % trace["url"]
        if superseded:
            return done("STALE", extra + "; the cited edition has been superseded")
        np_ = c.get("newer_print")
        if np_ and role == "current":
            npd = date(np_["period_end"], "newer_print.period_end")
            if spe is None or npd > spe:
                return done("STALE", extra + "; a later period ending %s exists (%s)"
                            % (npd, np_["url"]))
        return done("UNVERIFIABLE", extra)

    sup = basis.get("support")
    if sup == "contradicts":
        return done("MISMATCH", "page contradicts: \"%s\"" % basis.get("quote"))
    if sup == "absent":
        extra = "not on %s" % basis.get("url")
        if trace_ok and basis is not trace and supports(trace):
            extra += "; supported at %s, re-cite" % trace["url"]
        return done("NOT_IN_SOURCE", extra)
    if stat:
        why = numbers(stat, basis)
        if why:
            return done("MISMATCH", why)
    if trace_ok and basis is not trace:
        if trace.get("support") == "contradicts":
            return done("MISMATCH", "primary %s contradicts: \"%s\"" % (trace["url"],
                                                                         trace.get("quote")))
        if supports(trace) and stat and numbers(stat, trace):
            return done("MISMATCH", "primary %s: %s" % (trace["url"], numbers(stat, trace)))

    # Dates.
    pages = [basis] + ([trace] if trace_ok and basis is not trace and supports(trace) else [])
    for p in pages:
        fpe = date(p.get("found_period_end"), "found_period_end")
        pd = date(p.get("page_date"), "page_date")
        qpe = quote_period(p.get("quote"))
        if qpe and fpe and qpe != fpe:
            return done("MISDATED", "%s quote names the quarter ending %s; found_period_end "
                        "says %s" % (p.get("url"), qpe, fpe))
        if qpe and not fpe:
            fpe = qpe
            p = dict(p, found_period_end=qpe.isoformat())
        if spe and fpe and fpe != spe:
            return done("MISDATED", "report says period ending %s; %s shows %s"
                        % (spe, p.get("url"), fpe))
        if spe and not fpe and pd and pd < spe:
            return done("MISDATED", "report says period ending %s; %s was published %s"
                        % (spe, p.get("url"), pd))
        for d_ in (fpe, pd):
            if d_ and d_ > as_of:
                return done("MISDATED", "%s carries %s, after the report date %s"
                            % (p.get("url"), d_, as_of))
    if spe and spe > as_of:
        return done("MISDATED", "report dates the data %s, after the report date %s"
                    % (spe, as_of))
    bfpe = date(basis.get("found_period_end"), "found_period_end") or \
        quote_period(basis.get("quote"))
    bpd = date(basis.get("page_date"), "page_date")
    if stat:
        if spe is None:
            return done("UNDATED", "the report gives no data period")
        if bfpe is None and bpd is None:
            return done("UNDATED", "the source shows no period or date")

    disclosed = False
    if not acceptable:
        tag = c.get("disclosure_tag")
        stem = site_stem(anchor) if anchor and urlparse(anchor).scheme != "file" else ""
        names_source = bool(tag) and (word_in(cls, tag) or (
            len(stem) >= 4 and word_in(stem, tag)))
        tag_ok = bool(tag) and names_source and cls != "internal" and not (
            cls == "vendor" and stat is not None)
        if tag_ok:
            disclosed = True
            notes.append("%s source, disclosed in the report as %s" % (cls, tag.strip()))
        else:
            if tag:
                notes.append("disclosure tag not accepted for a %s source" % cls)
            if trace_ok and basis is not trace and supports(trace):
                return done("WEAK_SOURCE", "%s cite for a %s; primary found at %s, re-cite"
                            % (cls, kind, trace["url"]))
            return done("WEAK_SOURCE", "%s cite for a %s; no primary located" % (cls, kind))

    data_date = bfpe or spe or bpd
    out["data_date"] = data_date.isoformat() if data_date else None
    if data_date:
        out["age_days"] = (as_of - data_date).days
    final = "DISCLOSED" if disclosed else "VERIFIED"
    if role == "prior_period":
        notes.append("prior-period comparison figure for %s; freshness not applied"
                     % c["compares_to"])
        return done(final)
    if superseded:
        return done("STALE", "the cited edition has been superseded")
    np_ = c.get("newer_print")
    if np_:
        npd = date(np_["period_end"], "newer_print.period_end")
        if data_date is None or npd > data_date:
            return done("STALE", "superseded by the period ending %s (%s)" % (npd, np_["url"]))
    limit = FREQ_MAX_AGE[c["frequency"]]
    if limit is not None and data_date is not None and out["age_days"] > limit:
        return done("STALE", "%d days old; limit %d for %s data"
                    % (out["age_days"], limit, c["frequency"]))
    return done(final)


ORDER = ("UNCITED", "MISMATCH", "NOT_IN_SOURCE", "MISDATED", "UNDATED", "WEAK_SOURCE",
         "STALE", "UNVERIFIABLE", "DISCLOSED", "VERIFIED")
NON_DEFECT = ("VERIFIED", "DISCLOSED", "UNVERIFIABLE")


def cell(v):
    return "" if v is None else str(v).replace("|", "/").replace("\n", " ")


def render(doc, as_of, results):
    results.sort(key=lambda r: ORDER.index(r["verdict"]))
    counts = {v: sum(1 for r in results if r["verdict"] == v) for v in ORDER}
    defects = sum(n for v, n in counts.items() if v not in NON_DEFECT)
    summary = {"total": len(results), "verified": counts["VERIFIED"],
               "disclosed": counts["DISCLOSED"], "unverifiable": counts["UNVERIFIABLE"],
               "defects": defects, "by_verdict": counts,
               "clean": bool(results)
               and counts["VERIFIED"] + counts["DISCLOSED"] == len(results)}
    lines = ["| ID | Verdict | Source class | Stated | Found | Data date | Age (d) | Location | Note |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        lines.append("| %s |" % " | ".join(cell(r[k]) for k in (
            "id", "verdict", "source_class", "stated_value", "found_value", "data_date",
            "age_days", "location", "note")))
    lines.append("RESULT_JSON=" + json.dumps(
        {"report": doc.get("report"), "as_of": as_of.isoformat(), "summary": summary,
         "claims": results}, ensure_ascii=False))
    text_out = "\n".join(lines) + "\n"
    text_out.encode("utf-8")  # fail here, before anything is printed
    return text_out, (1 if defects else 0)


def main(argv):
    if len(argv) != 2:
        return "BAD INPUT: usage: citation-verify-score.py <claims.json>\n", 2
    try:
        with open(argv[1], encoding="utf-8") as fh:
            doc = json.load(fh)
        as_of, claims = validate(doc)
        results = [score(c, as_of) for c in claims]
        verdicts = {r["id"]: r["verdict"] for r in results}
        for c, r in zip(claims, results):
            if c.get("role") == "prior_period" and \
                    verdicts[str(c["compares_to"])] not in ("VERIFIED", "DISCLOSED", "STALE"):
                raise BadInput("%s: compares_to %s scores %s; a prior-period figure needs a "
                               "supported current figure" % (c["id"], c["compares_to"],
                                                             verdicts[str(c["compares_to"])]))
        return render(doc, as_of, results)
    except (BadInput, OSError, ValueError) as e:
        return "BAD INPUT: %s\n" % str(e).replace("\r", " ").replace("\n", " "), 2


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    try:
        output, code = main(sys.argv)
    except Exception as e:  # any crash is exit 2, never a silent pass
        output, code = "BAD INPUT: crash: %s: %s\n" % (
            type(e).__name__, str(e).replace("\r", " ").replace("\n", " ")), 2
    try:
        sys.stdout.write(output)
    except Exception as e:
        sys.stdout.write("BAD INPUT: crash: %s\n" % type(e).__name__)
        code = 2
    sys.exit(code)
