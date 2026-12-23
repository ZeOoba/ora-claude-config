"""Tests for the decision board builder. Every path is a temp folder; no real session is read."""
import json
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import os
import tempfile
import time
import unittest

import decision_board as db

TS = "2026-12-22T10:00:00.000Z"


def human(text="ok do it", **extra):
    return {"type": "user", "origin": {"kind": "human"}, "message": {"role": "user", "content": text}, **extra}


def tool(name, data, tid="t1"):
    return {"type": "assistant", "timestamp": TS, "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": tid, "name": name, "input": data}]}}


def result(tid="t1"):
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": tid, "content": "ok"}]}}


def says(text):
    return {"type": "assistant", "timestamp": TS, "message": {"role": "assistant", "content": [
        {"type": "text", "text": text}]}}


def wrap(ask=None, blocked=False, labels=("Merge", "Hold")):
    data = {"recap": "Done."}
    if ask:
        data.update(ask=ask, blocked=blocked, actions=[{"label": x} for x in labels])
    return tool(db.WRAP_UP, data, "w1")


def dialog(question="Which one?", tid="q1"):
    return tool("AskUserQuestion", {"questions": [
        {"question": question, "options": [{"label": "A (Recommended)"}, {"label": "B"}]}]}, tid)


def questions(*entries):
    return [d["question"] for d in db.extract(entries)[0]]


class Extract(unittest.TestCase):
    def test_wrap_up_question_is_open_with_its_options(self):
        found, _ = db.extract([human(), wrap("Merge PR 5?", blocked=True), result("w1"), says("All done.")])
        self.assertEqual([(d["question"], d["options"], d["blocked"], d["source"]) for d in found],
                         [("Merge PR 5?", ["Merge", "Hold"], True, "wrap-up")])
        self.assertGreater(found[0]["at"], 0)

    def test_reply_clears_it(self):
        self.assertEqual(questions(wrap("Merge?"), human()), [])

    def test_reply_behind_an_app_note_still_clears_it(self):
        self.assertEqual(questions(wrap("Merge?"), human("<system-reminder>note</system-reminder>\nyes")), [])

    def test_an_app_note_alone_does_not(self):
        self.assertEqual(questions(wrap("Merge?"), human("<system-reminder>note</system-reminder>")), ["Merge?"])

    def test_automated_messages_do_not_clear_it(self):
        for origin in ("task-notification", "peer", "scheduled-trigger", "peer-send-message"):
            self.assertEqual(questions(wrap("Merge?"), human("news", origin={"kind": origin})), ["Merge?"], origin)
        self.assertEqual(questions(wrap("Merge?"), human("<task-notification>x", origin=None)), ["Merge?"])
        self.assertEqual(questions(wrap("Merge?"), human("x", isMeta=True)), ["Merge?"])

    def test_ops_pane_press_clears_it_but_another_plugin_does_not(self):
        press = {"kind": "plugin", "name": "ora-ops-panel", "asUser": True}
        self.assertEqual(questions(wrap("Merge?"), human("x", origin=press)), [])
        self.assertEqual(questions(wrap("Merge?"), human("x", origin={**press, "name": "other"})), ["Merge?"])

    def test_message_typed_mid_turn_clears_it(self):
        def queued(kind, mode="prompt"):
            return {"type": "attachment", "attachment": {"type": "queued_command", "commandMode": mode,
                                                         "origin": {"kind": kind}, "prompt": "go ahead"}}
        self.assertEqual(questions(wrap("Merge?"), queued("human")), [])
        self.assertEqual(questions(wrap("Merge?"), queued("task-notification", "task-notification")), ["Merge?"])

    def test_later_wrap_up_without_a_question_keeps_the_unanswered_one(self):
        self.assertEqual(questions(wrap("Merge?"), human("n", origin={"kind": "peer"}), wrap()), ["Merge?"])

    def test_every_unanswered_question_is_kept_once(self):
        self.assertEqual(questions(wrap("Merge?"), wrap("Deploy?"), wrap("Merge?")), ["Merge?", "Deploy?"])
        self.assertEqual(questions(wrap("Merge?"), human(), wrap("Deploy?")), ["Deploy?"])

    def test_settings_commands_are_not_replies_but_skills_are(self):
        def command(name):
            return human(f"<command-message>{name}</command-message>\n<command-name>/{name}</command-name>")
        self.assertEqual(questions(wrap("Merge?"), command("model")), ["Merge?"])
        self.assertEqual(questions(wrap("Merge?"), human("<command-name>/compact</command-name>")), ["Merge?"])
        self.assertEqual(questions(wrap("Merge?"), command("merge-ready")), [])

    def test_shell_command_is_not_a_reply(self):
        self.assertEqual(questions(wrap("Merge?"), human("<bash-input>ls</bash-input>")), ["Merge?"])

    def test_answered_dialog_settles_the_same_wrap_up_question_only(self):
        self.assertEqual(questions(wrap("Merge?"), wrap("Deploy?"), dialog("Merge?"), result("q1")), ["Deploy?"])

    def test_failed_dialog_settles_nothing(self):
        failed = result("q1")
        failed["message"]["content"][0]["is_error"] = True
        self.assertEqual(questions(wrap("Merge?"), dialog("Merge?"), failed), ["Merge?"])

    def test_non_latin_questions_stay_distinct(self):
        self.assertEqual(len(questions(wrap("\u05d0\u05d1?"), wrap("\u05d2\u05d3?"))), 2)

    def test_dialog_open_until_its_result(self):
        self.assertEqual(questions(dialog()), ["Which one?"])
        self.assertEqual(questions(dialog(), result("q1")), [])
        self.assertEqual(questions(dialog(), result("other")), ["Which one?"])

    def test_text_question_only_when_it_is_the_last_word(self):
        self.assertEqual(questions(says("Built it.\n\nShould I merge it now?")), ["Should I merge it now?"])
        self.assertEqual(questions(says("Should I look? Yes."), tool("Bash", {})), [])
        self.assertEqual(questions(says("All finished.")), [])

    def test_every_question_in_the_final_message_is_kept(self):
        text = ("Audit done.\n\n1. Should I list **Unit Z**? It is vacant.\n"
                "2. Which phone number goes on the ads?\n\n> Quoted: is this ours?\n\n"
                "```\nwhat is x?\n```\nWhy? Files are in [the folder](C:/a?b).")
        self.assertEqual(questions(says(text)),
                         ["Should I list Unit Z?", "Which phone number goes on the ads?"])

    def test_closing_offer_without_a_question_mark(self):
        self.assertEqual(questions(says("It is staged. Let me know which route you want.")),
                         ["Let me know which route you want."])

    def test_structured_question_wins_over_text(self):
        self.assertEqual(questions(wrap("Merge?"), says("Want me to merge?")), ["Merge?"])

    def test_subagent_records_and_junk_are_ignored(self):
        self.assertEqual(questions({**wrap("Merge?"), "isSidechain": True}, None, 5, {"type": "user"}), [])
        self.assertEqual(questions(tool("AskUserQuestion", {"questions": 3}), tool(db.WRAP_UP, {"ask": 5})), [])


class Pins(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def pin(self, name, decisions):
        with open(os.path.join(self.dir, name + ".json"), "w", encoding="utf-8") as f:
            json.dump({"sessionId": name.ljust(36, "0"), "label": "proj · 0123abcd", "updatedAt": 1, "decisions": decisions}, f)

    def test_malformed_pins_are_dropped_and_reported(self):
        self.pin("good", [{"id": "d1", "question": "Ship it?", "options": ["Yes", 5], "postedAt": 9}])
        self.pin("odd", [{"id": "d1", "question": {"a": "x" * 200}, "options": "no"}, 7])
        with open(os.path.join(self.dir, "torn.json"), "w") as f:
            f.write("{" + "x" * 300)
        warnings = []
        pins = db.read_pins(self.dir, warnings)
        self.assertEqual(list(pins), ["good"])
        self.assertEqual(pins["good"]["decisions"][0]["options"], ["Yes"])
        self.assertEqual(warnings, ["pin file unreadable (JSONDecodeError): torn.json"])

    def test_hostile_shapes_never_raise(self):
        pad = "x" * 200
        for n, raw in enumerate((f'["{pad}"]', f'{{"decisions": 5, "label": "{pad}"}}',
                                 f'{{"decisions": [{{"question": "Q{pad}", "options": 5, "postedAt": 1e999}}]}}')):
            with open(os.path.join(self.dir, f"h{n}.json"), "w") as f:
                f.write(raw)
        warnings = []
        pins = db.read_pins(self.dir, warnings)
        self.assertEqual([(d["options"], d["at"]) for d in pins["h2"]["decisions"]], [([], 0)])
        self.assertEqual(len(warnings), 2)

    def test_shortest_real_pin_is_not_skipped_by_the_size_filter(self):
        with open(os.path.join(self.dir, "a.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"sessionId": "0" * 36, "label": "a", "updatedAt": 1700000000000, "decisions": [
                {"id": "dmxz643nhg6sr", "question": "Q?", "options": ["A"], "postedAt": 1700000000000}]}, indent=1))
        self.assertIn("a", db.read_pins(self.dir, []))


class Assemble(unittest.TestCase):
    D = {"source": "wrap-up", "blocked": False, "question": "Merge?", "options": [], "context": "", "at": 5}

    def session(self, **kw):
        return {"id": "local_00000000-0000-4000-8000-000000000001", "cliId": "c1", "title": "T",
                "surface": "CODE", "decisions": [self.D], **kw}

    def board(self, sessions, pins=None):
        return db.assemble(sessions, pins or {}, {"items": []}, [], now=1000)

    def test_link_and_duplicate_pin(self):
        pins = {"c1": {"label": "p", "mtime": 999, "decisions": [{**self.D, "source": "pinned", "question": "merge"}]}}
        b = self.board([self.session()], pins)
        self.assertEqual(b["count"], 1)
        self.assertEqual(b["sessions"][0]["link"],
                         "claude://claude.ai/epitaxy/local_00000000-0000-4000-8000-000000000001")

    def test_unsafe_id_gets_no_link(self):
        self.assertEqual(self.board([self.session(id="local_x/../../evil?q=1")])["sessions"][0]["link"], "")

    def test_blocked_sessions_come_first(self):
        b = self.board([self.session(title="new", decisions=[{**self.D, "at": 9}]),
                        self.session(title="stuck", decisions=[{**self.D, "blocked": True, "at": 1}])])
        self.assertEqual([g["title"] for g in b["sessions"]], ["stuck", "new"])

    def test_pins_of_archived_or_long_gone_sessions_are_left_out(self):
        p = {"label": "p", "decisions": [self.D]}
        b = self.board([], {"a": {**p, "mtime": 999, "archived": True},
                            "b": {**p, "mtime": 1000 - db.UNLINKED_PIN_MAX_AGE_S - 1},
                            "c": {**p, "mtime": 999}})
        self.assertEqual([g["cliId"] for g in b["sessions"]], ["c"])


class Build(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.store, self.out = os.path.join(self.root, "store"), os.path.join(self.root, "out")
        os.makedirs(os.path.join(self.store, "acct", "org"))
        os.makedirs(self.out)
        self.projects, db.probe.PROJECTS_DIR = db.probe.PROJECTS_DIR, os.path.join(self.root, "projects")
        self.addCleanup(setattr, db.probe, "PROJECTS_DIR", self.projects)

    def session(self, n, entries, archived=False, title="Session"):
        host = f"local_0000000{n}-aaaa"
        meta = {"sessionId": host, "cliSessionId": f"cli{n}", "cwd": "C:\\x", "title": f"{title} {n}",
                "lastActivityAt": 5, "isArchived": archived, "remoteMcpServersConfig": ["x" * 90_000]}
        with open(os.path.join(self.store, "acct", "org", host + ".json"), "w", encoding="utf-8") as f:
            json.dump(meta, f)
        folder = os.path.join(db.probe.PROJECTS_DIR, "C--x")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"cli{n}.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            f.writelines(json.dumps(e) + "\n" for e in entries)
        return path

    def build(self):
        return db.build(self.out, [(self.store, "CODE")])

    def test_end_to_end_then_reply_then_archive(self):
        path = self.session(1, [human(), wrap("Merge?")])
        self.session(2, [human(), wrap("Old?")], archived=True)
        b = self.build()
        self.assertEqual((b["count"], b["openSessions"], b["warnings"]), (1, 1, []))
        with open(os.path.join(self.out, "board-data.js"), encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("window.ORA_BOARD = {"))
        self.assertTrue(os.path.exists(os.path.join(self.out, "board.html")))
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(human()) + "\n")
        self.assertEqual(self.build()["count"], 0)
        self.session(1, [human(), wrap("Again?")])
        self.assertEqual(self.build()["count"], 1)
        self.session(1, [human(), wrap("Again?")], archived=True)
        self.assertEqual(self.build()["count"], 0)

    def test_unchanged_transcripts_are_not_read_again(self):
        self.session(1, [human(), wrap("Merge?")])
        self.build()
        real, db.read_transcript = db.read_transcript, None  # calling it would raise
        self.addCleanup(setattr, db, "read_transcript", real)
        self.assertEqual(self.build()["count"], 1)

    def test_question_further_back_than_the_tail_is_found(self):
        noise = human("n" * 1000, origin={"kind": "task-notification"})
        self.session(1, [human(), wrap("Merge?")] + [noise] * 600)
        self.assertEqual(self.build()["count"], 1)

    def test_cowork_sessions_count_only_while_recent(self):
        folder = os.path.join(self.store, "acct", "org")
        for n, last in ((1, time.time() * 1000), (2, (time.time() - db.COWORK_MAX_AGE_S - 60) * 1000)):
            with open(os.path.join(folder, f"local_{n}.json"), "w", encoding="utf-8") as f:
                json.dump({"sessionId": f"local_{n}", "title": f"cw {n}", "lastActivityAt": int(last),
                           "isArchived": False}, f)
            os.makedirs(os.path.join(folder, f"local_{n}"))
            with open(os.path.join(folder, f"local_{n}", "audit.jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps(says("Which route do you want?")) + "\n")
        b = db.build(self.out, [(self.store, "COWORK")])
        self.assertEqual([(g["title"], g["link"]) for g in b["sessions"]], [("cw 1", "")])

    def test_corrupt_cache_is_rebuilt(self):
        self.session(1, [human(), wrap("Merge?")])
        with open(os.path.join(self.out, "board-cache.json"), "w") as f:
            f.write("{nope")
        self.assertEqual(self.build()["count"], 1)

    def test_cache_of_the_wrong_shape_is_rebuilt(self):
        self.session(1, [human(), wrap("Merge?")])
        with open(os.path.join(self.out, "board-cache.json"), "w") as f:
            json.dump({"version": db.CACHE_VERSION, "metas": [], "transcripts": 7}, f)
        self.assertEqual(self.build()["count"], 1)

    def test_one_unreadable_transcript_does_not_stop_the_rest(self):
        self.session(1, [human(), wrap("Merge?")])
        self.session(2, [human(), wrap("Bad?")])
        real = db.read_transcript
        self.addCleanup(setattr, db, "read_transcript", real)
        db.read_transcript = lambda p: real(p) if "cli1" in p else 1 / 0
        b = self.build()
        self.assertEqual((b["count"], b["warnings"]), (1, ["transcript unreadable (ZeroDivisionError): Session 2"]))

    def test_new_transcript_after_clear_is_followed(self):
        self.session(1, [human(), wrap("Old?")])
        self.build()
        path = self.session(2, [human(), wrap("New?")])
        folder = os.path.join(self.store, "acct", "org")
        with open(os.path.join(folder, "local_00000002-aaaa.json"), encoding="utf-8") as f:
            meta = json.load(f)
        os.remove(os.path.join(folder, "local_00000002-aaaa.json"))
        meta["sessionId"], meta["lastActivityAt"] = "local_00000001-aaaa", 66
        with open(os.path.join(folder, "local_00000001-aaaa.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f)
        self.assertTrue(os.path.exists(path))
        self.assertEqual([d["question"] for g in self.build()["sessions"] for d in g["decisions"]], ["New?"])

    def test_unicode_line_separators_do_not_split_a_record(self):
        path = self.session(1, [human(), wrap("Merge?")])
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(human("yes\u2028go"), ensure_ascii=False) + "\n")
        self.assertEqual(self.build()["count"], 0)

    def test_missing_store_is_said_on_the_board(self):
        b = db.build(self.out, [(os.path.join(self.root, "gone"), "CODE")])
        self.assertIn("not complete", b["warnings"][0])


class Locking(unittest.TestCase):
    def setUp(self):
        self.lock = os.path.join(tempfile.mkdtemp(), "l")

    def test_one_holder_and_a_dead_one_is_replaced(self):
        self.assertTrue(db.acquire(self.lock))
        self.assertFalse(db.acquire(self.lock))
        old = time.time() - db.LOCK_STALE_S - 5
        os.utime(self.lock, (old, old))
        self.assertTrue(db.acquire(self.lock))


if __name__ == "__main__":
    unittest.main()
