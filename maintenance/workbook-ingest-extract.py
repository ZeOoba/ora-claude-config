"""Read-only extraction + tie-outs for ora-master-workbook-ingest.

Replaces the slow cell-by-cell Desktop Commander reads and makes T1-T6 programmatic,
including the per-property T5 (rent roll x ownership share = Property NOI gross income)
that a hand re-sum got wrong on 2026-10-06 (Sepich rollup off by $19,096.20).

READ-ONLY BY CONSTRUCTION: opens the workbook with load_workbook(data_only=True,
read_only=True), never calls save, never opens it for write. It reads only the flat
EXPORT_* tabs (every cell there is a live formula, so cached values equal the model).

INVOKE WITHOUT NAMING THE WORKBOOK on the command line (default path below, override
with ORA_WORKBOOK_PATH): `python maintenance/workbook-ingest-extract.py`. A command
that names the master workbook is inspected by workbook-write-guard.

EXIT: 0 = all tie-outs pass | 1 = at least one tie-out failed | 2 = could not read the
workbook ("COULD NOT READ", e.g. a lock: retry) or could not compute from it ("COULD NOT
COMPUTE", e.g. a renamed header: a retry fails the same way, so report it, do not loop).
`--include-exports` (opt-in, 2026-12-01) adds `exports` and `error_cells` for the
report-tie-out-checker; without it the output is unchanged.
Stdout ends with a RESULT_JSON= line. `--out FILE` also writes the full JSON.
Stdlib + openpyxl (read-only). ASCII-only.
"""
import datetime as dt
import json
import os
import re
import sys

# Moved 2026-11-25 (Gabriel): the eric spreadsheets "Template" copy is stale.
DEFAULT_PATH = (r"C:\Users\Owner\OneDrive - Oxford Capital Partners\Business\Property Financials"
                "\\Master Excel Company Wide -- Oxford.xlsx")
TOL = 0.01  # dollars

# Rent-roll "Property" label -> Property NOI line "#" (Sepich rolls five into line 7).
RR_TO_NOI_LINE = {
    "55 new plant court": 1, "29000 information lane": 2, "1900 north broadway": 3,
    "9050 red branch": 4, "3540 e. 5th avenue": 5, "banwick": 7, "morrison": 7,
    "zettler": 7, "4595 e. 5th ave": 7, "4601 e. 5th ave": 7,
    "3034 westerville road": 8, "2207 northwood": 9, "9620 state 350": 10,
    "3875-3883 e livingston": 11, "401 sunburst hwy": 12, "7658 fishel": 13,
    "1100 rarig": 14,
}
NON_LEASED = ("vacant", "common area")
IN_FORCE = ("active", "expiring soon")


def num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def table(wb, name):
    rows = list(wb[name].iter_rows(values_only=True))
    hdr = [str(h).strip() if h is not None else "" for h in rows[0]]
    out = []
    for r in rows[1:]:
        if all(c is None for c in r):
            continue
        out.append(dict(zip(hdr, r)))
    return out


def col(row, prefix):
    for k, v in row.items():
        if k.startswith(prefix):
            return v
    return None


HOME_LABELS = ("PORTFOLIO VALUE", "EXTERNAL DEBT", "LOAN-TO-VALUE")
# The note two rows under EXTERNAL DEBT, e.g. "-> plus $1,234 internal / intercompany".
INTERNAL_NOTE = re.compile(r"(?:\u2192\s*)?plus \$(\d{1,3}(?:,\d{3})*)(\.\d{1,2})? internal / intercompany")


def home_cells(rows):
    """{label: value} for 00_Home's headline strip: the row holding the PORTFOLIO VALUE label,
    values on the next row, notes on the one after. Labels must match exactly (case and spacing
    aside): a renamed or duplicated tile is left out, so its tie-out fails instead of comparing
    something else."""
    out = {}
    for i, row in enumerate(rows[:-1]):
        labels = [(j, " ".join(str(c).upper().split())) for j, c in enumerate(row) if c is not None]
        if not any(t == "PORTFOLIO VALUE" for _, t in labels):
            continue
        names = [t for _, t in labels]
        nxt = rows[i + 1]
        note_row = rows[i + 2] if i + 2 < len(rows) else ()
        for j, t in labels:
            if t not in HOME_LABELS or names.count(t) > 1:
                continue
            if j < len(nxt) and isinstance(nxt[j], (int, float)) and not isinstance(nxt[j], bool):
                out[t] = float(nxt[j])
            if t == "EXTERNAL DEBT" and j < len(note_row) and isinstance(note_row[j], str):
                m = INTERNAL_NOTE.fullmatch(" ".join(note_row[j].split()))
                if m:
                    # (figure, tolerance): whole-dollar text is rounded, so allow the rounding.
                    out["INTERNAL NOTE"] = (float(m.group(1).replace(",", "") + (m.group(2) or "")),
                                            TOL if m.group(2) else 0.5 + TOL)
        break
    return out


# The whole label, so a changed threshold or definition fails rather than passing unnoticed.
GOVERNOR_LABEL = ("PORTFOLIO AGGREGATE LTV \u2014 40% GOVERNOR TEST "
                  "(GROSS BORROWER DEBT \u00f7 TOTAL PORTFOLIO VALUE)")


def summary_gross_ltv(rows):
    """External Loans Summary's gross-LTV governor cell (column C of the one row carrying
    GOVERNOR_LABEL). None if that row is missing, reworded, duplicated or not a number."""
    hits = [row for row in rows
            if row and " ".join(str(row[0]).upper().split()) == GOVERNOR_LABEL]
    v = hits[0][2] if len(hits) == 1 and len(hits[0]) > 2 else None
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def master_to_records(rows):
    """Records (EXPORT_RentRoll column names) from the SOURCE tab 'Master Tenant Rent
    Roll', which is what Property NOI's SUMIFS actually reads. Header row = first row
    whose column A is 'Property'; data rows keep only mapped property labels so
    subtotal/total rows are never double counted."""
    hdr_i = next((i for i, r in enumerate(rows) if r and str(r[0]).strip() == "Property"), None)
    if hdr_i is None:
        raise ValueError("Master Tenant Rent Roll: no 'Property' header row found")
    hdr = [str(h).strip() if h is not None else "" for h in rows[hdr_i]]
    out, unmapped = [], set()
    ann = next((i for i, h in enumerate(hdr) if h == "Annual Rent"), None)
    for r in rows[hdr_i + 1:]:
        if not r or r[0] is None:
            continue
        key = str(r[0]).strip().lower()
        if key in RR_TO_NOI_LINE:
            out.append(dict(zip(hdr, r)))
        elif (key and "total" not in key and ann is not None and ann < len(r)
              and isinstance(r[ann], (int, float)) and r[ann]):
            unmapped.add(key)
    return out, unmapped


def as_date(v):
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return None


def main(argv):
    path = os.environ.get("ORA_WORKBOOK_PATH") or DEFAULT_PATH
    out_file = None
    if "--out" in argv:
        i = argv.index("--out") + 1
        if i >= len(argv) or argv[i].startswith("--"):
            print("COULD NOT COMPUTE: --out needs a file path")
            return 2
        out_file = argv[i]
    # Opt-in (2026-12-01, report-tie-out-checker): also emit the export-tab rows the totals
    # are computed from, so a checker can re-derive any report figure. Off by default so
    # ora-master-workbook-ingest's JSON is unchanged.
    include_exports = "--include-exports" in argv
    try:
        import openpyxl
        stat = os.stat(path)
        read_path, tmpdir = path, None
        try:
            wb = openpyxl.load_workbook(read_path, data_only=True, read_only=True)
            read_via = "direct"
        except PermissionError:
            import shutil
            import tempfile
            tmpdir = tempfile.mkdtemp(prefix="ora-ingest-")
            read_path = os.path.join(tmpdir, "snapshot.xlsx")
            shutil.copyfile(path, read_path)  # byte copy of a locked file; source untouched
            wb = openpyxl.load_workbook(read_path, data_only=True, read_only=True)
            read_via = "temp-copy (source locked)"
        sheets = list(wb.sheetnames)
        noi = table(wb, "EXPORT_PropertyNOI")
        rr_export = table(wb, "EXPORT_RentRoll")
        master_rows = list(wb["Master Tenant Rent Roll"].iter_rows(values_only=True))
        loans = table(wb, "EXPORT_Loans")
        internal = table(wb, "EXPORT_Loans_Internal")
        cash = table(wb, "EXPORT_CashBalanceSummary")
        ins = table(wb, "EXPORT_InsuranceRenewals")
        chk = table(wb, "EXPORT_MonthlyChecklist")
        home = list(wb["00_Home"].iter_rows(values_only=True))
        summary = list(wb["External Loans Summary"].iter_rows(values_only=True))
        wb.close()
        if tmpdir:
            import shutil
            shutil.rmtree(tmpdir, ignore_errors=True)
    except PermissionError as exc:
        print("COULD NOT READ workbook: locked by another process (Excel holds it "
              "exclusively, usually mid-save). Retry shortly -- do NOT report zeros. (%s)" % exc)
        return 2
    except Exception as exc:  # noqa: BLE001 -- any read failure is exit 2, never a guess
        print("COULD NOT READ workbook: %s: %s" % (type(exc).__name__, exc))
        return 2

    # A required column that is missing, renamed or holds an error literal in its header would
    # otherwise read as 0 everywhere (num(None) == 0) and pass T4 with DSCR 0.0 and exit 0
    # (review 2026-12-02). Stop instead: exit 2, COULD NOT COMPUTE.
    required = {
        "EXPORT_PropertyNOI": (noi, ("#", "Property", "Oxford Own%", "Oxford Value",
                                     "Gross Income (Oxford)", "Oxford NOI (scenario-adj)",
                                     "Debt Svc (Oxford)")),
        "EXPORT_Loans": (loans, ("Loan Name", "Role", "Outstanding Balance (Deployed")),
        "EXPORT_Loans_Internal": (internal, ("Loan Name", "Current Balance")),
        "EXPORT_CashBalanceSummary": (cash, ("Entity / LLC", "Current Cash Balance")),
    }
    for tab, (rows, cols) in required.items():
        keys = set().union(*(r.keys() for r in rows)) if rows else set()
        missing = [c for c in cols if not any(k == c or (c.endswith("(Deployed") and k.startswith(c))
                                              for k in keys)]
        if rows and missing:
            raise ValueError("%s is missing required column(s) %s" % (tab, ", ".join(missing)))

    ties = {}
    rr, unmapped_src = master_to_records(master_rows)
    props = [r for r in noi if isinstance(r.get("#"), (int, float))]
    value = sum(num(r.get("Oxford Value")) for r in props)
    gross = sum(num(r.get("Gross Income (Oxford)")) for r in props)
    noi_adj = sum(num(r.get("Oxford NOI (scenario-adj)")) for r in props)
    ds = sum(num(r.get("Debt Svc (Oxford)")) for r in props)
    hv = home_cells(home)
    home_value = hv.get("PORTFOLIO VALUE")
    ties["T1_value_vs_home"] = {"sum_noi_value": round(value, 2), "home": home_value,
                                "pass": home_value is not None
                                and abs(value - home_value) <= TOL}

    borrower = sum(num(col(r, "Outstanding Balance (Deployed")) for r in loans
                   if r.get("Role") == "Borrower")
    lender = sum(num(col(r, "Outstanding Balance (Deployed")) for r in loans
                 if r.get("Role") == "Lender")
    int_total = sum(num(r.get("Current Balance")) for r in internal
                    if "Current Balance" in r and str(r.get("Loan Name", "")).strip()
                    and not str(r.get("Loan Name", "")).startswith("PORTFOLIO"))
    overlap = next((num(col(r, "Outstanding Balance (Deployed")) for r in loans
                    if str(r.get("Loan Name", "")).startswith("3883")), 0.0)
    total_debt = borrower + int_total - overlap
    home_debt = hv.get("EXTERNAL DEBT")
    home_internal, internal_tol = hv.get("INTERNAL NOTE", (None, None))
    ties["T2_total_debt"] = {"external": round(borrower, 2), "internal": round(int_total, 2),
                             "overlap": round(overlap, 2), "total": round(total_debt, 2),
                             "home": home_debt, "home_internal": home_internal,
                             "pass": home_debt is not None and abs(borrower - home_debt) <= TOL
                             and home_internal is not None
                             and abs(int_total - overlap - home_internal) <= internal_tol}
    gross_ltv = borrower / value if value else None
    home_ltv = hv.get("LOAN-TO-VALUE")
    summary_ltv = summary_gross_ltv(summary)
    ties["T3_ltv"] = {"gross_external": gross_ltv,
                      "net_external": (borrower + lender) / value if value else None,
                      "home": home_ltv, "summary": summary_ltv,
                      "pass": gross_ltv is not None and home_ltv is not None
                      and abs(gross_ltv - home_ltv) <= 1e-9 and summary_ltv is not None
                      and abs(gross_ltv - summary_ltv) <= 1e-9}
    ties["T4_dscr_cap"] = {"dscr": noi_adj / ds if ds else None,
                           "cap": noi_adj / value if value else None, "pass": bool(ds and value)}

    share = {int(r["#"]): num(r.get("Oxford Own%")) or 1.0 for r in props}
    by_line, unmapped = {}, set(unmapped_src)
    for r in rr:
        key = str(r.get("Property", "")).strip().lower()
        if key not in RR_TO_NOI_LINE:
            if key:
                unmapped.add(key)
            continue
        line = RR_TO_NOI_LINE[key]
        by_line[line] = by_line.get(line, 0.0) + num(r.get("Annual Rent")) * share.get(line, 1.0)
    lines = []
    for r in props:
        n = int(r["#"])
        want = num(r.get("Gross Income (Oxford)"))
        got = by_line.get(n, 0.0)
        lines.append({"line": n, "property": r.get("Property"),
                      "noi_gross": round(want, 2), "rent_roll_x_share": round(got, 2),
                      "variance": round(got - want, 2), "pass": abs(got - want) <= TOL})
    ties["T5_rentroll_to_noi"] = {"lines": lines, "unmapped_rent_roll_properties": sorted(unmapped),
                                  "total_noi_gross": round(gross, 2),
                                  "total_rent_roll_x_share": round(sum(by_line.values()), 2),
                                  "pass": all(l["pass"] for l in lines) and not unmapped}

    exp_by = {}
    for r in rr_export:
        k = str(r.get("Property", "")).strip().lower()
        if k in RR_TO_NOI_LINE:
            exp_by[k] = exp_by.get(k, 0.0) + num(r.get("Annual Rent"))
    src_by = {}
    for r in rr:
        k = str(r.get("Property", "")).strip().lower()
        src_by[k] = src_by.get(k, 0.0) + num(r.get("Annual Rent"))
    gaps = [{"property": k, "source": round(src_by[k], 2), "export": round(exp_by.get(k, 0.0), 2),
             "missing": round(src_by[k] - exp_by.get(k, 0.0), 2)}
            for k in sorted(src_by) if abs(src_by[k] - exp_by.get(k, 0.0)) > TOL]
    ties["T5b_export_rentroll_complete"] = {
        "source_rows": len(rr), "export_rows": sum(1 for r in rr_export if str(r.get("Property", "")).strip().lower() in RR_TO_NOI_LINE),
        "gaps": gaps, "pass": not gaps}

    cash_rows = [r for r in cash if r.get("Entity / LLC")]
    cash_total = sum(num(r.get("Current Cash Balance")) for r in cash_rows)
    ties["T6_cash"] = {"entities": len(cash_rows), "total": round(cash_total, 3),
                       "pass": len(cash_rows) > 0}

    today = dt.date.today()
    tenants = [r for r in rr if str(r.get("Status", "")).strip().lower() not in NON_LEASED
               and r.get("Tenant Name") not in (None, "")]
    leasable = sum(num(r.get("Sq Ft")) for r in rr
                   if str(r.get("Status", "")).strip().lower() != "common area")
    leased = sum(num(r.get("Sq Ft")) for r in rr
                 if str(r.get("Status", "")).strip().lower() in IN_FORCE + ("active - mtm",
                                                                             "active \u2014 mtm")
                 and str(r.get("Notice to Vacate", "")).strip().lower() != "yes")
    arr = sum(num(r.get("Annual Rent")) for r in rr)
    wnum = wden = 0.0
    for r in rr:
        if str(r.get("Status", "")).strip().lower() in IN_FORCE:
            end = as_date(r.get("Lease End"))
            if end:
                wnum += num(r.get("Annual Rent")) * max((end - today).days, 0) / 365.25
                wden += num(r.get("Annual Rent"))
    ins_counts = {}
    for r in ins:
        ins_counts[str(r.get("Status"))] = ins_counts.get(str(r.get("Status")), 0) + 1
    expired = sorted(str(r.get("RowID")) for r in ins if r.get("Status") == "EXPIRED")
    oct_done = sum(1 for r in chk if str(r.get("OCT")).strip() == "\u2705")
    oct_total = sum(1 for r in chk if str(r.get("OCT")).strip() not in ("\u2014", "None", ""))

    result = {
        "workbook_modified": dt.datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        "read_via": read_via, "sheet_count": len(sheets), "sheets_hash_note": "COUNTED from the live list",
        "portfolio": {"value": round(value, 2), "noi_scenario_adj": round(noi_adj, 2),
                      "debt_service": round(ds, 2), "gross_income": round(gross, 2)},
        "tie_outs": ties,
        "rent_roll": {"tenants": len(tenants), "arr": round(arr, 2),
                      "leasable_sf": leasable, "leased_sf": leased,
                      "occupancy": leased / leasable if leasable else None,
                      "walt_in_force_years": wnum / wden if wden else None,
                      "definition": "leased = in-force/MTM and not noticed; WALT = ARR-weighted, "
                                    "Status Active/Expiring Soon only"},
        "insurance": {"status_counts": ins_counts, "expired": expired},
        "checklist_oct": {"done": oct_done, "total": oct_total},
    }
    failed = [k for k, v in ties.items() if not v["pass"]]
    result["failed_tie_outs"] = failed
    if include_exports:
        # Each table carries exactly the rows its tie-out sums, so an unfiltered sum over an
        # export can never pick up a TOTAL/subtotal row (review C3). MasterRentRoll = the
        # mapped SOURCE rows (what Property NOI's SUMIFS reads and T5 sums); RentRoll = the flat
        # EXPORT tab's mapped rows. Both, because T5b exists for when they differ.
        result["exports"] = {
            "PropertyNOI": props,
            "RentRoll": [r for r in rr_export
                         if str(r.get("Property", "")).strip().lower() in RR_TO_NOI_LINE],
            "MasterRentRoll": rr,
            "Loans": [r for r in loans if r.get("Role") in ("Borrower", "Lender")],
            "Loans_Internal": [r for r in internal
                               if "Current Balance" in r and str(r.get("Loan Name", "")).strip()
                               and not str(r.get("Loan Name", "")).startswith("PORTFOLIO")],
            "CashBalanceSummary": cash_rows,
            "InsuranceRenewals": ins}
        # num() reads an Excel error cell as 0, so a broken input can move DSCR/value/LTV with
        # every tie-out still passing (review C4b). List every error cell in the rows the
        # metrics are computed from; report-tieout-compare.py refuses path claims while any exist.
        excel_errors = {"#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A",
                        "#GETTING_DATA", "#SPILL!", "#CALC!", "#FIELD!", "#BLOCKED!",
                        "#UNKNOWN!", "#CONNECT!", "#BUSY!"}
        id_cols = ("Property", "Loan Name", "Entity / LLC", "RowID", "Tenant Name", "Loan / Property")
        # Scan the RAW tables, before any filter: an error in a filter column ("#", Property,
        # Role) drops the row from the totals without leaving it in any filtered list
        # (review round 3: DSCR 8.0 instead of 4.43 with error_cells empty).
        hdr_i = next((i for i, r in enumerate(master_rows) if r and str(r[0]).strip() == "Property"), None)
        master_raw = []
        if hdr_i is not None:
            mh = [str(h).strip() if h is not None else "" for h in master_rows[hdr_i]]
            master_raw = [dict(zip(mh, r)) for r in master_rows[hdr_i + 1:] if r]
        errs, seen = [], set()
        for tname, rows in (("PropertyNOI", noi), ("Master Tenant Rent Roll", master_raw),
                            ("RentRoll", rr_export), ("Loans", loans), ("Loans_Internal", internal),
                            ("CashBalanceSummary", cash), ("InsuranceRenewals", ins),
                            ("MonthlyChecklist", chk)):
            for r in rows:
                label = next((r[k] for k in id_cols if r.get(k) not in (None, "")), None)
                for k, v in r.items():
                    if isinstance(v, str) and v.strip().upper() in excel_errors:
                        key = (tname, str(label), k, v.strip())
                        if key not in seen:
                            seen.add(key)
                            errs.append({"table": tname, "row": label, "column": k, "value": v.strip()})
        result["error_cells"] = errs
    if out_file:
        with open(out_file, "w", encoding="utf-8") as fh:
            json.dump(result, fh, indent=2, default=str)
    for g in gaps:
        print("T5b EXPORT_RentRoll GAP %s: source %.2f vs export %.2f (missing %.2f)"
              % (g["property"], g["source"], g["export"], g["missing"]))
    for l in lines:
        if not l["pass"]:
            print("T5 VARIANCE line %s %s: rent_roll_x_share %.2f vs noi_gross %.2f (%+.2f)"
                  % (l["line"], l["property"], l["rent_roll_x_share"], l["noi_gross"], l["variance"]))
    print("tie-outs failed: %s" % (", ".join(failed) if failed else "none"))
    print("RESULT_JSON=" + json.dumps(result, default=str))
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        code = main(sys.argv[1:])
    except Exception as exc:  # noqa: BLE001 -- exit 1 means "a tie-out failed"; a crash is 2
        print("COULD NOT COMPUTE: %s: %s" % (type(exc).__name__, exc))
        code = 2
    sys.exit(code)
