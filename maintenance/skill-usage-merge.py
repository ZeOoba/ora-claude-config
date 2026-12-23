#!/usr/bin/env python3
"""Merge /skill-doctor usage counts across name prefixes. Read-only.

/skill-doctor counts each full name on its own, so a skill that was renamed or
moved between a plugin and ~/.claude/skills reads "0x never" beside real use
(ora-ci-status: 0 in the report, 20 as anthropic-skills:ora-ci-status). A
headless run does not load the account plugins, so those other names are not in
the report at all. The totals therefore come from ~/.claude.json#skillUsage,
merged on the segment after the last colon.

Matching is by name only: two unrelated skills that share a last segment merge.
Every contributing name is printed so a reader can see that.

Exit 0 with the summary on stdout. Exit 2 with nothing on stdout when the report
or the telemetry cannot be read in full: never emit a partial never-used list.
"""
import argparse
import json
import pathlib
import re
import sys

ROW = re.compile(
    r"^  (?P<name>\S+)\s+(?P<source>\S+)\s+(?P<context>< ?\d+|~[\d.]+k?|-)\s+"
    r"(?P<tokens>-|[\d.]+[km]?)\s+(?P<uses>\d+)\D{1,4}\s+"
    r"(?P<last>never|today|\d+ days?)\s*$")


class MergeError(Exception):
    pass


def last_segment(name):
    return name.rsplit(":", 1)[-1]


def parse_report(text):
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines)
                  if ln.split()[:2] == ["skill", "source"]), None)
    if start is None:
        raise MergeError("no skill table in the report")
    rows = []
    for ln in lines[start + 1:]:
        if not ln.strip():
            break
        m = ROW.match(ln)
        if not m:
            raise MergeError(f"unreadable table row: {ln.strip()!r}")
        rows.append({**m.groupdict(), "uses": int(m["uses"])})
    else:
        raise MergeError("the skill table is cut off (no blank line after it)")
    if not rows:
        raise MergeError("the skill table has no rows")
    return rows


def merge_usage(usage):
    """{last segment: {full name: count}}, names with a zero count left out."""
    merged = {}
    for name, rec in usage.items():
        count = rec.get("usageCount") if isinstance(rec, dict) else None
        # A renamed or retyped field must not read as zero: that lists used skills as unused.
        if type(count) is not int or count < 0:
            raise MergeError(f"no whole-number usageCount in the telemetry for {name!r}")
        if count:
            merged.setdefault(last_segment(name), {})[name] = count
    return merged


def load_usage(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise MergeError(f"cannot read telemetry {path}: {exc}") from exc
    usage = data.get("skillUsage") if isinstance(data, dict) else None
    if not usage or not isinstance(usage, dict):
        raise MergeError(f"no skillUsage telemetry in {path}")
    return usage


def render(rows, merged):
    never, moved, higher = [], [], []
    for row in rows:
        names = merged.get(last_segment(row["name"]), {})
        total = max(sum(names.values()), row["uses"])
        detail = ", ".join(f"{n} {c}" for n, c in sorted(names.items()))
        if not total:
            never.append(f"  {row['name']} ({row['source']})")
        elif not row["uses"]:
            moved.append(f"  {row['name']}: {total} ({detail})")
        elif total > row["uses"]:
            higher.append(f"  {row['name']}: {total}, report says {row['uses']} ({detail})")

    def block(title, items):
        return "\n".join([f"{title}: {len(items)}", *(items or ["  none"])])

    return "\n\n".join([
        f"Usage merged across name prefixes ({len(rows)} skills in the report)",
        block("NEVER USED under any name", never),
        block("USED UNDER ANOTHER NAME (the report says never)", moved),
        block("HIGHER TOTAL than the report shows", higher),
    ]) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--report", type=pathlib.Path, required=True)
    ap.add_argument("--usage", type=pathlib.Path,
                    default=pathlib.Path.home() / ".claude.json")
    args = ap.parse_args(argv)
    try:
        try:
            text = args.report.read_text(encoding="utf-8-sig")
        except (OSError, ValueError) as exc:
            raise MergeError(f"cannot read report {args.report}: {exc}") from exc
        out = render(parse_report(text), merge_usage(load_usage(args.usage)))
    except MergeError as exc:
        print(f"MERGE FAILED: {exc}", file=sys.stderr)
        return 2
    print(out, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
