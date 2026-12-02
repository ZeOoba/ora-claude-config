"""Deterministic comparison half of the report-tie-out-checker agent (2026-12-01).

The agent reads a portfolio/ops report, lists every figure it states, and maps each one
to a source in the Master Workbook extract (`workbook-ingest-extract.py --include-exports
--out extract.json`). This script does every comparison, so no model does arithmetic.

USAGE:  python maintenance/report-tieout-compare.py <claims.json> <extract.json>

claims.json:
  {"report": "<path or title>", "as_of": "YYYY-MM-DD (optional; required by calendar_drift)",
   "claims": [
     {"id": "C1", "label": "Portfolio value", "location": "p1, headline",
      "reported": 58700000, "unit": "usd", "rounded_to": 100000,
      "definition_note": "optional: why the report's definition may differ",
      "source": <source>}, ...]}
  unit: usd | pct (a fraction: 6.5% -> 0.065) | x (multiple) | years | count | sf
  rounded_to: optional; the precision the REPORT shows ($58.7M -> 100000). A figure ties
    when |canonical - reported| <= rounded_to / 2; 0 means exact. `reported` must be a
    multiple of it, and for pct it is a fraction no larger than 0.01 (31.2% -> 0.001), so a
    mistyped value cannot widen the band. Without it the unit default applies:
    usd 1.00, pct 0.0005 (0.05 points), x 0.005, years 0.05, count 0, sf 0.5.
  source (one of):
    {"path": "portfolio.value"}                   dotted path into extract.json
    {"sum":   {"table": T, "column": C, "where": {col: value | [values]}}}
    {"count": {"table": T, "where": {...}}}
    {"ratio": [<source>, <source>]}               numerator / denominator
    null                                          the figure has no workbook source
  Tables are extract.json's "exports" keys (PropertyNOI, RentRoll, MasterRentRoll, Loans,
  Loans_Internal, CashBalanceSummary, InsuranceRenewals). `where` matches trimmed,
  case-insensitive text; a list matches any of its values.

  A `where` never matches a row that lacks the column or holds an empty cell there.
  calendar_drift: true (only on rent_roll.walt_in_force_years, which the extractor measures
    from the run date) widens the band UPWARD by the years elapsed since the top-level
    as_of, computed here. A report figure above today's value by no more than that is
    TIMING; one below it is OFF (time only lowers WALT). as_of must be in the past and no
    more than 366 days old.
  If the extract carries a non-empty error_cells list, every path claim is UNTRACEABLE: the
  extractor's totals read an error cell as 0.

VERDICTS:  TIES | TIMING | OFF (canonical, difference, relative) | UNTRACEABLE (no source, a path
  that does not exist, an unknown table/column, a sum or count over ZERO matching rows,
  a spreadsheet error cell such as #REF! in a summed column, or a zero/untraceable ratio
  denominator). An empty match is never reported as 0. Other non-numeric cells are
  skipped and counted (non_numeric_skipped), including through a ratio.

EXIT: 0 = no OFF | 1 = at least one OFF | 2 = bad input or any crash.
  Exit 0 is NOT "everything ties": UNTRACEABLE figures, or an empty claims list, also
  give 0. Read `summary` before calling a report clean.
  Stdout: a markdown table, then a RESULT_JSON= line.
Stdlib only. Read-only.
"""
import json
import math
import sys

UNITS = {"usd": 1.0, "pct": 0.0005, "x": 0.005, "years": 0.05, "count": 0.0, "sf": 0.5}
SOURCE_KINDS = ("path", "sum", "count", "ratio")
EPS = 1e-9
MAX_DRIFT_DAYS = 366
# The only figure the extractor measures from the run date (as of 2026-12-02).
DRIFT_PATHS = ("rent_roll.walt_in_force_years",)


class BadInput(Exception):
    pass


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def norm(v):
    return " ".join(str(v).split()).lower()


EXCEL_ERRORS = {"#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A",
                "#GETTING_DATA", "#SPILL!", "#CALC!", "#FIELD!", "#BLOCKED!", "#UNKNOWN!",
                "#CONNECT!", "#BUSY!"}


def is_excel_error(v):
    # Excel's own error literals only: a broken cell, never a skippable blank. A label such
    # as "#105" is ordinary text.
    return isinstance(v, str) and v.strip().upper() in EXCEL_ERRORS


def cell_matches(row, col, wants):
    # A row without the column, or with an empty (None) cell, matches nothing: a filter for
    # "" must not pick up rows that simply lack the column (review C8).
    if col not in row or row[col] is None:
        return False
    return norm(row[col]) in wants


def rows_for(extract, spec):
    """(rows, problem) for a sum/count spec. problem is a string when untraceable."""
    tables = extract.get("exports")
    if not isinstance(tables, dict):
        return None, "extract has no exports (run the extractor with --include-exports)"
    table = spec.get("table")
    if not isinstance(table, str):
        raise BadInput("table must be a string, got %r" % (table,))
    if table not in tables or not isinstance(tables[table], list):
        return None, "unknown table %r" % table
    where = spec.get("where") or {}
    if not isinstance(where, dict):
        raise BadInput("where must be an object")
    rows = [r for r in tables[table] if isinstance(r, dict)]
    for col, want in where.items():
        values = want if isinstance(want, list) else [want]
        if any(isinstance(w, (dict, list)) for w in values):
            raise BadInput("where values must be text or numbers, got %r" % (want,))
        wants = {norm(w) for w in values}
        if rows and not any(col in r for r in rows):
            return None, "unknown column %r in %s" % (col, table)
        rows = [r for r in rows if cell_matches(r, col, wants)]
    if not rows:
        return None, "no %s rows match %s" % (table, json.dumps(where))
    return rows, None


def resolve(extract, source):
    """{"value": float|None, "problem": str|None, "rows_matched": int|None,
        "non_numeric_skipped": int|None}"""
    out = {"value": None, "problem": None, "rows_matched": None, "non_numeric_skipped": None}
    if source is None:
        out["problem"] = "no workbook source"
        return out
    if not isinstance(source, dict) or len(source) != 1 or next(iter(source)) not in SOURCE_KINDS:
        raise BadInput("source must be null or one of %s" % (SOURCE_KINDS,))
    kind, spec = next(iter(source.items()))
    if kind == "path":
        if not isinstance(spec, str):
            raise BadInput("path must be text, got %r" % (spec,))
        # Review C4b: the extractor's totals read an error cell as 0, so while the workbook
        # has any, no computed figure can be trusted. A sum/count claim checks its own cells.
        errs = extract.get("error_cells") or []
        if errs:
            out["problem"] = "workbook has %d spreadsheet error cell(s) feeding computed figures: %s" % (
                len(errs), "; ".join("%s %s %s=%s" % (e.get("table"), e.get("row"), e.get("column"), e.get("value"))
                                     for e in errs[:5]))
            return out
        cur = extract
        for part in str(spec).split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                out["problem"] = "path %r not in extract" % spec
                return out
        if not is_num(cur):
            out["problem"] = "path %r is not a number (%r)" % (spec, cur)
            return out
            return out
        out["value"] = float(cur)
        return out
    if kind in ("sum", "count"):
        if not isinstance(spec, dict):
            raise BadInput("%s needs an object" % kind)
        rows, problem = rows_for(extract, spec)
        if problem:
            out["problem"] = problem
            return out
        out["rows_matched"] = len(rows)
        if kind == "count":
            out["value"] = float(len(rows))
            return out
        column = spec.get("column")
        if not isinstance(column, str):
            raise BadInput("column must be a string, got %r" % (column,))
        if not any(column in r for r in rows):
            out["problem"] = "unknown column %r in %s" % (column, spec.get("table"))
            return out
        nums = [r.get(column) for r in rows]
        errors = [v for v in nums if is_excel_error(v)]
        if errors:
            out["problem"] = "spreadsheet error cell(s) in %r: %s" % (column, ", ".join(sorted({e.strip() for e in errors})))
            return out
        good = [float(v) for v in nums if is_num(v)]
        out["non_numeric_skipped"] = len(nums) - len(good)
        if not good:
            out["problem"] = "no numeric %r values in the matched rows" % column
            return out
        out["value"] = sum(good)
        return out
    # ratio
    if not isinstance(spec, list) or len(spec) != 2:
        raise BadInput("ratio needs [numerator, denominator]")
    num_r, den_r = resolve(extract, spec[0]), resolve(extract, spec[1])
    for side, r in (("numerator", num_r), ("denominator", den_r)):
        if r["value"] is None:
            out["problem"] = "%s: %s" % (side, r["problem"])
            return out
    skipped = [r["non_numeric_skipped"] for r in (num_r, den_r) if r["non_numeric_skipped"] is not None]
    out["non_numeric_skipped"] = sum(skipped) if skipped else None
    if abs(den_r["value"]) < EPS:
        out["problem"] = "denominator is zero"
        return out
    out["value"] = num_r["value"] / den_r["value"]
    return out


def check_claims(doc):
    if not isinstance(doc, dict) or not isinstance(doc.get("claims"), list):
        raise BadInput('claims file must be {"claims": [...]}')
    seen = set()
    for c in doc["claims"]:
        if not isinstance(c, dict):
            raise BadInput("each claim must be an object")
        for key in ("id", "label", "unit", "reported"):
            if key not in c:
                raise BadInput("claim missing %r: %r" % (key, c))
        if not isinstance(c["id"], str) or not c["id"].strip():
            raise BadInput("claim id must be non-empty text, got %r" % (c["id"],))
        if c["id"] in seen:
            raise BadInput("duplicate claim id %r" % c["id"])
        seen.add(c["id"])
        if not isinstance(c["unit"], str) or c["unit"] not in UNITS:
            raise BadInput("claim %s: unit %r not in %s" % (c["id"], c["unit"], sorted(UNITS)))
        if not is_num(c["reported"]):
            raise BadInput("claim %s: reported must be a number, got %r" % (c["id"], c["reported"]))
        rt = c.get("rounded_to")
        if rt is not None:
            if not (is_num(rt) and rt >= 0):
                raise BadInput("claim %s: rounded_to must be a non-negative number" % c["id"])
            # Review C5: the tolerance is half of rounded_to, so a loose value silently widens it.
            if c["unit"] == "pct" and rt > 0.01:
                raise BadInput("claim %s: pct rounded_to is a fraction (0.1%% -> 0.001), got %r" % (c["id"], rt))
            # Review rounds 2-4: cap the coarseness at TWO significant figures of the reported
            # value ("1.4x" to 0.1, "140" to 10, "$59M" to $1M), pct at a whole point. One
            # significant figure is a +/-50% band when the digit is 1: a DSCR shown as "1x"
            # could tie 1.45x across the 1.25x governor. 0 to the nearest $200M is rejected.
            if c["unit"] == "pct":
                cap = 0.01
            elif abs(c["reported"]) > EPS:
                cap = max(UNITS[c["unit"]], 10 ** math.floor(math.log10(abs(c["reported"]))) / 10)
            else:
                cap = UNITS[c["unit"]]
            if rt > cap + EPS:
                raise BadInput("claim %s: rounded_to %r is coarser than the figure allows (max %r)"
                               % (c["id"], rt, cap))
            if rt > 0:
                q = c["reported"] / rt
                if abs(q - round(q)) > 1e-6:
                    raise BadInput("claim %s: reported %r is not a multiple of rounded_to %r"
                                   % (c["id"], c["reported"], rt))


def drift_years(doc):
    """Years between the report's as_of date and today (review C6: WALT is measured from the
    run date, so it moves with the calendar). The script does the date arithmetic, never the agent."""
    import datetime as dt
    as_of = doc.get("as_of")
    if not isinstance(as_of, str):
        raise BadInput("a calendar_drift claim needs a top-level as_of date (YYYY-MM-DD)")
    try:
        d = dt.date.fromisoformat(as_of)
    except ValueError:
        raise BadInput("as_of must be YYYY-MM-DD, got %r" % as_of)
    days = (dt.date.today() - d).days
    # A future or very old as_of is a misread date, not drift: it would excuse any WALT.
    if days < 0:
        raise BadInput("as_of %s is in the future" % as_of)
    if days > MAX_DRIFT_DAYS:
        raise BadInput("as_of %s is more than %d days ago; a report that old is not checked "
                       "against today's WALT" % (as_of, MAX_DRIFT_DAYS))
    return days / 365.25


def compare(doc, extract):
    check_claims(doc)
    results = []
    for c in doc["claims"]:
        r = resolve(extract, c.get("source"))
        # rounded_to 0 means exact; absent means the unit default (review C5).
        tol = c["rounded_to"] / 2.0 if c.get("rounded_to") is not None else UNITS[c["unit"]]
        drift = 0.0
        flag = c.get("calendar_drift", False)
        if not isinstance(flag, bool):  # 1/0 and "false" are not booleans
            raise BadInput("claim %s: calendar_drift must be true or false, got %r" % (c["id"], flag))
        if flag:
            src = c.get("source")
            if c["unit"] != "years" or not (isinstance(src, dict) and src.get("path") in DRIFT_PATHS):
                raise BadInput("claim %s: calendar_drift applies only to %s (unit years)" % (c["id"], DRIFT_PATHS))
            drift = drift_years(doc)
        rec = {"id": c["id"], "label": c["label"], "location": c.get("location"),
               "unit": c["unit"], "reported": float(c["reported"]), "canonical": r["value"],
               "tolerance": tol, "source": c.get("source"),
               "definition_note": c.get("definition_note"),
               "rows_matched": r["rows_matched"], "non_numeric_skipped": r["non_numeric_skipped"]}
        if r["value"] is None:
            rec.update(verdict="UNTRACEABLE", difference=None, relative=None, problem=r["problem"])
        else:
            diff = float(c["reported"]) - r["value"]
            if abs(diff) <= tol + EPS:
                verdict = "TIES"
            elif drift and tol < diff <= tol + drift + EPS:
                # Explained by the calendar since the report's as_of date. One-sided: time only
                # LOWERS a run-date WALT, so a report below today's figure is never timing.
                verdict = "TIMING"
            else:
                verdict = "OFF"
            rec.update(verdict=verdict, difference=diff, timing_allowance=drift or None,
                       relative=(diff / r["value"]) if abs(r["value"]) > EPS else None,
                       problem=None)
        results.append(rec)
    summary = {"ties": sum(r["verdict"] == "TIES" for r in results),
               "timing": sum(r["verdict"] == "TIMING" for r in results),
               "off": sum(r["verdict"] == "OFF" for r in results),
               "untraceable": sum(r["verdict"] == "UNTRACEABLE" for r in results),
               "total": len(results)}
    return {"report": doc.get("report"), "workbook_modified": extract.get("workbook_modified"),
            "summary": summary, "results": results}


def fmt(v, unit):
    if v is None:
        return "-"
    if unit == "usd":
        return "${:,.2f}".format(v)
    if unit == "pct":
        return "{:.4%}".format(v)
    if unit == "x":
        return "{:.3f}x".format(v)
    return "{:,.4g}".format(v) if unit in ("years",) else "{:,.2f}".format(v).rstrip("0").rstrip(".")


def table(res):
    lines = ["| ID | Figure | Where | Reported | Workbook | Difference | Verdict | Note |",
             "|---|---|---|---|---|---|---|---|"]
    order = {"OFF": 0, "UNTRACEABLE": 1, "TIMING": 2, "TIES": 3}
    for r in sorted(res["results"], key=lambda r: (order[r["verdict"]], str(r["id"]))):
        note = r["problem"] or r["definition_note"] or ""
        if r.get("non_numeric_skipped"):
            note = (note + "; " if note else "") + "%d non-numeric cell(s) skipped" % r["non_numeric_skipped"]
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            r["id"], r["label"], r["location"] or "", fmt(r["reported"], r["unit"]),
            fmt(r["canonical"], r["unit"]), fmt(r["difference"], r["unit"]), r["verdict"],
            note.replace("|", "/")))
    s = res["summary"]
    lines.append("")
    lines.append("%d figures: %d tie, %d timing, %d off, %d untraceable. Workbook last modified %s." % (
        s["total"], s["ties"], s["timing"], s["off"], s["untraceable"], res["workbook_modified"]))
    return "\n".join(lines)


def main(argv):
    # Review C1 round 2: a non-cp1252 label (an arrow, >=) crashed the print on a piped Windows
    # console with exit 1. Write UTF-8, and keep every print inside the exit-2 guard.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    if len(argv) != 2:
        print(__doc__)
        return 2
    try:
        with open(argv[0], encoding="utf-8-sig") as fh:
            doc = json.load(fh)
        with open(argv[1], encoding="utf-8-sig") as fh:
            extract = json.load(fh)
        if not isinstance(extract, dict):
            raise BadInput("extract must be a JSON object, got %s" % type(extract).__name__)
        if "exports" in extract and not isinstance(extract.get("error_cells"), list):
            # An --include-exports extract always carries error_cells; one without it is from
            # an older extractor, which cannot vouch that its totals saw no error cells.
            raise BadInput("extract has exports but no error_cells list: rerun the current extractor")
        res = compare(doc, extract)
        text = table(res) + "\nRESULT_JSON=" + json.dumps(res, default=str)
        print(text)
    except Exception as exc:  # noqa: BLE001 -- review C1: ANY failure is exit 2, never 1 ("a figure is OFF")
        print("BAD INPUT: %s: %s" % (type(exc).__name__, exc))
        return 2
    return 1 if res["summary"]["off"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
