#!/usr/bin/env python3
"""Decides whether ora-cc-snapshot-refresh emails about data-quality warnings.

Gabriel ruling 2026-12-14: email only when a warning is new or its content changed; the
full list still goes to Notion every run.

Usage:
  python dq-warn-gate.py check  <snapshot.json> <baseline.json>
  python dq-warn-gate.py commit <snapshot.json> <baseline.json> <digest from check>

The baseline holds the warnings Gabriel has already been emailed. It is NOT the previous
snapshot: ora-lease-snapshot-refresh rewrites the same snapshot between runs, so a warning
that first appeared there would be in the previous snapshot without ever being emailed.

check prints, and exits 0 when it could read the snapshot:
  BASELINE: ok|missing|unreadable (<why>)
  NEW / CHANGED / KNOWN / RESOLVED <json of the flag>
  COUNTS: new=<n> changed=<n> known=<n> resolved=<n>
  DIGEST: <sha256 of this run's warnings>
  VERDICT: email|quiet
A warning that is gone is dropped from the baseline by check itself, so it emails again if it
returns even when this run's email fails and nothing is committed. Dropping can only cause more
email. A missing or unreadable baseline makes every warning NEW. Exit 2 and no VERDICT means the
snapshot could not be judged; the caller must email, never treat it as quiet.

commit replaces the baseline with this snapshot's warnings. Run it only after the email was
sent (exit 0) or the verdict was quiet. It refuses (exit 2, baseline untouched) when the
snapshot's warnings no longer match the digest, so a later write is never marked as seen.

A flag counts unless its severity is exactly "info". The only text ignored in a comparison
is an elapsed-day counter ("12d ago"), which moves every day with no change in the
workbook. The baseline holds tenant names: keep it under the gitignored data/ folder of
oxford-command-center, never in a tracked path.
"""
import hashlib
import json
import os
import re
import sys
from collections import Counter

ELAPSED = re.compile(r'\b\d+d ago\b')
FIELDS = ('entity', 'field', 'issue', 'rawValue', 'severity')


def warnings_of(doc):
    """Non-info flags of a snapshot, in file order. Raises ValueError on a malformed one."""
    if not isinstance(doc, dict) or not isinstance(doc.get('dataQuality'), list):
        raise ValueError('dataQuality is missing or not a list')
    out = []
    for f in doc['dataQuality']:
        if not isinstance(f, dict):
            raise ValueError('a dataQuality entry is not an object')
        if f.get('severity') != 'info':
            out.append({k: f.get(k) for k in FIELDS})
    return out


def key(flag):
    """Identity of a flag's full content, minus the elapsed-day counter."""
    parts = [flag.get(k) for k in FIELDS]
    if isinstance(flag.get('issue'), str):
        parts[FIELDS.index('issue')] = ELAPSED.sub('#d ago', flag['issue'])
    return json.dumps(parts, sort_keys=True)


def place(flag):
    return json.dumps([flag.get('entity'), flag.get('field')])


def digest(flags):
    return hashlib.sha256('\n'.join(sorted(key(f) for f in flags)).encode('utf-8')).hexdigest()


def load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def load_baseline(path):
    """Return (flags, status). Anything wrong yields no flags, so every warning is new."""
    try:
        doc = load_json(path)
        flags = doc['warnings']
        if not isinstance(flags, list) or not all(isinstance(f, dict) for f in flags):
            raise ValueError('warnings is not a list of objects')
        return flags, 'ok'
    except FileNotFoundError:
        return [], 'missing'
    except (OSError, ValueError, KeyError, TypeError) as e:
        return [], f'unreadable ({type(e).__name__})'


def classify(flags, baseline):
    """Split into new / changed / known / resolved, counting identical flags separately.
    Changed = same entity and field as a baseline flag that is gone, different content."""
    seen = Counter(key(f) for f in baseline)
    now = Counter(key(f) for f in flags)
    resolved = []
    for f in baseline:
        if now[key(f)] > 0:
            now[key(f)] -= 1
        else:
            resolved.append(f)
    gone_places = {place(f) for f in resolved}
    out = {'NEW': [], 'CHANGED': [], 'KNOWN': [], 'RESOLVED': []}
    for f in flags:
        if seen[key(f)] > 0:
            seen[key(f)] -= 1
            out['KNOWN'].append(f)
        elif place(f) in gone_places:
            out['CHANGED'].append(f)
        else:
            out['NEW'].append(f)
    moved = {place(f) for f in out['CHANGED']}
    out['RESOLVED'] = [f for f in resolved if place(f) not in moved]
    return out


def write_baseline(path, flags):
    tmp = f'{path}.{os.getpid()}.tmp'
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'warnings': flags}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def check(snapshot, baseline_path):
    flags = warnings_of(load_json(snapshot))
    baseline, status = load_baseline(baseline_path)
    groups = classify(flags, baseline)
    if status == 'ok' and len(groups['KNOWN']) < len(baseline):
        write_baseline(baseline_path, groups['KNOWN'])
    print(f'BASELINE: {status}')
    for label in ('NEW', 'CHANGED', 'KNOWN', 'RESOLVED'):
        for f in groups[label]:
            print(f'{label} {json.dumps(f, ensure_ascii=False)}')
    print('COUNTS: ' + ' '.join(f'{k.lower()}={len(v)}' for k, v in groups.items()))
    print(f'DIGEST: {digest(flags)}')
    print('VERDICT: ' + ('email' if groups['NEW'] or groups['CHANGED'] else 'quiet'))
    return 0


def commit(snapshot, baseline_path, expected):
    flags = warnings_of(load_json(snapshot))
    if digest(flags) != expected:
        raise ValueError('the snapshot changed since check; baseline left as it was')
    write_baseline(baseline_path, flags)
    print(f'COMMITTED: {len(flags)} warnings')
    return 0


def main(argv):
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        if len(argv) == 4 and argv[1] == 'check':
            return check(argv[2], argv[3])
        if len(argv) == 5 and argv[1] == 'commit':
            return commit(argv[2], argv[3], argv[4])
    except Exception as e:  # no verdict: the caller emails
        print(f'GATE ERROR: {type(e).__name__}: {e}', file=sys.stderr)
        return 2
    print('usage: dq-warn-gate.py check|commit <snapshot> <baseline> [digest]', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
