#!/usr/bin/env python3
"""Read-only summary of hooks/state/hook-timing.jsonl (+ its .1 rotation), written by
hooks/hook-timer.py (the per-PROCESS timing shim every python hook runs through).

Per (hook, args, tool_name): runs, blocks (exit == 2), other non-zero exits, and p50 / p95
/ max wall-clock ms of the shim->exit span. Per event: the same over every run in it.
boot_ms (interpreter spawn -> shim) is sampled on ~1 run in 10, so it is reported as a
GLOBAL p50 over the samples; est_total = p50 ms + boot p50 is the per-spawn cost the
harness actually waits for (a group's own boot samples are used when it has any).

    python hooks/hook-timing-summary.py [--hours N] [--path FILE] [--json]

READ-ONLY: never writes, rotates or truncates the log. Malformed lines (not JSON, not an
object, no string `hook`) are counted and skipped, never fatal. The log carries no payload
content (see hooks/hook-timer.py's confidentiality contract), so neither does this report.

Stdlib only. ASCII-only. Windows (`python`).
"""
import json
import math
import os
import re
import sys
import time

HOOKS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PATH = os.path.join(HOOKS_DIR, "state", "hook-timing.jsonl")
DEFAULT_SETTINGS = os.path.join(os.path.dirname(HOOKS_DIR), "settings.json")
_HOOK_RE = re.compile(r"[/\\]hooks[/\\]([A-Za-z0-9_.-]+\.py)")


def wired_hooks(settings_path):
    """Basenames of the hook scripts a settings.json wires (last hooks/<name>.py of each
    command; the timing shim itself excluded). [] if the file is unreadable."""
    try:
        with open(settings_path, "rb") as fh:
            doc = json.loads(fh.read().decode("utf-8-sig"))
    except (OSError, ValueError):
        return []
    names = set()
    for entries in ((doc.get("hooks") or {}).values() if isinstance(doc, dict) else []):
        for entry in entries if isinstance(entries, list) else []:
            for h in (entry.get("hooks") or []) if isinstance(entry, dict) else []:
                cmd = h.get("command") if isinstance(h, dict) else None
                ms = _HOOK_RE.findall(cmd) if isinstance(cmd, str) else []
                if ms and ms[-1] != "hook-timer.py":
                    names.add(ms[-1])
    return sorted(names)


def percentile(sorted_values, pct):
    """Nearest-rank percentile over an already-sorted list; None if empty."""
    if not sorted_values:
        return None
    rank = max(1, int(math.ceil(pct / 100.0 * len(sorted_values))))
    return sorted_values[min(rank, len(sorted_values)) - 1]


def read_records(path, since_ts=None):
    """(records, malformed_count) across `path.1` (older) then `path`."""
    records, bad = [], 0
    for p in (path + ".1", path):
        try:
            fh = open(p, "r", encoding="utf-8", errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    bad += 1
                    continue
                if not isinstance(rec, dict) or not isinstance(rec.get("hook"), str):
                    bad += 1
                    continue
                if since_ts is not None:
                    try:
                        if float(rec.get("ts", 0)) < since_ts:
                            continue
                    except (TypeError, ValueError):
                        bad += 1
                        continue
                records.append(rec)
    return records, bad


def _num(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def _stats(recs, global_boot_p50):
    ms, boots, blocks, other = [], [], 0, 0
    for rec in recs:
        v = _num(rec.get("ms"))
        if v is not None:
            ms.append(v)
        b = _num(rec.get("boot_ms"))
        if b is not None:
            boots.append(b)
        rc = rec.get("exit")
        if rc == 2:
            blocks += 1
        elif rc not in (0, None):
            other += 1
    ms.sort()
    boots.sort()
    p50 = percentile(ms, 50)
    boot_p50 = percentile(boots, 50)
    use_boot = boot_p50 if boot_p50 is not None else global_boot_p50
    return {"fires": len(recs), "blocks": blocks, "other_nonzero": other,
            "p50_ms": p50, "p95_ms": percentile(ms, 95),
            "max_ms": ms[-1] if ms else None,
            "boot_n": len(boots), "boot_p50_ms": boot_p50,
            "est_total_ms": round(p50 + use_boot, 1)
            if p50 is not None and use_boot is not None else None}


def summarize(records):
    """(groups, events, global_boot_p50, global_boot_n)."""
    all_boots = sorted(b for b in (_num(r.get("boot_ms")) for r in records) if b is not None)
    gboot = percentile(all_boots, 50)
    by_group, by_event = {}, {}
    for rec in records:
        key = (str(rec.get("hook", "?")), str(rec.get("args", "")), str(rec.get("tool_name", "")))
        by_group.setdefault(key, []).append(rec)
        by_event.setdefault(str(rec.get("event", "")), []).append(rec)
    groups = [dict(hook=k[0], args=k[1], tool_name=k[2], **_stats(by_group[k], gboot))
              for k in sorted(by_group)]
    events = [dict(event=e, **_stats(by_event[e], gboot)) for e in sorted(by_event)]
    return groups, events, gboot, len(all_boots)


def _fmt(v):
    return "-" if v is None else ("%.1f" % v)


def render(groups, events, gboot, gboot_n, bad, path, zero=()):
    lines = ["hook timing: %s" % path]
    if not groups:
        lines.append("  (no records)")
    else:
        lines.append("  boot (spawn -> shim) p50: %s ms over %d sample(s); est_total = p50 + boot"
                     % (_fmt(gboot), gboot_n))
        lines.append("  %-30s %-14s %-18s %6s %6s %8s %8s %8s %9s" % (
            "hook", "args", "tool", "runs", "blocks", "p50ms", "p95ms", "maxms", "est_tot"))
        for g in groups:
            lines.append("  %-30s %-14s %-18s %6d %6d %8s %8s %8s %9s" % (
                g["hook"][:30], g["args"][:14] or "-", g["tool_name"][:18] or "-", g["fires"],
                g["blocks"], _fmt(g["p50_ms"]), _fmt(g["p95_ms"]), _fmt(g["max_ms"]),
                _fmt(g["est_total_ms"])))
        lines.append("")
        lines.append("  %-30s %6s %6s %8s %8s %8s" % ("event", "runs", "blocks", "p50ms",
                                                      "p95ms", "maxms"))
        for e in events:
            lines.append("  %-30s %6d %6d %8s %8s %8s" % (
                e["event"][:30] or "-", e["fires"], e["blocks"], _fmt(e["p50_ms"]),
                _fmt(e["p95_ms"]), _fmt(e["max_ms"])))
    if bad:
        lines.append("  (%d malformed line(s) skipped)" % bad)
    if zero:
        lines.append("  NOTE: wired hook(s) with zero records in this window: %s (a hook that "
                     "ends in os._exit(0), e.g. agent-model-tier-warn.py, is never timed)"
                     % ", ".join(zero))
    return "\n".join(lines)


def main(argv):
    path = DEFAULT_PATH
    since = None
    as_json = "--json" in argv
    if "--path" in argv:
        i = argv.index("--path")
        if i + 1 >= len(argv):
            sys.stderr.write("usage: --path FILE\n")
            return 2
        path = argv[i + 1]
    if "--hours" in argv:
        i = argv.index("--hours")
        try:
            since = time.time() - float(argv[i + 1]) * 3600.0
        except (IndexError, ValueError):
            sys.stderr.write("usage: --hours N\n")
            return 2
    settings = DEFAULT_SETTINGS
    if "--settings" in argv:
        i = argv.index("--settings")
        if i + 1 >= len(argv):
            sys.stderr.write("usage: --settings FILE\n")
            return 2
        settings = argv[i + 1]
    records, bad = read_records(path, since)
    groups, events, gboot, gboot_n = summarize(records)
    seen = set(str(r.get("hook", "")) for r in records)
    zero = [h for h in wired_hooks(settings) if h not in seen]
    if as_json:
        print(json.dumps({"path": path, "malformed": bad, "boot_p50_ms": gboot,
                          "boot_n": gboot_n, "groups": groups, "events": events,
                          "zero_record_hooks": zero},
                         indent=2, sort_keys=True))
    else:
        print(render(groups, events, gboot, gboot_n, bad, path, zero))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
