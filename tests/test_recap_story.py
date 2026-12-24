"""fdb.recap_render.Story: big plays always get a card, the finish holds, merged labels read as totals. Synthetic rows, no DB."""
import unittest

from fdb import recap_render as R


def story(late_pts, min_pts=2.0, small_before=0):
    meta = {f: {"id": f, "abbr": f, "color": (1, 2, 3)} for f in ("A", "B")}
    windows = [{"slot": "s1", "t0": 0.0, "t1": 1000.0}, {"slot": "s2", "t0": 2000.0, "t1": 3000.0}]
    rows = [{"kind": "pregame", "t": 0.0, "cum_a": 0.0, "cum_b": 0.0, "wp_a": 0.5}]
    cum = {"A": 0.0, "B": 0.0}

    def play(t, f, pts, n):
        cum[f] += pts
        rows.append({"kind": "play", "t": t, "cum_a": cum["A"], "cum_b": cum["B"], "wp_a": 0.5, "swing": 0.0, "gsr": 100.0, "game_id": "g",
                     "parts": [{"f": f, "mfl_id": str(n), "name": f"P, {n}", "pts": pts, "events": {"TK": 1.0}}]})

    for n in range(small_before):
        play(998.0 + n * 0.1, "A", 3.0, n)
    for i, (t, pts) in enumerate(late_pts):
        play(t, "B", pts, 100 + i)
    for slot, t in (("s1", 1000.0), ("s2", 3000.0)):
        rows.append({"kind": "window_end", "t": t, "who": slot, "cum_a": cum["A"], "cum_b": cum["B"], "wp_a": 0.5})
    rows.append({"kind": "final", "t": 4000.0, "cum_a": cum["A"], "cum_b": cum["B"], "wp_a": 0.0})
    return R.Story(rows, {"windows": windows}, meta, "A", "B", 6.0, min_pts)


class StoryTest(unittest.TestCase):
    def test_big_play_at_the_buzzer_behind_a_full_feed_is_shown_on_time(self):
        S = story([(999.9, 23.2), (2999.9, 20.0)], small_before=8)
        big = [c for c in S.callouts if c["pts"] >= 20]
        self.assertEqual(len(big), 2)
        for c in big:
            seg = S.win_seg[c["win"]]
            self.assertAlmostEqual(c["vt"], c["vt0"])
            self.assertLessEqual(c["vt"] + c["hold"], seg["v1"] + 1e-6)

    def test_finish_holds_and_later_segments_shift(self):
        S = story([(2999.9, 20.0)])
        last = S.win_seg[1]
        self.assertGreaterEqual(last["v1"] - last["v0"] - last["d"], R.FINISH_HOLD - 1e-6)
        for a, b in zip(S.segs, S.segs[1:]):
            self.assertAlmostEqual(a["v1"], b["v0"])
        self.assertAlmostEqual(S.total, S.segs[-1]["v1"])
        self.assertAlmostEqual(S.pv(last["v1"] - 0.01), last["p0"] + last["d"])    # lines stand still in the tail
        self.assertAlmostEqual(S.states[-1]["vt"], S.segs[-1]["v0"])

    def test_high_threshold_never_hides_a_big_play(self):
        S = story([(500.0, 12.0)], min_pts=30.0)
        self.assertEqual([c["pts"] for c in S.callouts], [12.0])

    def test_merged_labels_and_no_raw_codes(self):
        self.assertEqual(R.merged_label({"RY": 24.0, "RA": 2.0}, 2), "2 plays · 24 rush yds")
        self.assertEqual(R.merged_label({"TGT": 2.0}, 2), "2 plays · targets")
        self.assertEqual(R.play_label({"TGT": 1.0}), "target")


if __name__ == "__main__":
    unittest.main()
