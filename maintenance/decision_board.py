"""Decision board: every open decision across every open Claude session, on one local page.

Writes to ~/.claude/ora-ops-panel/ (git-ignored, never leaves this computer):

  board.html      the page Gabriel keeps open (copied from decision_board.html)
  board-data.js   the data the page re-reads every few seconds
  board.json      the same data, for the Ops pane

Where a decision comes from, for each session that is not archived:

  dialog   an AskUserQuestion dialog that has no answer yet
  wrap-up  the question in the session's "next step" box (wrap_up's `ask`)
  text     questions in the session's final message, when it used neither of those (heuristic)
  pinned   post_decision pins (decisions/<session>.json, written by the ora-ops-panel mod)

The first three are read from the transcript, so a session needs no cooperation and a stopped
or crashed session keeps its question. They clear when Gabriel next writes in that session.
Pins clear only when settled or dismissed in that session (the mod). Archiving a session clears everything it asked.

Cowork sessions count as open only if active in the last 30 days: hundreds were never archived.

Session stores are read-only here. Files are re-read only when their mtime or size changes.

Usage:
  python decision_board.py                  # build now
  python decision_board.py --if-older 50    # build only if the board is older than 50 s
"""
import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import open_sessions_probe as probe  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "decision_board.html")
OUT_DIR = os.path.expanduser(os.path.join("~", ".claude", "ora-ops-panel"))

CACHE_VERSION = 5  # change it when extraction changes, so old results are not reused
META_HEAD_BYTES = 65_536
TAIL_BYTES = 400_000
DEEP_TAIL_BYTES = 4_000_000
LOCK_STALE_S = 180
MAX_TEXT_QUESTIONS = 6
COWORK_MAX_AGE_S = 30 * 86_400
UNLINKED_PIN_MAX_AGE_S = 3 * 86_400

HOST_ID = re.compile(r"^local_[0-9a-fA-F-]{8,64}$")
WRAP_UP = "mcp__ccd_turn__wrap_up"
HUMAN_ORIGINS = {"human", "composer", "bridge", "sdk", "unclassified"}
# The app puts notes in front of what Gabriel typed, inside the same record.
REMINDER = re.compile(r"<system-reminder>.*?(</system-reminder>|\Z)", re.DOTALL)
# Slash commands that change or inspect the session without saying anything to it. Any other
# command (a skill, a custom command) is a reply.
COMMAND = re.compile(r"<command-name>\s*/?([\w:-]+)")
SETTINGS_COMMANDS = {
    "model", "compact", "autocompact", "context", "cost", "usage", "status", "config", "permissions",
    "effort", "fast", "help", "hooks", "mcp", "memory", "agents", "theme", "vim", "plugin", "plugins",
    "reload-plugins", "rename", "export", "copy", "login", "logout", "doctor", "ops", "board",
    "output-style", "statusline", "tasks", "skills", "color", "add-dir", "ide", "release-notes"}
# Automated text that arrives in a user-role record.
AUTOMATED = re.compile(
    r"^\s*(<(task-notification|side-sessions-event|ci-monitor-event|"
    r"local-command|bash-input|bash-stdout|bash-stderr|scheduled-task|cross-session-message|agent-message|teammate-message)\b|"
    r"\[SYSTEM NOTIFICATION|\[Request interrupted|Another Claude session sent a message|"
    r"Caveat: The messages below|This session is being continued from a previous)",
    re.IGNORECASE)


def one_line(value, limit):
    text = re.sub(r"[\x00-\x1f\x7f\s]+", " ", value if isinstance(value, str) else "").strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "\u2026"


# ---------------------------------------------------------------- transcript -> decisions

def _human_origin(record):
    """Whether the engine's own stamp allows this to be Gabriel (no stamp: judge by the text)."""
    origin = record.get("origin")
    if not isinstance(origin, dict) or not origin.get("kind"):
        return True
    if origin["kind"] == "plugin":  # a button Gabriel pressed in the Ops pane
        return origin.get("name") == "ora-ops-panel" and origin.get("asUser") is True
    return origin["kind"] in HUMAN_ORIGINS


def _human_text(text):
    text = REMINDER.sub("", text).strip()
    command = COMMAND.search(text) if text.startswith("<command-") else None
    if command and command.group(1).lower() in SETTINGS_COMMANDS:
        return False
    return bool(text) and not AUTOMATED.match(text)


def is_human(entry):
    """True when this record is something Gabriel wrote, not a tool result or an automated turn."""
    if entry.get("isMeta") or entry.get("isCompactSummary") or not _human_origin(entry):
        return False
    content = (entry.get("message") or {}).get("content")
    if probe._blocks(content, "tool_result"):
        return False
    return bool(probe._blocks(content, "image")) or _human_text(probe._text_of(content))


def is_human_queued(entry):
    """A message Gabriel typed while a turn was running is stored as an attachment."""
    att = entry.get("attachment")
    if not isinstance(att, dict) or att.get("type") != "queued_command" or att.get("isMeta"):
        return False
    if att.get("commandMode") not in (None, "prompt") or not _human_origin(att):
        return False
    prompt = att.get("prompt")
    return _human_text(prompt if isinstance(prompt, str) else probe._text_of(prompt))


def _epoch_ms(entry):
    stamp = entry.get("timestamp") or entry.get("_audit_timestamp")
    if not isinstance(stamp, str):
        return 0
    try:
        from datetime import datetime
        return int(datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return 0


def _labels(items):
    out = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict):
            label = one_line(item.get("label") or str(item.get("action") or "").replace("_", " "), 80)
            if label:
                out.append(label)
    return out[:4]


def text_questions(text):
    """What a message asks: every sentence ending in "?", or failing that a closing offer."""
    plain = re.sub(r"```.*?(```|\Z)", " ", text, flags=re.DOTALL)
    plain = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", plain)
    plain = re.sub(r"^\s*(?:>.*|[-*+]\s+|\d+[.)]\s+|#+\s+)", "", plain, flags=re.MULTILINE)
    plain = re.sub(r"[*`]+", "", plain)
    parts = [p.strip() for p in re.split(r"(?<=[.?!:])\s+|\n+", plain) if p.strip()]
    asks = [p for p in parts if p.endswith("?") and len(p) >= 12]
    if not asks and probe._ends_as_question(text):
        asks = [p for p in parts[-4:] if probe.OFFER_PHRASES.search(p)][-1:]
    return [one_line(p, 400) for p in dict.fromkeys(asks)][-MAX_TEXT_QUESTIONS:]


def _key(question):
    return re.sub(r"[\W_]+", " ", question.lower()).strip()


def extract(entries):
    """Transcript records -> (open decisions, whether a human message was seen)."""
    dialogs, wraps, final_text, saw_human = {}, {}, None, False
    for e in entries:
        if not isinstance(e, dict) or e.get("isSidechain"):
            continue
        kind = e.get("type")
        if kind == "attachment":
            if is_human_queued(e):
                dialogs, wraps, final_text, saw_human = {}, {}, None, True
            continue
        if kind not in ("user", "assistant") or not isinstance(e.get("message"), dict):
            continue
        content = e["message"].get("content")
        if kind == "user":
            for block in probe._blocks(content, "tool_result"):
                for d in dialogs.pop(block.get("tool_use_id"), []):
                    if block.get("is_error"):
                        continue  # the dialog failed: nobody answered
                    wraps.pop(_key(d["question"]), None)  # the same question, now answered
            if is_human(e):
                dialogs, wraps, final_text, saw_human = {}, {}, None, True
            continue
        at = _epoch_ms(e)
        text = probe._text_of(content).strip()
        if text:
            final_text = (text, at)
        for block in probe._blocks(content, "tool_use"):
            name, data = block.get("name"), block.get("input")
            if not isinstance(data, dict):
                continue
            if name == "AskUserQuestion":
                qs = data.get("questions")
                qs = [q for q in qs if isinstance(q, dict)] if isinstance(qs, list) else []
                dialogs[block.get("id")] = [
                    {"source": "dialog", "blocked": True, "at": at, "context": "",
                     "question": one_line(q.get("question"), 400), "options": _labels(q.get("options"))}
                    for q in qs if one_line(q.get("question"), 400)]
            elif name == WRAP_UP and one_line(data.get("ask"), 400):
                # Only Gabriel's reply settles a question: neither a later wrap-up without one
                # nor a later, different question does.
                wraps[_key(one_line(data["ask"], 400))] = {"source": "wrap-up", "blocked": data.get("blocked") is True, "at": at,
                        "question": one_line(data["ask"], 400), "options": _labels(data.get("actions")),
                        "context": one_line(data.get("recap"), 400)}
            if name != WRAP_UP:
                final_text = None  # the turn went on: that text was not its last word
    out = [d for group in dialogs.values() for d in group]
    out.extend(wraps.values())
    if not out and final_text:
        out = [{"source": "text", "blocked": False, "at": final_text[1], "context": "",
                "question": q, "options": []} for q in text_questions(final_text[0])]
    return out, saw_human


def _read_tail(path, nbytes):
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        offset = max(0, size - nbytes)
        f.seek(offset)
        # Not splitlines(): JSON may hold U+2028 and the like unescaped inside a record.
        lines = f.read().decode("utf-8", errors="replace").split("\n")
    return (lines[1:] if offset and lines else lines), offset == 0


def read_transcript(path):
    lines, whole = _read_tail(path, TAIL_BYTES)
    found, saw_human = extract(probe._parse_jsonl(lines))
    if not saw_human and not whole:
        # The last reply is further back than the tail: a question could be too.
        lines, _ = _read_tail(path, DEEP_TAIL_BYTES)
        found, _ = extract(probe._parse_jsonl(lines))
    return found


# ---------------------------------------------------------------- stores

def _iter_meta(store):
    """(path, stat) of every session record; the layout is <account>/<org>/local_*.json."""
    for account in os.scandir(store):
        if not account.is_dir():
            continue
        for org in os.scandir(account.path):
            if not org.is_dir():
                continue
            for f in os.scandir(org.path):
                if f.name.startswith("local_") and f.name.endswith(".json") and f.is_file():
                    yield f.path, f.stat()


def _load_meta(path):
    """The few scalars needed, from the head of the record where possible (records run ~540 KB)."""
    with open(path, "rb") as f:
        head = f.read(META_HEAD_BYTES).decode("utf-8", errors="replace")
    cut = head.find('"remoteMcpServersConfig"')
    text = head[:cut] if cut > 0 else head
    if probe._grab_bool(text, "isArchived") is None or not probe._grab_str(text, "title"):
        return probe._load_meta_lite(path)
    return {"sessionId": probe._grab_str(text, "sessionId"),
            "cliSessionId": probe._grab_str(text, "cliSessionId"),
            "cwd": probe._grab_str(text, "cwd"), "title": probe._grab_str(text, "title"),
            "lastActivityAt": probe._grab_int(text, "lastActivityAt"),
            "isArchived": probe._grab_bool(text, "isArchived")}


def _stamp(st):
    return [st.st_mtime_ns, st.st_size]


def scan_sessions(stores, old_cache, warnings, now=None):
    """Open sessions with their transcript decisions, plus the refreshed cache."""
    now = time.time() if now is None else now
    metas, transcripts, sessions = {}, {}, []
    for store, surface in stores:
        if not os.path.isdir(store):
            continue
        for path, st in _iter_meta(store):
            stamp = _stamp(st)
            hit = old_cache.get("metas", {}).get(path)
            try:
                meta = hit["meta"] if hit and hit["stamp"] == stamp else _load_meta(path)
            except OSError:
                meta = hit["meta"] if hit else None
            if not meta:
                warnings.append(f"session record unreadable: {os.path.basename(path)}")
                continue
            metas[path] = {"stamp": stamp, "meta": meta}
            if meta.get("isArchived"):
                continue
            if surface == "COWORK" and now - (meta.get("lastActivityAt") or 0) / 1000 > COWORK_MAX_AGE_S:
                continue
            title = one_line(meta.get("title") or "(untitled)", 140)
            tpath = (hit or {}).get("tpath")
            if surface == "CODE" and os.path.basename(tpath or "") != f"{meta.get('cliSessionId')}.jsonl":
                tpath = None  # /clear moved this session to a new transcript
            if not tpath or not os.path.exists(tpath):
                tpath = (probe._cc_transcript(meta) if surface == "CODE"
                         else os.path.join(path[:-5], "audit.jsonl"))
            found = []
            if tpath and os.path.exists(tpath):
                metas[path]["tpath"] = tpath
                try:
                    tstamp = _stamp(os.stat(tpath))
                    seen = old_cache.get("transcripts", {}).get(tpath)
                    if seen and seen["stamp"] == tstamp:
                        transcripts[tpath] = seen
                    else:
                        transcripts[tpath] = {"stamp": tstamp, "found": read_transcript(tpath)}
                    found = transcripts[tpath]["found"]
                except Exception as err:  # one bad file must never stop the whole board
                    warnings.append(f"transcript unreadable ({type(err).__name__}): {title}")
            sessions.append({"id": meta.get("sessionId") or "", "cliId": meta.get("cliSessionId") or "",
                             "title": title, "surface": surface, "decisions": list(found)})
    return sessions, {"version": CACHE_VERSION, "metas": metas, "transcripts": transcripts}


def _read_pin_file(path):
    with open(path, encoding="utf-8") as h:
        data = json.load(h)
    found = []
    for d in data["decisions"]:
        if not isinstance(d, dict) or d.get("outcome"):
            continue
        question, options, at = one_line(d.get("question"), 400), d.get("options"), d.get("postedAt")
        options = [one_line(o, 80) for o in options if isinstance(o, str)] if isinstance(options, list) else []
        if question:
            found.append({"source": "pinned", "blocked": False, "question": question,
                          "options": [o for o in options if o][:4], "context": one_line(d.get("context"), 400),
                          "at": int(at) if isinstance(at, (int, float)) and 0 < at < 1e15 else 0})
    return {"label": one_line(data.get("label"), 80), "mtime": os.path.getmtime(path), "decisions": found}


def read_pins(directory, warnings):
    """cliSessionId -> {label, mtime, decisions}. Pin files are untrusted."""
    pins = {}
    if not os.path.isdir(directory):
        return pins
    for f in os.scandir(directory):
        # A file with no pins is ~150 bytes; the shortest possible pin adds more than 60.
        if not f.name.endswith(".json") or f.stat().st_size < 160:
            continue
        try:
            pin = _read_pin_file(f.path)
        except Exception as err:  # one bad file must never stop the whole board
            warnings.append(f"pin file unreadable ({type(err).__name__}): {f.name}")
            continue
        if pin["decisions"]:
            pins[f.name[:-5]] = pin
    return pins


def assemble(sessions, pins, tracker, warnings, now=None):
    now = time.time() if now is None else now
    pins, groups = dict(pins), []
    for s in sessions:
        decisions = list(s["decisions"])
        seen = {_key(d["question"]) for d in decisions}
        for d in pins.pop(s["cliId"], {}).get("decisions", []):
            if _key(d["question"]) not in seen:
                seen.add(_key(d["question"]))
                decisions.append(d)
        if decisions:
            link = (f"claude://claude.ai/epitaxy/{s['id']}"
                    if s["surface"] == "CODE" and HOST_ID.match(s["id"]) else "")
            groups.append({"id": s["id"], "cliId": s["cliId"], "title": s["title"],
                           "surface": s["surface"], "link": link, "decisions": decisions})
    for cli_id, p in pins.items():
        # Not an open desktop session: archived, or run in a terminal. Show only fresh ones.
        if p.get("archived") or now - p["mtime"] > UNLINKED_PIN_MAX_AGE_S:
            continue
        groups.append({"id": "", "cliId": cli_id, "title": p["label"] or cli_id[:8],
                       "surface": "TERMINAL", "link": "", "decisions": p["decisions"]})
    for g in groups:
        g["decisions"].sort(key=lambda d: (not d["blocked"], -d["at"]))
    groups.sort(key=lambda g: (not any(d["blocked"] for d in g["decisions"]),
                               -max(d["at"] for d in g["decisions"])))
    return {"builtAt": int(now * 1000), "openSessions": len(sessions),
            "count": sum(len(g["decisions"]) for g in groups),
            "sessions": groups, "tracker": tracker, "warnings": warnings[:20]}


def read_tracker(path):
    """Standing items, as the mod last lifted them from the open-items tracker."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        items = [{k: one_line(i.get(k), 400) for k in ("oi", "opened", "title", "ask")}
                 for i in data["items"] if isinstance(i, dict)]
        return {"items": items, "at": int(data.get("fetchedAt") or 0), "error": one_line(data.get("error"), 200)}
    except FileNotFoundError:
        return {"items": [], "at": 0, "error": "not read yet"}
    except (OSError, ValueError, KeyError, TypeError):
        return {"items": [], "at": 0, "error": "tracker snapshot unreadable"}


# ---------------------------------------------------------------- output

def write_atomic(path, text):
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    for attempt in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # Windows: a reader has it open for a moment
            if attempt == 9:
                raise
            time.sleep(0.1)


def acquire(lock):
    """True when this process holds the build lock. A lock older than LOCK_STALE_S is a dead build."""
    for _ in range(2):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) < LOCK_STALE_S:
                    return False
                os.remove(lock)
            except FileNotFoundError:
                pass
    return False


def _age(path):
    try:
        return time.time() - os.path.getmtime(path)
    except OSError:
        return float("inf")


def build(out_dir, stores):
    warnings = []
    cache_path = os.path.join(out_dir, "board-cache.json")
    try:
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)
        if cache.get("version") != CACHE_VERSION:
            cache = {}
    except (OSError, ValueError):
        cache = {}
    if not any(os.path.isdir(s) for s, _ in stores):
        warnings.append("No Claude session store was found, so this board is not complete.")
    try:
        sessions, cache = scan_sessions(stores, cache, warnings)
    except Exception:  # a cache of the wrong shape: read everything afresh
        warnings.clear()
        sessions, cache = scan_sessions(stores, {}, warnings)
    pins = read_pins(os.path.join(out_dir, "decisions"), warnings)
    archived = {m["meta"].get("cliSessionId") for m in cache["metas"].values() if m["meta"].get("isArchived")}
    for cli_id in pins:
        pins[cli_id]["archived"] = cli_id in archived
    board = assemble(sessions, pins, read_tracker(os.path.join(out_dir, "tracker.json")), warnings)
    data = json.dumps(board)
    write_atomic(cache_path, json.dumps(cache))
    write_atomic(os.path.join(out_dir, "board.json"), data)
    with open(TEMPLATE, encoding="utf-8") as f:
        page = f.read()
    page_path = os.path.join(out_dir, "board.html")
    try:
        with open(page_path, encoding="utf-8") as f:
            current = f.read()
    except OSError:
        current = None
    if current != page:
        write_atomic(page_path, page)
    write_atomic(os.path.join(out_dir, "board-data.js"), f"window.ORA_BOARD = {data};\n")
    return board


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--if-older", type=float, default=0, help="skip when the board is newer than this many seconds")
    ap.add_argument("--out", default=OUT_DIR)
    args = ap.parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    data_js = os.path.join(args.out, "board-data.js")
    lock, again = os.path.join(args.out, "board.lock"), os.path.join(args.out, "board.again")
    if args.if_older and _age(data_js) < args.if_older:
        print("fresh")
        return 0
    if not acquire(lock):
        if not args.if_older:
            # Something changed during another session's build: have that build run once more.
            with open(again, "w", encoding="utf-8"):
                pass
        print("busy")
        return 0
    stores = [(probe.CC_STORE, "CODE"), (probe.LAMS_STORE, "COWORK")]
    try:
        for _ in range(3):
            if os.path.exists(again):
                os.remove(again)
            board = build(args.out, stores)
            if not os.path.exists(again):
                break
    finally:
        try:
            os.remove(lock)
        except FileNotFoundError:
            pass
    print(f"built: {board['count']} open decision(s) in {len(board['sessions'])} of "
          f"{board['openSessions']} open session(s); {len(board['warnings'])} warning(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
