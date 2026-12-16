"""Headless tests for the in-bundle integrity audit (docs/decisions/0204).

Each check is exercised on a small synthetic session that is consistent, then
broken in exactly one way. The loader is run on the committed golden bundle.

Run from host/:  python -m unittest tests.test_bundle_audit
"""

import json
import os
import unittest
from types import SimpleNamespace

from tmaze.core.reward import valve_liquids
from tmaze.core.session import bundle_audit as ba
from tmaze.core.session.session_meta import MODE_RULES
from tmaze.core.session.bundle_audit_inputs import load_inputs

SID = "600_20260901_120000"
T0 = "2026-09-01T12:00:00.000-04:00"
T0_S = 1788278400.0            # T0 as unix seconds
FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "600_20260101_120000")


def iso(sec: float) -> str:
    """T0 + ``sec`` seconds, in the trial CSV's ISO form."""
    import datetime as dt
    tz = dt.timezone(dt.timedelta(hours=-4))
    return dt.datetime.fromtimestamp(T0_S + sec, tz).isoformat(timespec="milliseconds")


def trial(n, start, *, rewarded=True, topups=0, outcome=None, superseded=False, lick=True):
    """A played trial starting ``start`` s after T0; firmware ms = 1000 * seconds."""
    return {"trial": str(n), "outcome": outcome or ("CORRECT" if rewarded else "INCORRECT"),
            "rewarded": "1" if rewarded else "0", "topups": str(topups),
            "superseded": "1" if superseded else "",
            "trial_start_iso": iso(start), "choice_cue_on_iso": iso(start + 1),
            "choice_time_iso": iso(start + 3), "trial_end_iso": iso(start + 6),
            "choice_cue_on_fw_ms": str((start + 1) * 1000),
            "reward_cmd_fw_ms": str((start + 4) * 1000) if rewarded else "",
            "lick_fw_ms": str((start + 5) * 1000) if rewarded and lick else ""}


def serial_for(rows, *, manual=0, extra=()):
    """The serial lines those trials would have produced, plus ``manual``
    hand-given pulses and a liveness STATUS/TXDROP every 10 s."""
    lines = [(0, "VERSION,9,unknown,Sep 21 2026")]
    for r in rows:
        s = int(r["choice_cue_on_fw_ms"]) // 1000 - 1
        lines.append((s * 1000 + 1000, "CUE,ON,CHOICE,8000,46"))
        if r["rewarded"] == "1":
            for k in range(1 + int(r["topups"])):
                lines.append((s * 1000 + 4000 + k * 300, "REWARD,2,MANUAL,300"))
            if r["lick_fw_ms"]:
                lines.append((s * 1000 + 5000, "L,2,1"))
    for k in range(manual):
        lines.append((500 + k, "REWARD,2,MANUAL,300"))
    last = max(ms for ms, _ in lines) + 10000
    for ms in range(0, last, 10000):
        lines += [(ms + 1, "STATUS,0,0,1"), (ms + 2, "TXDROP,0")]
    lines += list(extra)
    lines.sort()
    return [(i + 1, iso(ms / 1000), f"{ms},{body}") for i, (ms, body) in enumerate(lines)]


def press(n, sol, *, counted):
    """Manual-pulse row ``n``; its ledger row is ``m<n>``."""
    return {"press": str(n), "counted": "1" if counted else "0", "port": "2",
            "sol": str(sol), "pulse_ms": "300", "outcome": "sent", "delivery": f"m{n}"}


def deliveries_for(rows, *, manual=0):
    """The ledger those trials and presses would have produced: each prime and
    top-up credited with its REWARD echo, each manual R2 press with its own,
    and the drain press with none (ADR-0307)."""
    out = []
    for r in rows:
        if r["rewarded"] != "1":
            continue
        s = int(r["choice_cue_on_fw_ms"]) // 1000 - 1
        for k in range(1 + int(r["topups"])):
            out.append({"delivery": f"t{len(out)}", "source": "task", "port": "2",
                        "sol": "1", "pulse_ms": "300", "outcome": "sent",
                        "ack": "acknowledged", "fw_ms": str(s * 1000 + 4000 + k * 300)})
    for k in range(manual):
        out.append({"delivery": f"m{k + 1}", "source": "manual", "port": "2", "sol": "1",
                    "pulse_ms": "300", "outcome": "sent", "ack": "acknowledged",
                    "fw_ms": str(500 + k)})
    out.append({"delivery": f"m{manual + 1}", "source": "manual", "port": "2", "sol": "3",
                "pulse_ms": "300", "outcome": "sent", "ack": "none", "fw_ms": ""})
    return out


def good_bundle(n_trials=3, manual=1) -> ba.BundleInputs:
    rows = [trial(i + 1, 10 + 20 * i, topups=1 if i == 0 else 0) for i in range(n_trials)]
    end = 10 + 20 * n_trials + 10
    rewarded = n_trials
    b = ba.BundleInputs(folder_id=SID)
    b.manifest = {"session_id": SID, "animal": "600",
                  "t0": {"wall": T0_S, "iso": T0}, "t_end": {"wall": T0_S + end},
                  "firmware_resets": []}
    b.streams = [ba.StreamFile("phase3_task", "task/x.csv", "/b/task/x.csv", 10, True),
                 ba.StreamFile("serial_full", "serial/x.csv", "/b/serial/x.csv", 10, True)]
    b.trial_header = {"session_id": SID, "animal": "600"}
    b.trial_rows = rows
    b.serial_header = {"session_id": SID}
    b.serial_rows = serial_for(rows, manual=manual)
    b.firmware_proto = 9
    b.summary = {"schema_version": 8,
                 "estimated_water": {"pulses": rewarded + 1},
                 "manual_water": {"pulses": manual},
                 "cued_task": {"completed": n_trials, "correct": n_trials}}
    b.snapshot = {"files": [{"name": "phase3", "filename": "phase3.json",
                             "present": True, "sha256": "abc"}]}
    b.config_hashes = {"phase3.json": "abc"}
    b.animal_state = {"session_id": SID, "animal": "600"}
    b.sidecar_header = {"session_id": SID, "animal": "600"}
    b.sidecar_rows = 100
    b.sidecar_span_s = (T0_S + 1, T0_S + end - 1)
    b.camera_stats = {"counters": {"grabbed": 100, "saved": 100, "src_drops": 0,
                                   "incomplete": 0, "queue_drops": 0}}
    # The hand-given pulses plus one drain press, which is not counted.
    b.manual_pulse_rows = [press(k + 1, 1, counted=True) for k in range(manual)] + \
        [press(manual + 1, 3, counted=False)]
    b.delivery_rows = deliveries_for(rows, manual=manual)
    b.valve_liquids = valve_liquids.render(valve_liquids.default_grid("10% sucrose"),
                                           session_id=SID, task_valves=["center"])
    return b


def keys(audit):
    return {i.key.split(":", 2)[0] + ":" + i.key.split(":", 2)[2] for i in audit.issues}


class TestGoodBundle(unittest.TestCase):
    def test_a_consistent_session_is_ok(self):
        a = ba.audit_bundle(good_bundle())
        self.assertEqual(a.issues, [])
        self.assertEqual(a.status, "ok")
        self.assertEqual(a.not_checked, {})

    def test_issue_keys_name_the_session(self):
        b = good_bundle()
        b.trial_header["animal"] = "601"
        (issue,) = ba.audit_bundle(b).issues
        self.assertEqual(issue.key, f"identity:{SID}:animal:trial CSV")


class TestFilesAndConfig(unittest.TestCase):
    def test_missing_outside_and_empty_streams(self):
        b = good_bundle()
        b.streams = [ba.StreamFile("phase3_task", "t", None, None, True),
                     ba.StreamFile("serial_full", "/other/s.csv", "/other/s.csv", 5, False),
                     ba.StreamFile("camera_video", "v", "/b/v", 0, True)]
        self.assertEqual({"files:missing:phase3_task", "files:outside:serial_full",
                          "files:empty:camera_video"}, keys(ba.audit_bundle(b)))

    def test_either_serial_stream_counts_as_listed(self):
        b = good_bundle()
        b.streams[1] = ba.StreamFile("serial_sensors", "s", "/b/s", 5, True)
        self.assertEqual(set(), keys(ba.audit_bundle(b)))
        b.streams = b.streams[:1]
        self.assertEqual({"files:unlisted:serial"}, keys(ba.audit_bundle(b)))

    def test_config_changed_or_missing(self):
        b = good_bundle()
        b.config_hashes = {"phase3.json": "def"}
        self.assertEqual({"config:changed:phase3.json"}, keys(ba.audit_bundle(b)))
        b.config_hashes = {"phase3.json": None}
        self.assertEqual({"config:missing:phase3.json"}, keys(ba.audit_bundle(b)))


class TestIdentity(unittest.TestCase):
    def test_session_id_disagreement_is_an_error(self):
        b = good_bundle()
        b.serial_header["session_id"] = "601_20260901_120000"
        a = ba.audit_bundle(b)
        self.assertEqual({"identity:session_id:serial capture"}, keys(a))
        self.assertEqual(a.status, "errors")

    def test_sidecar_animal_is_a_warning_and_the_placeholder_is_skipped(self):
        b = good_bundle()
        b.sidecar_header["animal"] = "602"
        self.assertEqual(ba.audit_bundle(b).status, "warnings")
        b.sidecar_header["animal"] = ba.SIDECAR_ANIMAL_PLACEHOLDER
        a = ba.audit_bundle(b)
        self.assertEqual(a.issues, [])
        self.assertIn("identity.sidecar_animal", a.not_checked)


class TestTrials(unittest.TestCase):
    def test_gap_duplicate_and_orphan_attempt(self):
        b = good_bundle(4)
        b.trial_rows[1]["trial"] = "3"                  # 1, 3, 3, 4 -> 2 missing, 3 twice
        b.trial_rows.append(trial(9, 200, superseded=True))
        self.assertTrue({"trials:duplicate", "trials:gap", "trials:orphan_attempt"}
                        <= keys(ba.audit_bundle(b)))

    def test_superseded_attempts_are_not_duplicates(self):
        b = good_bundle(2)
        rerun = trial(2, 30, superseded=True)
        b.trial_rows.insert(1, rerun)
        b.serial_rows = serial_for(b.trial_rows, manual=1)
        b.summary["estimated_water"]["pulses"] += 1
        self.assertEqual(set(), keys(ba.audit_bundle(b)))

    def test_times_out_of_order_or_overlapping(self):
        b = good_bundle()
        b.trial_rows[0]["choice_time_iso"] = iso(9)     # before its cue at 11 s
        b.trial_rows[2]["trial_start_iso"] = iso(33)    # trial 2 ends at 36 s
        self.assertEqual({"trials:order:1", "trials:overlap:3"}, keys(ba.audit_bundle(b)))

    def test_unplayed_trial_before_a_played_one(self):
        b = good_bundle()
        b.trial_rows[1]["outcome"] = ""
        self.assertIn("trials:skipped", keys(ba.audit_bundle(b)))

    def test_lick_before_its_reward_is_flagged_and_a_valid_order_is_not(self):
        """DC02-LICK-ORDER (ADR-0302): the audit names an impossible collection."""
        b = good_bundle()
        for r in b.trial_rows:
            s = (int(r["choice_cue_on_fw_ms"]) // 1000) - 1
            r["reward_cmd_iso"], r["lick_time_iso"] = iso(s + 4), iso(s + 5)
        self.assertEqual(set(), keys(ba.audit_bundle(b)))
        b.trial_rows[1]["lick_time_iso"] = iso(int(b.trial_rows[1]["choice_cue_on_fw_ms"])
                                              // 1000)          # received before the reward
        self.assertEqual({"trials:lick_order:2:1"}, keys(ba.audit_bundle(b)))
        b.trial_rows[1]["lick_time_iso"] = b.trial_rows[1]["reward_cmd_iso"]
        self.assertEqual(set(), keys(ba.audit_bundle(b)))     # equal is allowed

    def _interrupted(self, **cells):
        b = good_bundle()
        r = b.trial_rows[1]
        r.update(ended_by="interrupted", interrupt_iso=iso(35), interrupt_stage="collection",
                 interrupt_cause="stop")
        r.update(cells)
        return b

    def test_interruption_columns_agree_with_the_choice(self):
        # Interrupted collection after a scored, completed trial: fine.
        self.assertEqual(set(), keys(ba.audit_bundle(self._interrupted())))
        # An older file (no such columns) and a completed attempt: nothing to say.
        self.assertEqual(set(), keys(ba.audit_bundle(self._interrupted(
            ended_by="completed", interrupt_iso="", interrupt_stage="", interrupt_cause=""))))
        cases = {
            "trials:ended_by:2:1": dict(ended_by="paused"),
            "trials:interrupt_stage:2:1": dict(interrupt_stage="nowhere"),
            "trials:interrupt_cause:2:1": dict(interrupt_cause="gremlins"),
            "trials:interrupt_time:2:1": dict(interrupt_iso="garbage"),
            "trials:interrupt_before_start:2:1": dict(interrupt_iso=iso(20)),
            "trials:interrupt_without_end:2:1": dict(ended_by=""),
            "trials:stage_after_score:2:1": dict(interrupt_stage="before_choice",
                                                 interrupt_iso=iso(35)),
            "trials:stage_before_score:2:1": dict(interrupt_stage="return", outcome="",
                                                  rewarded="0"),
        }
        for want, cells in cases.items():
            with self.subTest(want):
                got = keys(ba.audit_bundle(self._interrupted(**cells)))
                self.assertIn(want, got)

    def test_stop_time_is_never_an_observed_return(self):
        b = self._interrupted(interrupt_stage="return", interrupt_iso=iso(36),
                              trial_end_iso=iso(36))
        self.assertIn("trials:stop_as_return:2:1", keys(ba.audit_bundle(b)))
        # An interrupted COLLECTION keeps the completed return's own end time.
        b = self._interrupted(interrupt_iso=iso(37))
        self.assertEqual(set(), keys(ba.audit_bundle(b)))

    def test_trial_ending_after_stop_is_a_warning(self):
        b = good_bundle()
        b.trial_rows[-1]["trial_end_iso"] = iso(80 + ba.END_SLACK_S + 5)
        self.assertEqual({"trials:after_stop:3"}, keys(ba.audit_bundle(b)))


class TestRewards(unittest.TestCase):
    def test_every_pulse_accounted_for(self):
        self.assertEqual([], ba.audit_bundle(good_bundle(manual=3)).issues)

    def test_an_unexplained_extra_pulse_is_an_error(self):
        b = good_bundle()
        b.serial_rows = serial_for(b.trial_rows, manual=2)   # summary still says 1
        self.assertEqual({"rewards:serial_vs_expected"}, keys(ba.audit_bundle(b)))

    def test_a_rewarded_trial_without_its_pulse(self):
        b = good_bundle()
        b.trial_rows[1]["reward_cmd_fw_ms"] = "999999"
        b.delivery_rows = None
        self.assertEqual({"rewards:no_pulse:2"}, keys(ba.audit_bundle(b)))

    def test_summary_disagreeing_with_the_trial_csv(self):
        b = good_bundle()
        b.summary["estimated_water"]["pulses"] = 99
        self.assertEqual({"rewards:summary_vs_trials"}, keys(ba.audit_bundle(b)))

    def test_old_summaries_counted_every_pulse_as_manual(self):
        b = good_bundle(manual=1)
        b.summary["schema_version"] = 4
        b.delivery_rows = None
        b.summary["manual_water"]["pulses"] = 3 + 1 + 1     # all pulses, pre-ADR-0084
        self.assertEqual([], ba.audit_bundle(b).issues)

    def test_no_summary_checks_per_trial_pulses_only(self):
        b = good_bundle()
        b.summary = None
        a = ba.audit_bundle(b)
        self.assertEqual([], a.issues)
        self.assertIn("rewards", a.not_checked)


class TestManualPulses(unittest.TestCase):
    """The manual-pulse file and the summary's manual_water (ADR-0257)."""

    def test_file_and_summary_disagreeing_is_an_error(self):
        b = good_bundle(manual=2)
        b.manual_pulse_rows = b.manual_pulse_rows[1:]
        self.assertEqual({"manual:file_vs_summary"}, keys(ba.audit_bundle(b)))

    def test_a_bundle_without_the_file_is_not_checked(self):
        b = good_bundle()
        b.manual_pulse_rows = None
        a = ba.audit_bundle(b)
        self.assertEqual([], a.issues)
        self.assertIn("manual", a.not_checked)

    def test_a_header_only_file_matches_no_manual_water(self):
        b = good_bundle(manual=0)
        b.manual_pulse_rows = []
        self.assertEqual([], ba.audit_bundle(b).issues)


class TestDeliveries(unittest.TestCase):
    """The delivery ledger against the files built from the same sends (ADR-0307)."""

    def test_a_bundle_without_the_ledger_is_not_checked(self):
        b = good_bundle()
        b.delivery_rows = None
        a = ba.audit_bundle(b)
        self.assertEqual([], a.issues)
        self.assertIn("deliveries", a.not_checked)

    def test_sent_presses_must_match_the_summary(self):
        b = good_bundle(manual=2)
        b.summary["manual_water"]["pulses"] = 1
        self.assertIn("deliveries:manual_vs_summary", keys(ba.audit_bundle(b)))

    def test_a_press_needs_its_ledger_row(self):
        b = good_bundle()
        b.manual_pulse_rows[0]["delivery"] = "m9"
        self.assertEqual({"deliveries:press:1"}, keys(ba.audit_bundle(b)))

    def test_a_credited_echo_must_be_in_the_capture(self):
        b = good_bundle()
        b.delivery_rows[-2]["fw_ms"] = "777"
        self.assertEqual({f"deliveries:ack:m1"}, keys(ba.audit_bundle(b)))

    def test_a_prime_stamp_must_be_a_credited_task_echo(self):
        b = good_bundle()
        b.delivery_rows = [r for r in b.delivery_rows if r["fw_ms"] != "14000"]
        self.assertEqual({"deliveries:prime:1"}, keys(ba.audit_bundle(b)))

    def _with_volumes(self):
        """good_bundle with 70 uL per calibrated R2 row and matching summary
        water: 4 task deliveries, 1 manual press (ADR-0309)."""
        b = good_bundle()
        for r in b.delivery_rows:
            cal = r["sol"] == "1"
            r.update(calibrated="1" if cal else "0", ul="70.0" if cal else "",
                     liquid="sucrose_10pct" if cal else "")
        b.summary["estimated_water"]["ul"] = 280.0
        b.summary["manual_water"]["ul"] = 70.0
        return b

    def test_summary_water_must_be_the_ledger_volume(self):
        self.assertEqual(set(), keys(ba.audit_bundle(self._with_volumes())))
        b = self._with_volumes()
        b.summary["estimated_water"]["ul"] = 300.0
        b.summary["manual_water"]["ul"] = 60.0
        self.assertEqual({"deliveries:task_ul", "deliveries:manual_ul"},
                         keys(ba.audit_bundle(b)))

    def test_rules_limit_count_must_be_the_ledger_events(self):
        rows = [{"source": "task", "reason": r, "port": "2", "sol": "1",
                 "outcome": o} for r, o in (("first_reward", "sent"),
                                            ("first_reward_topup", "sent"),
                                            ("prime", "sent"), ("prime", "failed"))]
        b = SimpleNamespace(summary={"session_limit": {"rewards": 2}},
                            tags=SimpleNamespace(session_mode=MODE_RULES))
        self.assertEqual([], ba._check_ledger_totals(b, SID, rows))
        b.summary["session_limit"]["rewards"] = 3       # top-up counted
        [issue] = ba._check_ledger_totals(b, SID, rows)
        self.assertIn("limit_events", issue.key)


class TestCarriedOverTrials(unittest.TestCase):
    """A recording restarted mid-task (ADR-0198): the new bundle's trial CSV
    still holds the earlier trials, whose serial lines are in the old bundle."""

    def bundle(self):
        b = good_bundle(4)
        early = [trial(i + 1, -300 + 20 * i) for i in range(2)]
        for r in early:
            for c in ("choice_cue_on_fw_ms", "reward_cmd_fw_ms", "lick_fw_ms"):
                r[c] = str(int(r[c]) + 10_000_000)      # an earlier firmware boot
        for i, r in enumerate(b.trial_rows):
            r["trial"] = str(i + 3)
        b.trial_rows = early + b.trial_rows
        b.summary["estimated_water"]["pulses"] += 2
        b.summary["cued_task"] = {"completed": 6, "correct": 6}
        return b

    def test_earlier_trials_are_one_warning_not_many_errors(self):
        a = ba.audit_bundle(self.bundle())
        self.assertEqual({"trials:carried_over"}, keys(a))
        self.assertIn("trials 1-2", a.issues[0].text)


class TestStamps(unittest.TestCase):
    def test_cue_and_lick_stamps_must_be_capture_lines(self):
        b = good_bundle()
        b.trial_rows[0]["choice_cue_on_fw_ms"] = "12345"
        b.trial_rows[2]["lick_fw_ms"] = "54321"
        self.assertEqual({"cues:choice_cue_on_fw_ms", "licks:lick_fw_ms"},
                         keys(ba.audit_bundle(b)))

    def test_filtered_capture_skips_cues(self):
        b = good_bundle()
        b.serial_filtered = True
        b.trial_rows[0]["choice_cue_on_fw_ms"] = "12345"
        a = ba.audit_bundle(b)
        self.assertEqual([], a.issues)
        self.assertIn("cues", a.not_checked)


class TestSerial(unittest.TestCase):
    def test_txdrop_rising_during_the_session(self):
        b = good_bundle()
        b.serial_rows = serial_for(b.trial_rows, manual=1, extra=[(79000, "TXDROP,4")])
        a = ba.audit_bundle(b)
        self.assertEqual({"serial:txdrop"}, keys(a))
        self.assertIn("dropped 4", a.issues[0].text)

    def test_txdrop_already_nonzero_at_start_is_only_a_note(self):
        b = good_bundle()
        b.serial_rows = [(n, w, line.replace("TXDROP,0", "TXDROP,7"))
                         for n, w, line in b.serial_rows]
        a = ba.audit_bundle(b)
        self.assertEqual({"serial:txdrop_before"}, keys(a))
        self.assertEqual(a.status, "ok")

    def test_old_firmware_has_no_txdrop(self):
        b = good_bundle()
        b.firmware_proto = 8
        b.serial_rows = [r for r in b.serial_rows if "TXDROP" not in r[2]]
        a = ba.audit_bundle(b)
        self.assertEqual([], a.issues)
        self.assertIn("serial.txdrop", a.not_checked)
        b.firmware_proto = 9
        self.assertEqual({"serial:no_txdrop"}, keys(ba.audit_bundle(b)))

    def test_a_silent_link(self):
        b = good_bundle()
        rows = serial_for(b.trial_rows, manual=1, extra=[(75000, "PONG")])
        b.serial_rows = [r for r in rows if not 30 <= int(r[2].split(",")[0]) / 1000 < 70]
        b.trial_rows = b.trial_rows[:1]
        b.delivery_rows = None
        b.summary["estimated_water"]["pulses"] = 2
        b.summary["cued_task"] = {"completed": 1, "correct": 1}
        self.assertEqual({"serial:silence"}, keys(ba.audit_bundle(b)))

    def test_clock_jump_without_a_recorded_reset(self):
        b = good_bundle()
        b.serial_rows = serial_for(b.trial_rows, manual=1) + [(999, iso(90), "5,PONG")]
        self.assertEqual({"serial:clock_jump"}, keys(ba.audit_bundle(b)))
        b.manifest["firmware_resets"] = [{"at": "x"}]
        self.assertEqual(set(), keys(ba.audit_bundle(b)))


class TestSummaryAndVideo(unittest.TestCase):
    def test_summary_counts_must_match(self):
        b = good_bundle()
        b.summary["cued_task"]["correct"] = 2
        self.assertEqual({"summary:correct"}, keys(ba.audit_bundle(b)))

    def test_sidecar_rows_lost_frames_and_coverage(self):
        b = good_bundle()
        b.sidecar_rows = 90
        b.camera_stats["counters"]["incomplete"] = 5
        b.sidecar_span_s = (T0_S + 20, T0_S + 30)
        a = ba.audit_bundle(b)
        self.assertEqual({"video:sidecar_rows", "video:lost_frames", "video:starts_late",
                          "video:ends_early"}, keys(a))
        lost = next(i for i in a.issues if i.key.endswith("lost_frames"))
        self.assertEqual(lost.severity, ba.WARNING)          # 5% >= 1%


class TestAcross(unittest.TestCase):
    def test_overlapping_sessions(self):
        a1 = ba.BundleAudit("a", t0_s=0, t_end_s=100)
        a2 = ba.BundleAudit("b", t0_s=90, t_end_s=200)
        a3 = ba.BundleAudit("c", t0_s=300, t_end_s=400)
        (issue,) = ba.audit_across([a3, a1, a2])
        self.assertEqual(issue.key, "across:a:b")


class TestRebaseStream(unittest.TestCase):
    def test_a_moved_bundle_is_re_rooted(self):
        path, inside = ba.rebase_stream(
            rf"C:\rec\{SID}\task\phase3_{SID}.csv", os.path.join("Z:", "arch", SID), SID)
        self.assertTrue(inside)
        self.assertEqual(path, os.path.join("Z:", "arch", SID, "task", f"phase3_{SID}.csv"))

    def test_a_path_naming_another_folder(self):
        path, inside = ba.rebase_stream(r"C:\repo\host\data\phase3_x.csv", "/b", SID)
        self.assertFalse(inside)

    def test_relative_paths_are_inside(self):
        self.assertEqual(ba.rebase_stream("task/x.csv", "/b", SID),
                         (os.path.join("/b", "task/x.csv"), True))

    def test_a_drive_path_is_absolute_on_any_os(self):
        """docs/decisions/0249: off Windows, os.path.isabs does not know C:\\,
        which would join the whole rig-PC path onto the bundle."""
        from unittest import mock
        with mock.patch.object(ba.os.path, "isabs", return_value=False):
            path, inside = ba.rebase_stream(
                rf"C:\rec\{SID}\task\phase3_{SID}.csv", "/b", SID)
        self.assertTrue(inside)
        self.assertEqual(path, os.path.join("/b", "task", f"phase3_{SID}.csv"))


REAL_SID = "600_20261204_152407"
REAL = os.path.join(os.path.dirname(__file__), "fixtures", "real_trimmed", REAL_SID)


class TestMovedBundle(unittest.TestCase):
    """docs/decisions/0249: a copied bundle is audited from its own files, even
    while the folder its old absolute paths name still exists."""

    # What the trimmed real fixture leaves out of the recorded bundle.
    TRIMMED = {"notes_events", "config_snapshot", "camera_video",
               "summary_json", "summary_text"}

    def setUp(self):
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp(prefix="test_moved_bundle_")
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        # A stand-in for the rig PC's original folder, complete, and a copy of
        # it on an "archive" whose manifest still names the original.
        self.original = os.path.join(tmp, "rig", REAL_SID)
        self.copy = os.path.join(tmp, "archive", REAL_SID)
        shutil.copytree(REAL, self.original)
        shutil.copytree(REAL, self.copy)
        for sub, name in (("config", "config_snapshot.json"),
                          ("summary", f"notes_{REAL_SID}.jsonl"),
                          ("summary", f"session_summary_{REAL_SID}.json"),
                          ("summary", f"session_summary_{REAL_SID}.txt"),
                          ("video", f"{REAL_SID}.mp4")):
            os.makedirs(os.path.join(self.original, sub), exist_ok=True)
            with open(os.path.join(self.original, sub, name), "w") as fh:
                fh.write("x\n")
        mpath = os.path.join(self.copy, f"session_{REAL_SID}.json")
        with open(mpath, encoding="utf-8") as fh:
            manifest = json.load(fh)
        for key, value in manifest["streams"].items():
            if key != "camera_codec":
                tail = value.replace("\\", "/").split(f"/{REAL_SID}/")[-1]
                manifest["streams"][key] = os.path.join(self.original, *tail.split("/"))
        with open(mpath, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh)

    def _files_issues(self):
        a = ba.audit_bundle(load_inputs(self.copy))
        return {i.key.replace(f":{REAL_SID}:", ":") for i in a.issues if i.check == "files"}

    def test_every_stream_is_read_from_the_copy(self):
        b = load_inputs(self.copy)
        root = os.path.normcase(os.path.normpath(self.copy))
        for s in b.streams:
            self.assertTrue(s.inside, s.name)
            if s.resolved is not None:
                self.assertTrue(
                    os.path.normcase(os.path.normpath(s.resolved)).startswith(root),
                    f"{s.name} read from {s.resolved}")
        # The original has these; the copy does not, so they are missing.
        self.assertEqual({s.name for s in b.streams if s.resolved is None},
                         self.TRIMMED)
        self.assertEqual(self._files_issues(),
                         {f"files:missing:{k}" for k in self.TRIMMED})

    def test_a_file_damaged_in_the_copy_is_reported(self):
        os.remove(os.path.join(self.copy, "task", f"phase3_{REAL_SID}.csv"))
        self.assertIn("files:missing:phase3_task", self._files_issues())


def mode_bundle(mode: str, *, rule_pulses=0, manual=1, task_stream=None,
                summary_pulses="same") -> ba.BundleInputs:
    """A consistent non-Phase-3 session (docs/decisions/0244): no trial rows,
    ``rule_pulses`` rule-fired + ``manual`` hand-given REWARD lines."""
    b = good_bundle(n_trials=0, manual=manual)
    b.manifest["session_mode"] = mode
    b.manifest["schema_version"] = 5
    b.trial_header, b.trial_rows = {}, []
    b.streams = [ba.StreamFile("serial_full", "serial/x.csv", "/b/serial/x.csv", 10, True)]
    if task_stream:
        b.streams.append(ba.StreamFile(task_stream, "task/r.csv", "/b/task/r.csv", 10, True))
    extra = [(2000 + 400 * k, "REWARD,2,RULE,300") for k in range(rule_pulses)]
    b.serial_rows = serial_for([], manual=manual, extra=extra)
    pulses = rule_pulses if summary_pulses == "same" else summary_pulses
    b.summary = {"schema_version": 8, "manual_water": {"pulses": manual}}
    if pulses is not None:
        b.summary["estimated_water"] = {"pulses": pulses}
    if mode in ("free", "passive"):
        b.valve_liquids = valve_liquids.render(valve_liquids.default_grid("10% sucrose"),
                                               session_id=SID, task_valves=[])
    return b


def plan_with(loaded, liquid="sucrose_10pct"):
    """The part of a verified plan record the valve check reads."""
    return {"loaded": loaded,
            "settings": [{"setting": "protocol.reward_liquid", "value": liquid}]}


class TestValveLiquids(unittest.TestCase):
    """docs/decisions/0306: the grid frozen at Start agrees with the plan."""

    def setUp(self):
        self.grid = valve_liquids.default_grid("10% sucrose")

    def audit(self, *, grid=None, ports=("center",), plan=None, mode=None):
        b = mode_bundle(mode, manual=0) if mode else good_bundle()
        b.valve_liquids = valve_liquids.render(grid or self.grid, session_id=SID,
                                               task_valves=list(ports))
        b.plan = plan
        return ba.check_valve_liquids(b, SID)

    def test_older_bundle_is_not_checked(self):
        b = good_bundle()
        b.valve_liquids = None
        a = ba.audit_bundle(b)
        self.assertEqual(a.issues, [])
        self.assertIn("format < 10", a.not_checked["valves"])

    def test_matching_plan_is_ok(self):
        # A record's port-only map (string keys after JSON) is R2.
        self.assertEqual(self.audit(plan=plan_with({"2": "10% sucrose"})), ([], None))

    def test_r2_differs_from_the_plan(self):
        issues, _ = self.audit(plan=plan_with({"2": "10% sucrose", "0": "water"}))
        self.assertEqual([i.key.rsplit(":", 1)[1] for i in issues], ["left"])

    def test_task_valve_must_hold_the_procedure_liquid(self):
        grid = self.grid.with_cell("left", "R2", "water")
        issues, _ = self.audit(grid=grid, ports=("left",),
                               plan=plan_with({"2": "10% sucrose", "0": "water"}))
        self.assertEqual([i.key.split(":", 2)[2] for i in issues], ["task:left"])

    def test_other_valves_do_not_change_the_plan(self):
        grid = self.grid.with_cell("left", "R1", "water").with_cell("center", "R3", "water")
        self.assertEqual(self.audit(grid=grid, plan=plan_with({"2": "10% sucrose"})),
                         ([], None))

    def test_free_recording_has_no_task_valve(self):
        self.assertEqual(self.audit(mode="free", ports=()), ([], None))
        issues, _ = self.audit(mode="free")
        self.assertEqual([i.key.split(":", 2)[2] for i in issues], ["free_task_valve"])

    def test_unreadable_file_is_an_error(self):
        b = good_bundle()
        b.valve_liquids = '{"schema_version": 1, "valves": {"center": {}}}'
        issues, _ = ba.check_valve_liquids(b, SID)
        self.assertEqual([i.key.split(":", 2)[2] for i in issues], ["unreadable"])


class TestSessionModes(unittest.TestCase):
    """What a bundle must hold depends on its session_mode (docs/decisions/0244)."""

    def test_rules_session_audits_cleanly(self):
        a = ba.audit_bundle(mode_bundle("rules", rule_pulses=4,
                                        task_stream=ba.RULES_TASK_STREAM))
        self.assertEqual(a.issues, [])
        self.assertNotIn("rewards", a.not_checked)

    def test_rules_session_wants_its_own_task_file(self):
        self.assertEqual({"files:unlisted:rules_task"},
                         keys(ba.audit_bundle(mode_bundle("rules", rule_pulses=2))))

    def test_rules_pulse_count_is_checked_against_the_summary(self):
        b = mode_bundle("rules", rule_pulses=4, summary_pulses=3,
                        task_stream=ba.RULES_TASK_STREAM)
        self.assertEqual({"rewards:serial_vs_expected"}, keys(ba.audit_bundle(b)))

    def test_rules_without_a_pulse_count_is_not_checked(self):
        b = mode_bundle("rules", rule_pulses=4, summary_pulses=None,
                        task_stream=ba.RULES_TASK_STREAM)
        a = ba.audit_bundle(b)
        self.assertEqual(a.issues, [])
        self.assertIn("rewards", a.not_checked)

    def test_passive_session_needs_no_task_file(self):
        a = ba.audit_bundle(mode_bundle("passive", manual=0))
        self.assertEqual(a.issues, [])

    def test_free_recording_audits_cleanly(self):
        # docs/decisions/0284: no task file; every pulse was given by hand.
        a = ba.audit_bundle(mode_bundle("free", manual=2, summary_pulses=None))
        self.assertEqual(a.issues, [])
        self.assertNotIn("rewards", a.not_checked)

    def test_free_recording_pulse_nobody_pressed_is_an_error(self):
        b = mode_bundle("free", manual=1, summary_pulses=None)
        b.summary["manual_water"]["pulses"] = 0
        b.manual_pulse_rows = [{"counted": "0"}]
        b.delivery_rows = None
        a = ba.audit_bundle(b)
        self.assertEqual({"rewards:serial_vs_expected"}, keys(a))
        self.assertEqual(a.issues[0].severity, "error")

    def test_free_recording_without_a_pulse_count_is_not_checked(self):
        b = mode_bundle("free", manual=1, summary_pulses=None)
        del b.summary["manual_water"]
        a = ba.audit_bundle(b)
        self.assertNotIn("rewards", {i.check for i in a.issues})
        self.assertIn("rewards", a.not_checked)

    def test_bench_run_label_audits_like_a_real_session(self):
        # A Bench / Test Run is checked like any session (docs/decisions/0254).
        for b in (good_bundle(),
                  mode_bundle("rules", rule_pulses=2,
                              task_stream=ba.RULES_TASK_STREAM)):
            b.manifest["test"] = True
            b.session_meta = {"test": True}
            self.assertTrue(b.tags.is_test)
            self.assertEqual(ba.audit_bundle(b).issues, [])

    def test_phase3_without_trial_csv_still_warns(self):
        b = mode_bundle("phase3", manual=0)
        self.assertEqual({"files:unlisted:phase3_task"}, keys(ba.audit_bundle(b)))

    def test_unknown_mode_is_reported_and_checked_as_phase3(self):
        b = mode_bundle("sleep", manual=0)
        self.assertEqual({"identity:session_mode", "files:unlisted:phase3_task"},
                         keys(ba.audit_bundle(b)))

    def test_label_read_from_session_meta_when_manifest_lacks_it(self):
        b = mode_bundle("passive", manual=0)
        del b.manifest["session_mode"]
        b.session_meta = {"session_mode": "passive"}
        self.assertEqual(ba.audit_bundle(b).issues, [])


class TestGoldenFixture(unittest.TestCase):
    def test_loader_reads_the_committed_bundle(self):
        b = load_inputs(FIXTURE)
        self.assertIsNotNone(b.manifest)
        self.assertTrue(b.trial_rows)
        a = ba.audit_bundle(b)
        # The fixture deliberately omits the video file; nothing else is wrong.
        self.assertEqual([i.key for i in a.issues if i.severity == ba.ERROR],
                         ["files:600_20260101_120000:missing:camera_video"])
        self.assertIn("serial", a.not_checked)

    def test_golden_fixture_reads_as_a_cohort1_session(self):
        """docs/decisions/0244: a bundle without labels is phase3 / task / no
        group / not a test / no ephys."""
        b = load_inputs(FIXTURE)
        self.assertEqual(b.manifest["schema_version"], 4)
        self.assertNotIn("session_mode", b.manifest)
        self.assertEqual(b.tags.as_dict(), {
            "session_mode": "phase3", "epoch": "task", "session_group": None,
            "test": False, "ephys": None})


if __name__ == "__main__":
    unittest.main()
