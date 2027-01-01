#!/usr/bin/env python3
"""File destination for scheduled-task output while Notion refuses new pages.

Sole writer of outputs/notion-fallback/. Rules for callers: NOTION-FALLBACK.md.

Commands
  publish --topic T --date D --body-file F [--new-version]   markdown -> D_T_Report_v##.docx
  data    --topic T --date D --csv-file F  [--new-version]   csv      -> D_T_Data_v##.csv
  exists  --topic T --date D [--ext docx|csv]
  latest  --topic T --before D [--ext docx|csv]              newest file dated before D
  row     --log run-log|rate-history --row-file F.json       append one row

Exit: 0 done/found, 1 not found, 2 error, 10 already there (nothing written).
No file is ever overwritten or deleted, except the two cumulative CSV logs,
which are rewritten whole under a lock and keep every earlier row.
"""
import argparse
import csv
import datetime
import io
import json
import os
import re
import sys
import time
from pathlib import Path

DEFAULT_DIR = Path(r"C:\Users\Owner\OneDrive - Oxford Capital Partners"
                   r"\Claude_Workspace\outputs\notion-fallback")
KINDS = {"docx": "Report", "csv": "Data"}
LOG_KEYS = {"run-log": ("Date", "Task"), "rate-history": ("Snapshot Date",)}
UNIQUE_LOGS = {"rate-history"}
DONE, NOT_FOUND, ERROR, ALREADY = 0, 1, 2, 10
csv.field_size_limit(2**31 - 1)  # a long Note must not make the log unreadable


class Fail(Exception):
    pass


def out_dir(create=False):
    d = Path(os.environ.get("NOTION_FALLBACK_DIR") or DEFAULT_DIR)
    # The parent is the OneDrive outputs folder. If it is missing, the sync
    # path is wrong; building a new tree would hide the files from Gabriel.
    if not d.parent.is_dir():
        raise Fail(f"outputs folder not found: {d.parent}")
    if create:
        d.mkdir(exist_ok=True)
    return d


def check_date(date):
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise ValueError
        datetime.date.fromisoformat(date)
    except ValueError:
        raise Fail(f"bad date {date!r}: a real YYYY-MM-DD date") from None


def check_name(topic, date):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,60}", topic):
        raise Fail(f"bad --topic {topic!r}: letters, digits and hyphens only")
    check_date(date)


def versions(d, topic, date, ext):
    pat = re.compile(rf"{date}_{re.escape(topic)}_{KINDS[ext]}_v(\d+)\.{ext}")
    found = []
    for p in d.glob(f"{date}_*"):
        m = pat.fullmatch(p.name)
        if m:
            found.append((int(m.group(1)), p))
    return sorted(found)


def write_new(topic, date, ext, payload, new_version):
    """Write payload to the next version without ever replacing a file."""
    d = out_dir(create=True)
    have = versions(d, topic, date, ext)
    if have and not new_version:
        print(f"ALREADY_PRESENT PATH={have[-1][1]}")
        return ALREADY
    n = have[-1][0] + 1 if have else 1
    tmp = d / f".{date}_{topic}.{ext}.{os.getpid()}.tmp"
    tmp.write_bytes(payload)
    try:
        for n in range(n, n + 50):
            path = d / f"{date}_{topic}_{KINDS[ext]}_v{n:02d}.{ext}"
            try:
                try:
                    os.link(tmp, path)  # atomic, fails if path exists
                except FileExistsError:
                    raise
                except OSError:
                    # Filesystem without hard links: exclusive create is still no-clobber.
                    with open(path, "xb") as f:
                        f.write(payload)
            except FileExistsError:
                if new_version:
                    continue  # another writer took this number
                print(f"ALREADY_PRESENT PATH={path}")
                return ALREADY
            print(f"PATH={path}")
            return DONE
        raise Fail(f"no free version number for {date}_{topic}")
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass  # held by sync or antivirus; the output is already written


def add_runs(paragraph, text):
    for i, part in enumerate(text.split("**")):
        if part:
            paragraph.add_run(part).bold = bool(i % 2)


def markdown_to_docx(md):
    import docx
    from docx.shared import Pt

    doc = docx.Document()
    normal = doc.styles["Normal"].font
    normal.name, normal.size = "DM Sans", Pt(10)
    for name in ("Heading 1", "Heading 2", "Heading 3"):
        doc.styles[name].font.name = "EB Garamond"

    lines = md.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        s = line.strip()
        if s.startswith("|"):
            block = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                block.append(lines[i].strip())
                i += 1
            # Only the second line can be the header separator; a later row of
            # dashes is data.
            rows = [[c.strip() for c in r.strip("|").split("|")] for n, r in enumerate(block)
                    if not (n == 1 and re.fullmatch(r"\|[\s:|-]+\|?", r))]
            if rows:
                width = max(len(r) for r in rows)
                table = doc.add_table(rows=len(rows), cols=width)
                table.style = "Light Grid Accent 1"
                for y, row in enumerate(rows):
                    for x, cell in enumerate(row):
                        add_runs(table.cell(y, x).paragraphs[0], cell)
            continue
        i += 1
        if not s or s.startswith("```"):
            continue
        m = re.match(r"(#{1,6})\s+(.*)", s)
        if m:
            doc.add_heading(m.group(2).replace("**", ""), level=min(len(m.group(1)), 3))
        elif re.match(r"[-*]\s+", s):
            add_runs(doc.add_paragraph(style="List Bullet"), re.sub(r"^[-*]\s+", "", s))
        elif re.match(r"\d+\.\s+", s):
            add_runs(doc.add_paragraph(style="List Number"), re.sub(r"^\d+\.\s+", "", s))
        else:
            add_runs(doc.add_paragraph(), re.sub(r"^>\s?", "", s))
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def read_text(path):
    text = Path(path).read_text(encoding="utf-8-sig")
    if not text.strip():
        raise Fail(f"input file is empty: {path}")
    return text


class Lock:
    def __init__(self, path, wait=30, stale=120):
        self.path, self.wait, self.stale = path, wait, stale
        self.token = f"{os.getpid()}-{time.time_ns()}"

    def __enter__(self):
        end = time.monotonic() + self.wait
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, self.token.encode("ascii"))
                finally:
                    os.close(fd)
                return self
            except (FileExistsError, PermissionError):
                # PermissionError: Windows, lock mid-delete by its holder.
                if self.take_over_stale():
                    continue
                if time.monotonic() > end:
                    raise Fail(f"log is locked: {self.path}")
                time.sleep(0.1)

    def take_over_stale(self):
        """Rename, not delete: only one waiter can win, and a fresh lock goes back."""
        aside = self.path.with_name(f"{self.path.name}.{self.token}")
        try:
            if time.time() - self.path.stat().st_mtime <= self.stale:
                return False
            os.rename(self.path, aside)
            if time.time() - aside.stat().st_mtime <= self.stale:
                os.rename(aside, self.path)
                return False
            aside.unlink()
            return True
        except OSError:
            return False

    def __exit__(self, *exc):
        # Never raises: the row is already written, so a failure here must not say otherwise.
        for _ in range(20):
            try:
                if self.path.read_text(encoding="ascii") == self.token:
                    self.path.unlink()
                return
            except FileNotFoundError:
                return
            except (OSError, ValueError):
                time.sleep(0.1)


def add_row(log, row_file):
    row = json.loads(read_text(row_file))
    if not isinstance(row, dict):
        raise Fail("--row-file must hold one JSON object")
    row = {k: "" if v is None else str(v) for k, v in row.items()}
    if "_extra" in row:
        raise Fail("_extra is a reserved column name")
    for k in LOG_KEYS[log]:
        row[k] = row.get(k, "").strip()
    missing = [k for k in LOG_KEYS[log] if not row[k]]
    if missing:
        raise Fail(f"{log} row is missing {', '.join(missing)}")
    for k in LOG_KEYS[log]:
        if k.endswith("Date"):
            check_date(row[k])
    d = out_dir(create=True)
    path = d / f"{log}.csv"
    with Lock(d / f".{log}.lock"):
        header, rows = [], []
        if path.exists():
            with open(path, encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f, restkey="_extra", restval="")
                header, rows = list(reader.fieldnames or []), list(reader)
        if log in UNIQUE_LOGS and any(
                all(r.get(k) == row[k] for k in LOG_KEYS[log]) for r in rows):
            print(f"ALREADY_PRESENT PATH={path}")
            return ALREADY
        header += [k for k in row if k not in header]
        if any("_extra" in r for r in rows):
            raise Fail(f"{path} has a row wider than its header; fix it by hand")
        tmp = d / f".{log}.{os.getpid()}.tmp"
        with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=header, restval="")
            w.writeheader()
            w.writerows(rows + [row])
        for attempt in range(20):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:  # open in Excel or mid-sync
                time.sleep(0.5)
        else:
            tmp.unlink()
            raise Fail(f"cannot replace {path} (open in another program?)")
    print(f"PATH={path}")
    return DONE


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, source in (("publish", "--body-file"), ("data", "--csv-file")):
        p = sub.add_parser(name)
        p.add_argument("--topic", required=True)
        p.add_argument("--date", required=True)
        p.add_argument(source, dest="source", required=True)
        p.add_argument("--new-version", action="store_true")
    for name, date_flag in (("exists", "--date"), ("latest", "--before")):
        p = sub.add_parser(name)
        p.add_argument("--topic", required=True)
        p.add_argument(date_flag, dest="date", required=True)
        p.add_argument("--ext", choices=sorted(KINDS), default="docx")
    p = sub.add_parser("row")
    p.add_argument("--log", choices=sorted(LOG_KEYS), required=True)
    p.add_argument("--row-file", required=True)
    a = ap.parse_args(argv)

    try:
        if a.cmd == "row":
            return add_row(a.log, a.row_file)
        check_name(a.topic, a.date)
        if a.cmd == "publish":
            payload = markdown_to_docx(read_text(a.source))
            return write_new(a.topic, a.date, "docx", payload, a.new_version)
        if a.cmd == "data":
            payload = read_text(a.source).encode("utf-8-sig")
            return write_new(a.topic, a.date, "csv", payload, a.new_version)
        d = out_dir()
        if a.cmd == "exists":
            have = versions(d, a.topic, a.date, a.ext)
        else:
            dates = sorted({p.name[:10] for p in d.glob("*") if p.name[:10] < a.date
                            and re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.name[:10])
                            and versions(d, a.topic, p.name[:10], a.ext)}) if d.is_dir() else []
            have = versions(d, a.topic, dates[-1], a.ext) if dates else []
        if not have:
            print("NOT_FOUND")
            return NOT_FOUND
        print(f"PATH={have[-1][1]}")
        return DONE
    except (Fail, OSError, ValueError, ImportError, csv.Error) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return ERROR


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
