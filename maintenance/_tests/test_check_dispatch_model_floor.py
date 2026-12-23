#!/usr/bin/env python3
r"""Tests for check-dispatch-model-floor.py — the OI-052 post-hoc model-floor probe.

WHY THIS EXISTS. The probe is the enforcement mechanism for CLAUDE.md's
never-below-Fable floor on the appsec sweep's security judgment (Option C). It is
security-gate code, so its two riskiest failure modes get explicit coverage:
  (a) a false PASS when the floor was actually breached mid-run (fallback / below-
      floor model), which would let a real breach ride silently, and
  (b) a false PASS on ABSENCE — no transcripts, or a transcript with no model
      lines — which must be a verified-null tooling error, never "clean".

Run: python _tests/test_check_dispatch_model_floor.py   (exit 0 = pass)
"""
import importlib.util
import private_temp  # noqa: F401  (removes this run's temp files on exit)
import json
import os
import sys
import tempfile

MAINT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "cdmf", os.path.join(MAINT, "check-dispatch-model-floor.py"))
cdmf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cdmf)

results = []


def expect(label, cond, detail=""):
    results.append((bool(cond), label))
    if not cond:
        print("  FAIL: %s %s" % (label, detail))


def _msg(model=None, blocks=None):
    """One JSONL record. model=None => a non-model-bearing line (e.g. user turn)."""
    msg = {"content": blocks if blocks is not None else [{"type": "text"}]}
    if model is not None:
        msg["model"] = model
    return json.dumps({"message": msg})


def write_agent(dirpath, name, lines):
    with open(os.path.join(dirpath, name), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


FABLE = "claude-fable-5"
FR = cdmf.floor_rank("fable")


def test_all_fable_passes():
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [_msg(), _msg(FABLE), _msg(FABLE)])
        write_agent(d, "agent-b.jsonl", [_msg(FABLE), _msg(FABLE)])
        status, rows = cdmf.scan_subagents_dir(d, FR)
        expect("all-fable => status 0", status == 0, "got %d" % status)
        expect("all-fable => 2 rows", len(rows) == 2)


def test_fallback_to_below_floor_model_fails():
    # A fallback whose destination is BELOW the floor fails — but via the
    # below-floor message.model, not the fallback block itself. Under the FABLE
    # floor, the opus-4-8 tail is below floor.
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [
            _msg(FABLE),
            _msg(FABLE, blocks=[{"type": "fallback"}]),
            _msg("claude-opus-4-8"),
        ])
        status, rows = cdmf.scan_subagents_dir(d, FR)
        expect("fallback-to-below-floor => status 1", status == 1, "got %d" % status)
        expect("fallback recorded (informational)", rows[0]["saw_fallback"] is True)
        expect("failure attributed to below-floor model, not the block",
               rows[0]["first_violation"] is not None and "model" in rows[0]["first_violation"])


def test_fallback_to_compliant_tier_passes():
    # OI-052 ruling (2026-08-14): a mid-run fallback whose destination is AT/ABOVE
    # the floor is COMPLIANT and must NOT alarm. Under the OPUS floor, fable→opus-4-8
    # with a fallback block present => PASS. This is the exact shape of the live sweep.
    opus_floor = cdmf.floor_rank("claude-opus-4-8")
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [
            _msg(FABLE),
            _msg("claude-opus-4-8", blocks=[{"type": "fallback"}]),
            _msg("claude-opus-4-8"),
        ])
        status, rows = cdmf.scan_subagents_dir(d, opus_floor)
        expect("fallback-to-compliant-tier => status 0", status == 0, "got %d" % status)
        expect("fallback still recorded for the report", rows[0]["saw_fallback"] is True)
        expect("no violation on a compliant fallback", rows[0]["first_violation"] is None)


def test_below_opus_fallback_fails_under_opus_floor():
    # A drop below Opus (sonnet) under the Opus floor DOES fail.
    opus_floor = cdmf.floor_rank("claude-opus-4-8")
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [_msg(FABLE), _msg("claude-sonnet-5")])
        status, _ = cdmf.scan_subagents_dir(d, opus_floor)
        expect("below-opus under opus floor => status 1", status == 1, "got %d" % status)


def test_fallback_block_to_field_ranked_directly():
    # Residual-closer: a fallback event carries `to`. If `to` is below floor, it is
    # a violation EVEN IF message.model never updated (stays at the requested tier).
    opus_floor = cdmf.floor_rank("claude-opus-4-8")
    with tempfile.TemporaryDirectory() as d:
        # message.model stays FABLE (looks compliant) but the block says it fell to sonnet.
        rec = json.dumps({"message": {"model": FABLE,
                                      "content": [{"type": "fallback",
                                                   "from": FABLE, "to": "claude-sonnet-5"}]}})
        write_agent(d, "agent-a.jsonl", [_msg(FABLE), rec])
        status, rows = cdmf.scan_subagents_dir(d, opus_floor)
        expect("block `to` below floor => status 1 despite compliant message.model",
               status == 1, "got %d" % status)
        expect("violation attributes to the fallback destination",
               rows[0]["first_violation"] and "fallback to below-floor" in rows[0]["first_violation"])


def test_fallback_block_to_opus_is_compliant():
    # The live-sweep shape: block `to` = opus under the Opus floor => compliant.
    opus_floor = cdmf.floor_rank("claude-opus-4-8")
    with tempfile.TemporaryDirectory() as d:
        rec = json.dumps({"message": {"model": "claude-opus-5",
                                      "content": [{"type": "fallback",
                                                   "from": FABLE, "to": "claude-opus-5"}]}})
        write_agent(d, "agent-a.jsonl", [_msg(FABLE), rec])
        status, _ = cdmf.scan_subagents_dir(d, opus_floor)
        expect("block `to`=opus under opus floor => status 0", status == 0, "got %d" % status)


def test_below_floor_model_fails():
    with tempfile.TemporaryDirectory() as d:
        # No explicit fallback block, but the model itself dropped below the floor.
        write_agent(d, "agent-a.jsonl", [_msg(FABLE), _msg("claude-opus-5")])
        status, rows = cdmf.scan_subagents_dir(d, FR)
        expect("below-floor model => status 1", status == 1, "got %d" % status)
        expect("below-floor recorded a violation", rows[0]["first_violation"] is not None)


def test_opus5_is_below_fable_floor():
    # Regression guard for the tier ordering: Mythos-class (fable) sits ABOVE Opus,
    # so opus-5 must rank strictly below the fable floor.
    expect("opus-5 < fable floor", cdmf.model_rank("claude-opus-5") < FR)
    expect("opus-4-8 < fable floor", cdmf.model_rank("claude-opus-4-8") < FR)
    expect("fable == floor", cdmf.model_rank("claude-fable-5") == FR)
    expect("mythos == floor", cdmf.model_rank("claude-mythos-5") == FR)


def test_5_1_generation_ids_rank_at_the_floor():
    """OI-228 regression guard: MODEL_RANK's 5.1-generation ids (both were
    missing at once -- claude-fable-5-1 fixed in PR #176, claude-mythos-5-1
    here) must rank at the SAME tier as their 5.0 counterparts, not fall
    through to UNKNOWN_RANK. Without this, a genuinely top-tier subagent on
    either id is reported as a floor VIOLATION."""
    expect("fable-5-1 == floor", cdmf.model_rank("claude-fable-5-1") == FR)
    expect("mythos-5-1 == floor", cdmf.model_rank("claude-mythos-5-1") == FR)


def test_unknown_model_fails_closed():
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [_msg(FABLE), _msg("claude-future-9")])
        status, _ = cdmf.scan_subagents_dir(d, FR)
        expect("unknown model treated as below floor => status 1", status == 1,
               "got %d" % status)


def test_missing_dir_is_tooling_error():
    status, rows = cdmf.scan_subagents_dir(
        os.path.join(tempfile.gettempdir(), "definitely-not-a-real-dir-oi052"), FR)
    expect("missing dir => status 2", status == 2, "got %d" % status)
    expect("missing dir => no rows", rows == [])


def test_empty_dir_is_tooling_error():
    with tempfile.TemporaryDirectory() as d:
        status, rows = cdmf.scan_subagents_dir(d, FR)
        expect("empty dir => status 2 (verified-null, not PASS)", status == 2,
               "got %d" % status)


def test_transcript_with_no_model_lines_is_verified_null():
    with tempfile.TemporaryDirectory() as d:
        # A transcript that parses cleanly but carries zero model-bearing lines
        # (all user turns, no assistant model) must NOT read as a held floor.
        write_agent(d, "agent-a.jsonl", [_msg(), _msg()])
        status, rows = cdmf.scan_subagents_dir(d, FR)
        expect("no-model-lines => status 2", status == 2, "got %d" % status)
        expect("no-model-lines flagged", rows[0]["model_bearing_lines"] == 0)


def test_corrupted_breach_line_is_not_clean():
    # REFUTE F1 (CRITICAL): a below-floor tail hidden in an unparseable line (torn
    # write / two records concatenated) must NOT silently vanish into a PASS. The
    # surviving fable lines must not certify the run clean.
    with tempfile.TemporaryDirectory() as d:
        good = _msg(FABLE)
        breach = _msg("claude-opus-4-8")
        torn = breach + good  # two JSON docs concatenated on one physical line
        write_agent(d, "agent-a.jsonl", [good, torn, good])
        status, rows = cdmf.scan_subagents_dir(d, FR)
        expect("corrupted breach line => status 2 (not 0)", status == 2, "got %d" % status)
        expect("parse failure counted", rows[0]["parse_failures"] >= 1)


def test_bom_first_line_breach_is_caught():
    # REFUTE F2: a UTF-8 BOM on line 1 must not turn a first-line breach into a
    # silently-skipped parse failure. With utf-8-sig the line parses and the
    # below-floor model is caught (status 1).
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "agent-a.jsonl")
        with open(p, "w", encoding="utf-8-sig") as f:
            f.write(_msg("claude-opus-4-8") + "\n" + _msg(FABLE) + "\n")
        status, _ = cdmf.scan_subagents_dir(d, FR)
        expect("BOM + first-line breach => status 1", status == 1, "got %d" % status)


def test_dict_content_fallback_is_detected_but_informational():
    # REFUTE F3: a fallback block delivered as a dict (not a list) or with drifted
    # casing must still be DETECTED (so it appears in the report). But detection is
    # informational — with the resulting model at/above the floor it does NOT fail
    # (OI-052 ruling). Here the message.model stays FABLE, so under the FABLE floor
    # nothing is below floor => status 0, but saw_fallback is recorded.
    with tempfile.TemporaryDirectory() as d:
        rec = json.dumps({"message": {"model": FABLE, "content": {"type": "Fallback"}}})
        write_agent(d, "agent-a.jsonl", [_msg(FABLE), rec])
        status, rows = cdmf.scan_subagents_dir(d, FR)
        expect("dict/cased fallback detected (informational) => status 0", status == 0,
               "got %d" % status)
        expect("dict fallback still recorded", rows[0]["saw_fallback"] is True)


def test_top_level_model_breach_is_caught():
    # REFUTE F4: a model id at the top level of the record (not message.model)
    # must still be ranked.
    with tempfile.TemporaryDirectory() as d:
        rec = json.dumps({"model": "claude-opus-4-8", "message": {"content": []}})
        write_agent(d, "agent-a.jsonl", [_msg(FABLE), rec])
        status, _ = cdmf.scan_subagents_dir(d, FR)
        expect("top-level model breach => status 1", status == 1, "got %d" % status)


def test_unreadable_or_misencoded_is_tooling_error_not_crash():
    # REFUTE axis 2: a mis-encoded (UTF-16) transcript must be classified as a
    # tooling error (status 2), not crash the process and not read as clean.
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "agent-a.jsonl")
        with open(p, "w", encoding="utf-16") as f:
            f.write(_msg(FABLE) + "\n" + _msg("claude-opus-4-8") + "\n")
        status, rows = cdmf.scan_subagents_dir(d, FR)
        expect("mis-encoded file => status 2 (no crash)", status == 2, "got %d" % status)
        expect("read_error recorded", rows[0].get("read_error") is not None)


def test_non_string_model_does_not_crash():
    # A present-but-non-string model must rank unknown (below floor), not raise.
    with tempfile.TemporaryDirectory() as d:
        rec = json.dumps({"message": {"model": {"weird": "obj"}, "content": []}})
        write_agent(d, "agent-a.jsonl", [rec])
        status, _ = cdmf.scan_subagents_dir(d, FR)
        expect("non-string model => status 1 (below floor, no crash)", status == 1,
               "got %d" % status)


def test_main_exit_codes():
    # End-to-end through main() with --subagents-dir: clean=0, breach=1, absent=2.
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [_msg(FABLE), _msg(FABLE)])
        expect("main clean => 0", cdmf.main(["--subagents-dir", d]) == 0)
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [_msg(FABLE), _msg("claude-opus-4-8")])
        expect("main breach => 1", cdmf.main(["--subagents-dir", d]) == 1)
    expect("main absent dir => 2",
           cdmf.main(["--subagents-dir",
                      os.path.join(tempfile.gettempdir(), "nope-oi052-xyz")]) == 2)


def _run_main_capture(argv):
    """main() return code and everything it printed."""
    import contextlib
    import io
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cdmf.main(argv)
    return rc, buf.getvalue()


def test_fable_run_passes_but_prints_retired_note():
    # R38-8 follow-up (Gabriel 2026-12-18): the floor is a CAPABILITY check, so a
    # Fable run still PASSES (exit 0, no false alarm on old transcripts), but the
    # report must say Fable was retired from dispatch 2026-10-05.
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [_msg(FABLE), _msg(FABLE)])
        rc, out = _run_main_capture(["--subagents-dir", d])
        expect("fable run still exits 0", rc == 0, "got %d" % rc)
        expect("fable run prints the retired NOTE",
               "NOTE" in out and "retired from dispatch 2026-10-05" in out, out)
        expect("fable NOTE names the transcript", "NOTE" in out and "agent-a.jsonl" in out.split("NOTE", 1)[-1], out)
        expect("fable NOTE says the run still passes the capability floor",
               "capability" in out.lower(), out)
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [_msg("claude-opus-5-6"), _msg("claude-opus-5-6")])
        rc, out = _run_main_capture(["--subagents-dir", d])
        expect("opus 5.6 run exits 0", rc == 0, "got %d" % rc)
        expect("opus 5.6 run prints NO retired NOTE", "retired" not in out, out)
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [_msg(FABLE), _msg("claude-opus-4-8")])
        rc, out = _run_main_capture(["--subagents-dir", d])
        expect("fable then below-floor still exits 1", rc == 1, "got %d" % rc)
        expect("fable NOTE does not hide the FAIL result", "RESULT: FAIL" in out, out)
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [_msg(FABLE)])
        write_agent(d, "agent-b.jsonl", [_msg("claude-opus-5-6")])
        rc, out = _run_main_capture(["--subagents-dir", d])
        note = out.split("NOTE", 1)[-1] if "NOTE" in out else ""
        expect("mixed dir: NOTE names only the fable transcript",
               "agent-a.jsonl" in note and "agent-b.jsonl" not in note, out)
    for odd in ("claude-fable-5-2[1m]", "fablefoo", "FABLE"):
        with tempfile.TemporaryDirectory() as d:
            write_agent(d, "agent-a.jsonl", [_msg(odd)])
            rc, out = _run_main_capture(["--subagents-dir", d])
            expect("unranked fable-like id %r FAILs (unknown ranks below floor)" % odd, rc == 1, "got %d" % rc)
            expect("unranked fable-like id %r gets NO note (it would contradict the FAIL row)" % odd,
                   "NOTE" not in out, out)
    expect("floor_rank('fable') shorthand still resolves", cdmf.floor_rank("fable") is not None)
    expect("claude-fable-5 still ranks at or above the Opus 5.6 floor",
           cdmf.model_rank("claude-fable-5") >= cdmf.floor_rank("claude-opus-5-6"))


def test_opus_5_5_is_below_the_default_floor():
    # 2026-12-21 (Gabriel): floor raised to Opus 5.6, so a 5.5 run now trips it.
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [_msg("claude-opus-5-5")])
        rc, out = _run_main_capture(["--subagents-dir", d])
        expect("opus 5.5 run fails the default floor", rc == 1, "got %d" % rc)
        rc, out = _run_main_capture(["--subagents-dir", d, "--floor", "claude-opus-5-5"])
        expect("opus 5.5 run still passes an explicit 5.5 floor", rc == 0, "got %d" % rc)


def test_opus_alias_and_ranks_against_the_default_floor():
    # OI-425: a mistyped alias or rank would let a below-floor reviewer pass.
    floor = cdmf.floor_rank("claude-opus-5-6")
    expect("the opus alias means Opus 5.6", cdmf.floor_rank("opus") == floor,
           "got %r" % cdmf.floor_rank("opus"))
    for mid in ("claude-opus-5-5", "claude-opus-5", "claude-opus-4-8",
                "claude-sonnet-5-6", "claude-sonnet-5-5", "claude-sonnet-5"):
        expect("%s is a known id" % mid, mid in cdmf.MODEL_RANK)
        expect("%s ranks below the 5.6 floor" % mid, cdmf.model_rank(mid) < floor)
    expect("Opus 5 ranks below Opus 5.5",
           cdmf.model_rank("claude-opus-5") < cdmf.model_rank("claude-opus-5-5"))


def test_full_model_id_floor_arg():
    # A floor given as a full model id resolves and ranks correctly.
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [_msg("claude-opus-5")])
        # opus-5 (90) passes an opus-4-8 (80) floor...
        expect("opus-5 passes opus-4-8 floor",
               cdmf.main(["--subagents-dir", d, "--floor", "claude-opus-4-8"]) == 0)
        # ...but fails the fable floor.
        expect("opus-5 fails fable floor",
               cdmf.main(["--subagents-dir", d, "--floor", "fable"]) == 1)


def test_violation_outranks_verified_null():
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-good.jsonl", [_msg(FABLE), _msg("claude-opus-4-8")])  # violation
        write_agent(d, "agent-empty.jsonl", [_msg(), _msg()])                        # verified-null
        status, _ = cdmf.scan_subagents_dir(d, FR)
        expect("violation outranks verified-null => status 1", status == 1,
               "got %d" % status)


def test_meta_json_not_scanned_as_transcript():
    with tempfile.TemporaryDirectory() as d:
        write_agent(d, "agent-a.jsonl", [_msg(FABLE)])
        # a .meta.json sidecar must be ignored (does not match agent-*.jsonl)
        with open(os.path.join(d, "agent-a.meta.json"), "w", encoding="utf-8") as f:
            f.write('{"model":"fable"}')
        status, rows = cdmf.scan_subagents_dir(d, FR)
        expect("meta.json ignored => 1 row", len(rows) == 1, "got %d rows" % len(rows))
        expect("meta.json ignored => status 0", status == 0)


def test_unknown_floor_name():
    expect("unknown floor name => None", cdmf.floor_rank("nonesuch") is None)
    expect("fable floor resolves", cdmf.floor_rank("fable") == 100)


# REMOVED 2026-08-12: test_real_session_transcripts_catch_the_2026_08_12_fallback.
#
# It read CLAUDE_CODE_SESSION_ID, scanned THAT LIVE SESSION's real subagents/
# dir, and asserted status == 1 -- i.e. it asserted that the running session's
# own dispatches contain a floor violation. It was authored from a session whose
# subagent had genuinely fallen back, which froze that session's state into a
# permanent expectation. Because this suite runs in the pre-push hook-tests gate,
# the effect was inverted: a session whose dispatches were CLEAN scored 0, failed
# the assertion, and was hard-blocked from pushing, while a session that actually
# breached the floor passed. Doing the right thing was the failing condition.
#
# Nothing was substituted for it, deliberately. Both properties it claimed to
# protect are already pinned deterministically above -- the catch behaviour by
# test_below_floor_model_fails and test_violation_outranks_verified_null (which
# uses the exact floor-then-fallback shape), and the clean case by
# test_all_fable_passes. Verified by mutation: disabling the probe's below-floor
# branch fails those assertions, and forcing it always-on fails the clean ones.
# Adding fixture tests for the same paths was tried and dropped as duplicate
# weight in a suite that hard-blocks every push.
#
# KNOWN GAP, accepted: this was the suite's only contact with real on-disk
# transcripts, so a harness schema drift (say message.model relocating) would now
# pass the fixtures. The probe fails CLOSED on that -- it surfaces as status 2
# (verified-null), never a false PASS -- so this is a follow-up, not a hole. A
# skip-based smoke test asserting only that the probe RUNS cleanly on real
# transcripts (status in (0, 1), every row model-bearing), with no verdict
# assertion, would close it without reintroducing the live-state coupling.


if __name__ == "__main__":
    for fn in sorted(k for k in dict(globals()) if k.startswith("test_")):
        globals()[fn]()
    passed = sum(1 for ok, _ in results if ok)
    total = len(results)
    print("\n%d/%d assertions passed" % (passed, total))
    sys.exit(0 if passed == total else 1)
