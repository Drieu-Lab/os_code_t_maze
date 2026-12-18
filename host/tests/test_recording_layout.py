"""Headless tests for the video-segment / tracking layout and its readers
(docs/decisions/0314).

Synthetic bundles of four kinds - an older single-file bundle, a session with
no video, one whose video was lost part-way, and one with several segments -
plus the failed-Start folders of docs/decisions/0297, read by the audit and the
offline tools. Nothing here writes outside a temporary folder.

Run from host/:  python -m unittest tests.test_recording_layout
"""

import io
import json
import os
import shutil
import tempfile
import unittest
import unittest.mock as mock
from contextlib import redirect_stderr, redirect_stdout

from tmaze.core.session import bundle_audit as ba
from tmaze.core.session import recording_layout as RL
from tmaze.core.session import session_registry
from tmaze.core.session.bundle_audit_inputs import load_inputs
from tests.test_bundle_audit import FIXTURE, SID, T0_S, good_bundle, keys

END_S = T0_S + 80          # good_bundle's session ends 80 s after Start


def seg(n, start, end, started_by="start", ended_by="stop", sid=SID):
    stem = RL.segment_stem(sid, n)
    return {"n": n, "video": f"video/{stem}.mp4", "sidecar": f"video/{stem}.csv",
            "camera_stats": f"video/{stem}_camera_stats.json",
            "start": None if start is None else {"wall": start},
            "end": None if end is None else {"wall": end},
            "started_by": started_by, "ended_by": ended_by}


def seg_data(n, start, end, rows=100):
    return ba.SegmentData(n=n, sidecar_rows=rows, sidecar_span_s=(start, end),
                          camera_stats={"counters": {"grabbed": rows, "saved": rows}})


def declared(segments, *, requested=True, tracking=True, times=None):
    """good_bundle with a format-12 video block and its loaded segment data."""
    b = good_bundle()
    b.manifest["video"] = {"requested": requested, "segments": segments}
    b.manifest["streams"] = {"tracking": RL.tracking_path(SID)} if tracking else {}
    b.segments = [seg_data(s["n"], (s["start"] or {}).get("wall", T0_S),
                           (s["end"] or {}).get("wall", END_S)) for s in segments]
    if segments:
        b.sidecar_span_s = b.segments[0].sidecar_span_s
    else:
        b.sidecar_rows = b.sidecar_span_s = b.camera_stats = None
        b.sidecar_header = {}
    if tracking:
        b.tracking_times = times if times is not None else \
            [T0_S + 0.5 * k for k in range(161)]
    return b


def issues_of(audit, check):
    return {i.key.split(":", 2)[2]: i.severity for i in audit.issues if i.check == check}


class TestLayout(unittest.TestCase):
    def test_older_manifest_is_one_undeclared_segment(self):
        lay = RL.from_manifest({"streams": {"camera_video": "video/a.mp4",
                                            "camera_sidecar": "video/a.csv"}})
        self.assertFalse(lay.declared)
        self.assertEqual([s.video for s in lay.segments], ["video/a.mp4"])
        self.assertEqual(RL.single_video_problem(lay), "")

    def test_no_video_and_no_block(self):
        lay = RL.from_manifest({"streams": {}})
        self.assertEqual((lay.declared, lay.segments), (False, ()))

    def test_several_segments_are_refused_by_one_video_tools(self):
        lay = RL.from_manifest({"video": {"requested": True, "segments": [
            seg(1, T0_S, T0_S + 10, ended_by="operator"),
            seg(2, T0_S + 20, END_S, started_by="operator")]}})
        self.assertEqual([s.video for s in lay.segments],
                         [f"video/{SID}.mp4", f"video/{SID}_v02.mp4"])
        self.assertIn("2 video segments", RL.single_video_problem(lay))

    def test_unreadable_blocks(self):
        bad = [{"video": []}, {"video": {"segments": []}},
               {"video": {"requested": True, "segments": [{"n": 2, "video": "v.mp4",
                                                            "started_by": "start"}]}},
               {"video": {"requested": True, "segments": [dict(seg(1, 0, 1), ended_by="crash")]}},
               {"video": {"requested": True, "segments": [dict(seg(1, 0, 1), video=r"C:\x.mp4")]}},
               {"video": {"requested": True, "segments": [dict(seg(1, 0, 1), sidecar="../x.csv")]}}]
        for m in bad:
            lay = RL.from_manifest(m)
            self.assertTrue(lay.problem, m)
            self.assertIn("unreadable video layout", RL.single_video_problem(lay))

    def test_written_segment_reads_back_and_ends_once(self):
        s = RL.new_segment(1, f"video/{SID}.mp4", f"video/{SID}.csv", {"wall": T0_S}, "start")
        self.assertTrue(RL.end_segment(s, {"wall": END_S}, "lost"))
        self.assertFalse(RL.end_segment(s, {"wall": END_S + 1}, "stop"))
        (got,) = RL.from_manifest({"video": {"requested": True, "segments": [s]}}).segments
        self.assertEqual((got.start_s, got.end_s, got.ended_by), (T0_S, END_S, "lost"))
        with self.assertRaises(ValueError):
            RL.new_segment(2, "v.mp4", None, {}, "crash")
        with self.assertRaises(ValueError):
            RL.end_segment(RL.new_segment(1, "v.mp4", None, {}, "start"), None, "crash")

    def test_segment_names(self):
        self.assertEqual(RL.segment_stem(SID, 1), SID)
        self.assertEqual(RL.segment_stem(SID, 12), f"{SID}_v12")

    def test_gaps_count_the_edges(self):
        self.assertEqual(RL.gaps([3, 4, 12], 0, 20, 5), [(4, 12), (12, 20)])
        self.assertEqual(RL.gaps([], 0, 4, 5), [])
        self.assertEqual(RL.gaps([1], None, None, 5), [])

    def test_tracking_times(self):
        header, times = RL.tracking_times(
            ["# session_id: x", ",".join(RL.TRACKING_COLUMNS), "1.5,1,1,,,", "bad,2,2,,,", "2.5,3,3,,1,0"])
        self.assertEqual(header, {"session_id": "x"})
        self.assertEqual(times, [1.5, 2.5])


class TestAuditDeclared(unittest.TestCase):
    """The audit on format-12 layouts (BundleInputs built directly)."""

    def test_filmed_throughout_is_ok(self):
        a = ba.audit_bundle(declared([seg(1, T0_S, END_S)]))
        self.assertEqual(a.issues, [])
        self.assertNotIn("video", a.not_checked)
        self.assertNotIn("tracking", a.not_checked)

    def test_video_deliberately_off_is_a_note(self):
        a = ba.audit_bundle(declared([], requested=False))
        self.assertEqual(issues_of(a, "video"), {"off": ba.NOTE})
        self.assertEqual(a.status, "ok")

    def test_requested_video_never_saved_is_an_error(self):
        a = ba.audit_bundle(declared([], requested=True))
        self.assertEqual(issues_of(a, "video"), {"none": ba.ERROR})

    def test_lost_video_is_a_warning_with_its_interval(self):
        a = ba.audit_bundle(declared([seg(1, T0_S, T0_S + 30, ended_by="lost")]))
        (issue,) = [i for i in a.issues if i.check == "video"]
        self.assertEqual((issue.severity, issue.key.split(":", 2)[2]), (ba.WARNING, "gap:1:lost"))
        self.assertIn("30 s to 80 s", issue.text)

    def test_unknown_end_is_a_warning(self):
        a = ba.audit_bundle(declared([seg(1, T0_S, None, ended_by=None)]))
        self.assertEqual(issues_of(a, "video"), {"unclosed:1": ba.WARNING})
        b = declared([seg(1, T0_S, None, ended_by=None)])
        b.segments[0].sidecar_span_s = (T0_S, T0_S + 30)
        self.assertEqual(issues_of(ba.audit_bundle(b), "video"),
                         {"unclosed:1": ba.WARNING, "gap:1:unknown": ba.WARNING})

    def test_files_still_open_at_stop_are_an_error(self):
        s = dict(seg(1, T0_S, END_S, ended_by="lost"), close_incomplete=True)
        self.assertEqual(issues_of(ba.audit_bundle(declared([s])), "video"),
                         {"close_incomplete:1": ba.ERROR})

    def test_a_sidecar_short_of_its_declared_bounds_is_a_warning(self):
        """D-10 (ADR-0321): the gap check uses the declared bounds, so the
        saved frames are compared with them too."""
        b = declared([seg(1, T0_S, END_S)])
        b.segments[0].sidecar_span_s = (T0_S + 20, END_S - 30)
        a = ba.audit_bundle(b)
        self.assertEqual(issues_of(a, "video"), {"short:1": ba.WARNING})
        (issue,) = [i for i in a.issues if i.check == "video"]
        self.assertIn("20 s after the segment start", issue.text)
        self.assertIn("30 s before the segment end", issue.text)

    def test_a_short_end_within_the_slack_is_fine(self):
        b = declared([seg(1, T0_S, END_S)])
        b.segments[0].sidecar_span_s = (T0_S + 2, END_S - ba.VIDEO_COVER_SLACK_S)
        self.assertEqual(issues_of(ba.audit_bundle(b), "video"), {})

    def test_a_segment_with_no_saved_frame_is_an_error(self):
        b = declared([seg(1, T0_S, END_S)])
        b.segments[0].sidecar_rows = 0
        b.segments[0].sidecar_span_s = None
        b.segments[0].camera_stats = {"counters": {"grabbed": 0, "saved": 0}}
        self.assertEqual(issues_of(ba.audit_bundle(b), "video"), {"empty:1": ba.ERROR})

    def test_a_missing_sidecar_is_reported_once_with_the_files(self):
        b = declared([seg(1, T0_S, END_S)])
        b.segments[0].sidecar_rows = b.segments[0].sidecar_span_s = None
        b.segments[0].camera_stats = None
        self.assertEqual(issues_of(ba.audit_bundle(b), "video"), {})

    def test_off_and_on_again_is_coverage_not_a_fault(self):
        b = declared([seg(1, T0_S, T0_S + 20, ended_by="operator"),
                      seg(2, T0_S + 40, END_S, started_by="operator")])
        a = ba.audit_bundle(b)
        self.assertEqual(issues_of(a, "video"), {"gap:1:operator": ba.NOTE})
        self.assertEqual(a.status, "ok")

    def test_video_turned_on_after_start(self):
        a = ba.audit_bundle(declared([seg(1, T0_S + 30, END_S, started_by="operator")],
                                     requested=False))
        self.assertEqual(issues_of(a, "video"), {"gap:0:operator": ba.NOTE})

    def test_late_first_segment_and_frames_checked_per_segment(self):
        b = declared([seg(1, T0_S + 20, T0_S + 30, ended_by="operator"),
                      seg(2, T0_S + 40, END_S, started_by="operator")])
        b.segments[1].sidecar_rows = 90
        b.segments[1].camera_stats["counters"]["incomplete"] = 5
        a = ba.audit_bundle(b)
        self.assertEqual(issues_of(a, "video"), {
            "gap:0:start": ba.WARNING, "gap:1:operator": ba.NOTE,
            "sidecar_rows:2": ba.ERROR, "lost_frames:2": ba.WARNING})

    def test_missing_segment_files(self):
        b = declared([seg(1, T0_S, T0_S + 20, ended_by="operator"),
                      seg(2, T0_S + 40, END_S, started_by="operator")])
        b.segments[1].missing = ["video", "sidecar"]
        a = ba.audit_bundle(b)
        self.assertEqual(issues_of(a, "files"), {"missing:segment2:video": ba.ERROR,
                                                 "missing:segment2:sidecar": ba.ERROR})

    def test_unreadable_block_is_an_error(self):
        b = declared([seg(1, T0_S, END_S)])
        b.manifest["video"] = {"requested": "yes", "segments": []}
        self.assertEqual(issues_of(ba.audit_bundle(b), "video"), {"layout": ba.ERROR})

    def test_tracking_missing_or_with_gaps(self):
        a = ba.audit_bundle(declared([seg(1, T0_S, END_S)], tracking=False))
        self.assertEqual(issues_of(a, "tracking"), {"missing": ba.ERROR})
        times = [T0_S + k for k in range(20)] + [T0_S + k for k in range(40, 81)]
        a = ba.audit_bundle(declared([seg(1, T0_S, END_S)], times=times))
        (issue,) = [i for i in a.issues if i.check == "tracking"]
        self.assertEqual(issue.severity, ba.WARNING)
        self.assertIn("19 s to 40 s", issue.text)

    def test_tracking_off_at_start(self):
        """The operator's tracking switch explains an empty file or a late
        first row (docs/decisions/0315); a file that never says so does not."""
        b = declared([seg(1, T0_S, END_S)], times=[])
        self.assertEqual(issues_of(ba.audit_bundle(b), "tracking"), {"empty": ba.ERROR})
        b.tracking_header = {"tracking_on_at_start": "no"}
        self.assertEqual(issues_of(ba.audit_bundle(b), "tracking"), {"off": ba.NOTE})
        late = [T0_S + 30 + k for k in range(51)]
        b = declared([seg(1, T0_S, END_S)], times=late)
        b.tracking_header = {"tracking_on_at_start": "no"}
        self.assertEqual(issues_of(ba.audit_bundle(b), "tracking"), {"gap:0": ba.NOTE})
        b.tracking_header = {"tracking_on_at_start": "yes"}
        self.assertEqual(issues_of(ba.audit_bundle(b), "tracking"), {"gap:0": ba.WARNING})

    def test_tracking_continues_while_video_is_off(self):
        b = declared([seg(1, T0_S, T0_S + 20, ended_by="operator"),
                      seg(2, T0_S + 40, END_S, started_by="operator")])
        self.assertEqual(issues_of(ba.audit_bundle(b), "tracking"), {})

    def test_older_bundle_has_no_tracking_to_check(self):
        a = ba.audit_bundle(good_bundle())
        self.assertEqual(a.issues, [])
        self.assertNotIn("tracking", a.not_checked)


class _Folder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="test_recording_layout_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def bundle(self, sid, *, manifest=None, videos=(1,), marker=None, unpublished=False):
        """A minimal folder: manifest (unless ``manifest is False``), one
        decodable-looking file per video segment, optional failure markers."""
        folder = os.path.join(self.tmp, sid)
        os.makedirs(os.path.join(folder, "video"))
        for n in videos:
            stem = RL.segment_stem(sid, n)
            for ext in (".mp4", ".csv"):
                with open(os.path.join(folder, "video", stem + ext), "w") as fh:
                    fh.write("x\n")
        if manifest is not False:
            data = manifest or {"session_id": sid, "streams": {
                "camera_video": f"video/{sid}.mp4", "camera_sidecar": f"video/{sid}.csv"}}
            name = RL.UNPUBLISHED if unpublished else f"session_{sid}.json"
            with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
                json.dump(data, fh)
        if marker:
            with open(os.path.join(folder, RL.START_FAILED), "w") as fh:
                fh.write("Start not confirmed. Preserve this folder.\n")
        return folder

    def multi(self, sid):
        return self.bundle(sid, videos=(1, 2), manifest={
            "session_id": sid, "streams": {"tracking": RL.tracking_path(sid)},
            "video": {"requested": True, "segments": [
                seg(1, T0_S, T0_S + 20, ended_by="operator", sid=sid),
                seg(2, T0_S + 40, END_S, started_by="operator", sid=sid)]}})


FAILED = "600_20261215_110000"
RETRY = "600_20261215_110005"
OLD = "600_20260901_100000"


class TestFailedStart(_Folder):
    """DC06b-FAILED-READERS: a failed Start whose marker could not be removed
    or whose manifest was moved, next to the healthy retry and an older
    unmarked recording."""

    def setUp(self):
        super().setUp()
        self.locked = self.bundle(FAILED, marker=True)
        self.moved = self.bundle("600_20261215_105955", unpublished=True, marker=True)
        self.moved_no_marker = self.bundle("600_20261215_105950", unpublished=True)
        self.retry = self.bundle(RETRY)
        self.old = self.bundle(OLD)

    def test_the_audit_reports_an_unconfirmed_start(self):
        for folder in (self.locked, self.moved, self.moved_no_marker):
            a = ba.audit_bundle(load_inputs(folder))
            self.assertEqual(a.status, "errors", folder)
            self.assertIn("start_not_confirmed", issues_of(a, "files"), folder)
        for folder in (self.retry, self.old):
            self.assertNotIn("start_not_confirmed",
                             issues_of(ba.audit_bundle(load_inputs(folder)), "files"))

    def test_offline_tracking_leaves_failed_starts_out(self):
        from tmaze.core import offline_track as OT
        self.assertEqual([os.path.basename(b) for b in OT.find_bundles(self.tmp)],
                         [OLD, RETRY])

    def test_offline_tracking_refuses_a_named_failed_start(self):
        from tmaze.tools import offline_track as tool
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            code = tool.main([self.locked])
        self.assertEqual(code, 2)
        self.assertIn("Start was not confirmed", err.getvalue())

    def test_the_registry_still_skips_every_marked_folder(self):
        self.assertEqual([os.path.basename(b) for b in session_registry.scan(self.tmp)],
                         [OLD, RETRY])


class TestLoaderSegments(_Folder):
    def test_loader_reads_every_declared_segment_and_tracking(self):
        sid = "600_20261216_090000"
        folder = self.multi(sid)
        with open(os.path.join(folder, "video", RL.segment_stem(sid, 2) + ".csv"), "w") as fh:
            fh.write("# session_id: x\nframe_idx,host_unix_s,cam_timestamp\n0,%f,\n1,%f,\n"
                     % (T0_S + 40, END_S))
        os.makedirs(os.path.join(folder, "tracking"))
        with open(os.path.join(folder, *RL.tracking_path(sid).split("/")), "w") as fh:
            fh.write("# tracking_on_at_start: yes\n" + ",".join(RL.TRACKING_COLUMNS)
                     + "\n%f,1,1,,1,0\n%f,2,2,,,\n" % (T0_S, END_S))
        os.remove(os.path.join(folder, "video", sid + ".mp4"))
        b = load_inputs(folder)
        self.assertEqual([s.n for s in b.segments], [1, 2])
        self.assertEqual(b.segments[0].missing, ["video", "camera_stats"])
        self.assertEqual(b.segments[1].missing, ["camera_stats"])
        self.assertEqual(b.segments[1].sidecar_rows, 2)
        self.assertEqual(b.segments[1].sidecar_span_s, (T0_S + 40, END_S))
        self.assertEqual(b.tracking_times, [T0_S, END_S])
        self.assertEqual(b.tracking_header, {"tracking_on_at_start": "yes"})

    def test_an_empty_or_unreadable_later_sidecar_is_an_error(self):
        """Review D (ADR-0321): only segment 1's sidecar is also a listed
        stream, so a later one that is empty or cannot be read must be
        reported by the segment check itself."""
        from tmaze.core.session import bundle_audit_inputs as BI
        sid = "600_20261216_091000"
        folder = self.multi(sid)
        second = os.path.join(folder, "video", RL.segment_stem(sid, 2) + ".csv")
        with open(second, "w") as fh:
            fh.write("")
        self.assertEqual(load_inputs(folder).segments[1].sidecar_rows, 0)
        self.assertEqual(issues_of(ba.audit_bundle(load_inputs(folder)), "video")
                         .get("empty:2"), ba.ERROR)
        real = BI._text
        with mock.patch.object(BI, "_text", side_effect=lambda p: None
                               if os.path.normcase(p) == os.path.normcase(second)
                               else real(p)):
            a = ba.audit_bundle(load_inputs(folder))
        self.assertEqual(issues_of(a, "video").get("unreadable:2"), ba.ERROR)
        self.assertEqual(a.status, "errors")

    def test_older_bundle_loads_no_segment_list(self):
        b = load_inputs(FIXTURE)
        self.assertEqual(b.segments, [])
        self.assertIsNone(b.tracking_times)
        self.assertEqual(b.tracking_header, {})


class TestOneVideoTools(_Folder):
    """Each one-video tool reports the limitation instead of reading the
    first file as the whole session; older bundles are unchanged."""

    def setUp(self):
        super().setUp()
        self.sid = "600_20261216_100000"
        self.many = self.multi(self.sid)
        self.one = self.bundle(OLD)

    def test_single_video_in(self):
        self.assertEqual(RL.single_video_in(self.one),
                         (os.path.join(self.one, "video", OLD + ".mp4"), ""))
        path, why = RL.single_video_in(self.many)
        self.assertIsNone(path)
        self.assertIn("2 video segments", why)
        off = self.bundle("600_20261216_110000", videos=(), manifest={
            "session_id": "x", "video": {"requested": False, "segments": []}})
        self.assertEqual(RL.single_video_in(off), (None, ""))

    def _tools_refuse(self, folder, words):
        from tmaze.core import offline_track
        from tmaze.tools import sync_fit
        path, why = RL.single_video_in(folder)
        self.assertIsNone(path)
        self.assertIn(words, why)
        sid = os.path.basename(folder)
        self.assertIsNone(offline_track.find_video(folder, sid))
        self.assertIn(words, offline_track.video_problem(folder))
        with self.assertRaises(sync_fit.VideoLayoutUnsupported):
            sync_fit._video_path(folder, sid)

    def test_a_video_the_manifest_never_confirmed_is_not_read(self):
        sid = "600_20261216_120000"
        off = self.bundle(sid, manifest={
            "session_id": sid, "video": {"requested": False, "segments": []}})
        self._tools_refuse(off, "not a video segment the manifest confirmed")

    def test_a_damaged_manifest_with_several_files_is_not_read(self):
        with open(os.path.join(self.many, f"session_{self.sid}.json"), "w") as fh:
            fh.write("{ broken")
        self._tools_refuse(self.many, "could not be read")

    def test_later_segment_files_without_a_manifest_are_not_read(self):
        sid = "600_20261216_130000"
        folder = self.bundle(sid, videos=(1, 2), manifest=False)
        self._tools_refuse(folder, "no manifest lists them")

    def test_older_single_file_bundles_still_read(self):
        from tmaze.core import offline_track
        from tmaze.tools import sync_fit
        bare = self.bundle("600_20260901_110000", manifest=False)
        for folder in (self.one, bare):
            sid = os.path.basename(folder)
            want = os.path.join(folder, "video", sid + ".mp4")
            self.assertEqual(RL.single_video_in(folder), (want, ""))
            self.assertEqual(offline_track.find_video(folder, sid), want)
            self.assertEqual(sync_fit._video_path(folder, sid), want)

    def test_offline_track_skips_a_segmented_session(self):
        from tmaze.tools import offline_track as tool
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            ok = tool.run_one(self.many, tool._build_parser().parse_args([self.many]))
        self.assertFalse(ok)
        self.assertIn("2 video segments", err.getvalue())

    def test_sync_fit_reports_the_limitation(self):
        from tmaze.tools import sync_fit
        with self.assertRaisesRegex(sync_fit.VideoLayoutUnsupported, "2 video segments"):
            sync_fit._video_path(self.many, self.sid)
        with self.assertRaisesRegex(sync_fit.VideoLayoutUnsupported, "2 video segments"):
            sync_fit.analyze_bundle(self.many)
        r = sync_fit.fit_one_bundle(self.many, refit=True)
        self.assertEqual(r.bucket, sync_fit.FIT_SKIPPED)
        self.assertIn("2 video segments", r.detail)
        self.assertEqual(sync_fit._video_path(self.one, OLD),
                         os.path.join(self.one, "video", OLD + ".mp4"))

    def test_dlc_offline_lists_but_does_not_run_a_segmented_session(self):
        from tmaze.tools import dlc_offline
        unsupported = {}
        sessions = dlc_offline.dlc_sessions({self.sid: self.many, OLD: self.one}, unsupported)
        self.assertEqual(list(sessions), [OLD])
        self.assertEqual(list(unsupported), [self.sid])
        self.assertIn("2 video segments", unsupported[self.sid])

    def test_the_example_loader_warns_about_segment_1(self):
        from tests.test_load_bundle_example import _load_example
        ex = _load_example()
        b = ex.load_bundle(self.many)
        self.assertEqual([s["n"] for s in b["video_segments"]], [1, 2])
        text = "\n".join(ex.summarize(b))
        self.assertIn("video segments: 2", text)
        self.assertIn("segment 1 only", text)
        self.assertIsNone(ex.load_bundle(self.one)["video_segments"])
        self.assertNotIn("video segments", "\n".join(ex.summarize(ex.load_bundle(self.one))))

    def test_shared_find_video_refuses_a_segmented_session(self):
        from tmaze.core import offline_track as OT
        self.assertIsNone(OT.find_video(self.many, self.sid))
        self.assertIn("2 video segments", OT.video_problem(self.many))
        self.assertEqual(OT.find_video(self.one, OLD),
                         os.path.join(self.one, "video", OLD + ".mp4"))
        self.assertEqual(OT.video_problem(self.one), "")


if __name__ == "__main__":
    unittest.main()
