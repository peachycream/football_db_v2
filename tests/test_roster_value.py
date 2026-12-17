"""Phase 19 roster value (fdb/roster_value.py, app/roster_value.py, schema 063). Synthetic data only; nothing touches the real DB."""
import itertools
import json
import os
import random
import unittest
from unittest import mock

from fdb import builders, registry
from fdb import roster_value as R
from tests.helpers import TempEnv

STARTERS = json.dumps({"count": "5", "idp_starters": "2", "iop_starters": "3",
                       "position": [{"limit": "1-2", "name": "QB"}, {"limit": "1-3", "name": "RB"}, {"limit": "1-3", "name": "WR"},
                                    {"limit": "0-1", "name": "TE"}, {"limit": "1-2", "name": "DE"}, {"limit": "0-2", "name": "LB"}]})
SLOTS = R.parse_slots(STARTERS)
NOW = "2026-09-26T17:00:00Z"        # 2026 weeks 1-2 complete, week 3 not (tests/fixtures/games_2025_2026.csv)


def brute(pool, slots, skip=None):
    """The best lineup by trying every subset of the right size under the slot rules (the oracle the greedy is pinned to)."""
    best = None
    pool = [p for p in pool if p[0] != skip]
    sides = ((R.OFFENSE, slots["off"]), (R.IDP, slots["idp"]))
    totals = []
    for names, size in sides:
        side = [p for p in pool if p[1] in names]
        top = None
        for combo in itertools.combinations(side, min(size, len(side))):
            counts = {n: sum(1 for p in combo if p[1] == n) for n in names}
            if all(slots["pos"].get(n, (0, 0))[0] <= c <= slots["pos"].get(n, (0, 0))[1] for n, c in counts.items()):
                s = sum(p[2] for p in combo)
                top = s if top is None or s > top else top
        totals.append(top)
    return None if any(t is None for t in totals) else round(sum(totals), 4)


class Slots(unittest.TestCase):
    def test_parse_ranges_single_limits_and_missing_iop(self):
        s = R.parse_slots(json.dumps({"count": "4", "idp_starters": "1", "position": [{"limit": "2", "name": "QB"}, {"limit": "1-3", "name": "DE"}]}))
        self.assertEqual(s["pos"], {"QB": (2, 2), "DE": (1, 3)})
        self.assertEqual((s["off"], s["idp"]), (3, 1))        # iop_starters absent: count - idp

    def test_check_slots_names_the_problem(self):
        bad = dict(SLOTS, off=1)
        self.assertTrue(any("exceed" in m for m in R.check_slots(bad)))
        self.assertTrue(any("cannot fill" in m for m in R.check_slots(dict(SLOTS, idp=5, count=8))))
        self.assertTrue(any("neither offense nor IDP" in m for m in R.check_slots({"pos": {"PK": (1, 1)}, "off": 0, "idp": 0, "count": 0})))
        self.assertEqual(R.check_slots(SLOTS), [])


class Greedy(unittest.TestCase):
    def test_best_lineup_equals_brute_force_including_negative_scores(self):
        rnd = random.Random(19)
        for _ in range(60):
            pool = [(f"p{i}", rnd.choice(R.OFFENSE[:3] + ("TE", "DE", "LB")), round(rnd.uniform(-4, 30), 1)) for i in range(rnd.randint(9, 12))]
            want = brute(pool, SLOTS)
            if want is None:
                continue
            self.assertEqual(R.best_lineup(pool, SLOTS)[1], want, pool)
            ids, total, impacts = R.evaluate(pool, SLOTS)
            self.assertEqual(total, want)
            for pid in ids:      # impact = best with him - best without him
                without = brute(pool, SLOTS, skip=pid)
                if without is not None:
                    self.assertAlmostEqual(impacts[pid], max(0.0, total - without), places=3)
            self.assertTrue(all(v == 0 for k, v in impacts.items() if k not in ids))

    def test_second_qb_behind_a_starter_has_no_impact_and_a_benched_star_does(self):
        pool = [("q1", "QB", 25.0), ("q2", "QB", 3.0), ("r1", "RB", 14.0), ("r2", "RB", 9.0), ("w1", "WR", 20.0), ("w2", "WR", 6.0),
                ("w3", "WR", 5.0), ("t1", "TE", 2.0), ("d1", "DE", 8.0), ("d2", "DE", 7.0), ("l1", "LB", 4.0)]
        ids, total, imp = R.evaluate(pool, SLOTS)
        self.assertNotIn("q2", ids)
        self.assertEqual(imp["q1"], 25.0 - 3.0)                    # without q1, q2 steps in
        self.assertEqual(imp["w1"], 20.0 - 6.0)                    # the next WR (w2) takes the slot
        self.assertEqual(sorted(i for i in imp if imp[i] > 0), sorted(i for i in ids if imp[i] > 0))

    def test_ties_are_deterministic(self):
        pool = [("a", "QB", 10.0), ("b", "QB", 10.0), ("r", "RB", 5.0), ("w", "WR", 5.0), ("t", "TE", 5.0), ("d", "DE", 5.0), ("l", "LB", 5.0)]
        self.assertEqual(R.evaluate(pool, SLOTS), R.evaluate(list(reversed(pool)), SLOTS))


class Verdicts(unittest.TestCase):
    P = {"weeks_rostered": 10, "weeks_active": 7, "weeks_lineup_impact": 3, "age": 29.0, "draft_year": 2020}

    def test_bands_basis_hold_and_short_stint(self):
        st = dict(R.DEFAULTS)
        self.assertEqual(R.verdict(self.P, 2026, st)["verdict"], "Core")                                  # 70% >= 60%
        self.assertEqual(R.verdict(self.P, 2026, dict(st, basis="impact"))["verdict"], "Situational")     # 30%
        low = dict(self.P, weeks_active=1, weeks_lineup_impact=1)
        self.assertEqual(R.verdict(low, 2026, st)["verdict"], "Clogger")
        young = dict(low, age=22.5)
        self.assertEqual(R.verdict(young, 2026, st), {"rate": 0.1, "verdict": "Hold", "hold": True})
        self.assertEqual(R.verdict(dict(low, draft_year=2025), 2026, st)["verdict"], "Hold")           # drafted within 2 seasons
        self.assertEqual(R.verdict(dict(self.P, weeks_rostered=2), 2026, st)["verdict"], "Short stint")
        self.assertEqual(R.verdict(low, 2026, dict(st, situational=0.1))["verdict"], "Situational")    # edge: >= the band

    def test_age_at_uses_september_first(self):
        self.assertEqual(R.age_at("2002-09-01", 2026), 24.0)
        self.assertIsNone(R.age_at(None, 2026))


def seed(c, *, week3_lineup=False, bad_position=False):
    """One league (L), season 2026, my franchise F, weeks 1-2 final (and a week 3 that is not)."""
    c.execute("PRAGMA foreign_keys = OFF")
    c.execute("INSERT INTO core_mfl_league (season, league_id, id, starters, load_id) VALUES (2026, 'L', 'L', ?, 1)", (STARTERS,))
    c.execute("INSERT INTO my_franchises (platform, league_id, season, name, my_franchise) VALUES ('mfl', 'L', 2026, 'Test League', 'F')")
    for wk, day in ((1, "2026-09-10"), (2, "2026-09-17")):
        c.execute("INSERT INTO core_schedule (season, game_type, week, gameday, gametime, away_team, home_team, season_type, result, load_id) "
                  "VALUES (2026, 'REG', ?, ?, '13:00', 'AAA', 'BBB', 'REG', 3, 1)", (wk, day))
    c.execute("INSERT INTO core_schedule (season, game_type, week, gameday, gametime, away_team, home_team, season_type, load_id) "
              "VALUES (2026, 'REG', 3, '2026-09-24', '20:15', 'AAA', 'BBB', 'REG', 1)")
    roster = [("q1", "QB"), ("q2", "QB"), ("r1", "RB"), ("r2", "RB"), ("w1", "WR"), ("w2", "WR"), ("w3", "WR"), ("t1", "TE"), ("d1", "DE"),
              ("d2", "DE"), ("l1", "LB"), ("0850", "QB")]            # 0850 is a devy placeholder id: out
    for mid, pos in roster:
        c.execute("INSERT INTO core_mfl_players (season, league_id, id, name, position, team, load_id) VALUES (2026, 'L', ?, ?, ?, 'AAA', 1)",
                  (mid, f"Name {mid}", "K" if bad_position and mid == "t1" else pos))
    scores = {1: {"q1": 25, "q2": 3, "r1": 14, "r2": 9, "w1": 20, "w2": 6, "w3": 5, "t1": 2, "d1": 8, "d2": 7, "l1": 4, "0850": 0},
              2: {"q1": 10, "q2": 22, "r1": 3, "r2": 9, "w1": 12, "w2": 6, "w3": 5, "t1": 2, "d1": 8, "d2": 1, "l1": 4, "0850": 0}}
    started = {1: {"q1", "r1", "w1", "d1", "d2"}, 2: {"q1", "r1", "w1", "d1", "d2"}}   # 3 offense + 2 IDP, as the slot rules say
    for wk in (1, 2) + ((3,) if week3_lineup else ()):
        sc = scores[min(wk, 2)]
        for mid, _ in roster:
            st = "starter" if mid in started[min(wk, 2)] else "nonstarter"
            c.execute("INSERT INTO core_mfl_lineups (season, season_type, week, league_id, franchise_id, id, status, score, load_id) "
                      "VALUES (2026, 'REG', ?, 'L', 'F', ?, ?, ?, 1)", (wk, mid, st, None if mid == "t1" else float(sc[mid])))
    # MFL's own best lineup, computed with the oracle (devy excluded), is what opt_pts must equal
    for wk in (1, 2):
        pool = [(m, p, float(scores[wk][m])) for m, p in roster if m != "0850"]
        c.execute("INSERT INTO core_mfl_weekly_results (season, season_type, week, league_id, id, opponent_id, score, adj_score, opt_pts, load_id) "
                  "VALUES (2026, 'REG', ?, 'L', 'F', 'G', ?, NULL, ?, 1)",
                  (wk, float(sum(scores[wk][m] for m in started[wk])), brute(pool, SLOTS)))


class Build(unittest.TestCase):
    def setUp(self):
        self.env = TempEnv().__enter__()
        self.patch = mock.patch.dict(os.environ, {"FDB_NOW": NOW})
        self.patch.start()
        self.c = self.env.conn()
        self.c.execute("INSERT INTO load_log (load_id, loader, scope, raw_path, raw_sha256, rows_in) VALUES (1, 't', 's', 'p', 'h', 0)")

    def tearDown(self):
        try:
            self.c.close()
        except Exception:
            pass
        self.patch.stop()
        self.env.__exit__(None, None, None)

    def count(self, t):
        return self.c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]

    def test_build_counts_parity_idempotence_and_scope(self):
        seed(self.c, week3_lineup=True)
        r = R.build(self.c)
        self.assertEqual(r["failures"], [], r)
        self.assertEqual(self.count("mart_roster_value_lineup"), 2)                # week 3 is not final; left out
        self.assertEqual(self.count("mart_roster_value_week"), 2 * 11)             # devy id 0850 left out
        self.assertIn("not final", r["summary"])
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM mart_roster_value_week WHERE mfl_id = '0850'").fetchone()[0], 0)
        wk = {(x["week"], x["mfl_id"]): x for x in self.c.execute("SELECT * FROM mart_roster_value_week")}
        self.assertEqual(wk[(1, "t1")]["score"], 0.0)                               # no score reported = 0
        self.assertEqual(wk[(1, "q2")]["lineup_impact"], 0.0)
        self.assertEqual(wk[(2, "q2")]["in_best"], 1)                               # benched while the best lineup's QB: week 2
        self.assertEqual(wk[(2, "q2")]["lineup_impact"], 22.0 - 10.0)
        lu = self.c.execute("SELECT best_pts, actual_pts, opt_pts FROM mart_roster_value_lineup WHERE week = 2").fetchone()
        self.assertEqual(lu["best_pts"], lu["opt_pts"])
        self.assertGreater(lu["best_pts"], lu["actual_pts"])
        v = {x["mfl_id"]: x for x in self.c.execute("SELECT * FROM mart_roster_value")}
        self.assertEqual((v["q2"]["weeks_rostered"], v["q2"]["weeks_started"], v["q2"]["weeks_in_best"], v["q2"]["weeks_lineup_impact"]), (2, 0, 1, 1))
        self.assertEqual(v["q2"]["weeks_benched_in_best"], 1)
        self.assertEqual(v["q1"]["weeks_started"], 2)
        h = R.fingerprint(self.c)
        again = R.build(self.c)
        self.assertEqual(again["failures"], [])
        self.assertIn("unchanged", again["summary"])
        self.assertEqual(h, R.fingerprint(self.c))

    def test_parity_failure_rolls_back_and_keeps_the_old_rows(self):
        seed(self.c)
        self.assertEqual(R.build(self.c)["failures"], [])
        before = R.fingerprint(self.c)
        self.c.execute("UPDATE core_mfl_weekly_results SET opt_pts = opt_pts + 5 WHERE week = 1")
        r = R.build(self.c)
        self.assertTrue(any("opt_pts" in f for f in r["failures"]), r)
        self.assertEqual(R.fingerprint(self.c), before)

    def test_started_points_must_match_mfls_score(self):
        seed(self.c)
        self.c.execute("UPDATE core_mfl_weekly_results SET score = score + 3 WHERE week = 2")
        r = R.build(self.c)
        self.assertTrue(any("reported score" in f for f in r["failures"]), r)
        self.assertEqual(self.count("mart_roster_value_week"), 0)

    def test_unknown_position_fails_before_any_write(self):
        seed(self.c, bad_position=True)
        r = R.build(self.c)
        self.assertTrue(any("position K" in f for f in r["failures"]), r)
        self.assertEqual(self.count("mart_roster_value_week"), 0)

    def test_unsolvable_slot_rules_fail(self):
        seed(self.c)
        self.c.execute("UPDATE core_mfl_league SET starters = ?", (json.dumps({"count": "5", "idp_starters": "2", "iop_starters": "3",
                                                                              "position": [{"limit": "1-1", "name": "QB"}]}),))
        self.assertTrue(any("cannot fill" in f for f in R.build(self.c)["failures"]))

    def test_no_lineups_is_a_note_not_a_failure(self):
        seed(self.c)
        self.c.execute("DELETE FROM core_mfl_lineups")
        r = R.build(self.c)
        self.assertEqual(r["failures"], [])
        self.assertIn("no lineups loaded", r["summary"])

    def test_payload_and_page(self):
        seed(self.c)
        self.assertEqual(R.build(self.c)["failures"], [])
        d = R.apply_settings(R.payload(self.c, "L", 2026), R.DEFAULTS)
        self.assertEqual(d["franchise_id"], "F")
        q2 = next(p for p in d["players"] if p["mfl_id"] == "q2")
        self.assertEqual(len(q2["weeks"]), 2)
        self.assertEqual(sum(d["tally"].values()), 11)
        self.assertEqual(d["totals"]["best"] - d["totals"]["actual"], sum(x["best_pts"] - x["actual_pts"] for x in d["lineups"]))
        self.assertIn("error", R.payload(self.c, "nope", 2026))
        self.c.close()
        from app import create_app
        cl = create_app().test_client()
        self.assertEqual(cl.get("/roster-value/").status_code, 200)
        j = cl.get("/api/roster-value/data?league=L&season=2026&core=2&situational=9&min_weeks=zz&basis=bogus").get_json()
        self.assertEqual((j["settings"]["core"], j["settings"]["situational"], j["settings"]["min_weeks"], j["settings"]["basis"]), (1, 1, 3, "active"))
        self.assertEqual(cl.get("/api/roster-value/data?league=zzz&season=2026").status_code, 404)
        # per-league cutoffs: this league's entry wins over the globals, other leagues' entries are ignored, junk falls back
        import json as _j
        cut = _j.dumps({"L": {"core": 0.9, "situational": 0.5}, "other": {"core": 0.0, "situational": 0.0}})
        j = cl.get("/api/roster-value/data?league=L&season=2026&core=0.2&situational=0.1&cutoffs=" + cut).get_json()
        self.assertEqual((j["settings"]["core"], j["settings"]["situational"]), (0.9, 0.5))
        self.assertEqual(j["settings"]["min_weeks"], 3)                                   # the rest stays global
        self.assertEqual(cl.get("/api/roster-value/data?league=L&season=2026&core=0.2&situational=0.1&cutoffs=other").get_json()["settings"]["core"], 0.2)
        self.assertEqual(set(j["starters"]), {"count", "offense", "idp"})
        self.assertEqual(j["starters"]["offense"] + j["starters"]["idp"], j["starters"]["count"])

    def test_cutoffs_per_league_resolve_in_apply_settings(self):
        seed(self.c)
        self.assertEqual(R.build(self.c)["failures"], [])
        data = R.payload(self.c, "L", 2026)
        base = R.apply_settings(data, R.DEFAULTS)
        self.assertEqual((base["settings"]["core"], base["settings"]["situational"]), (0.60, 0.15))
        strict = R.apply_settings(data, dict(R.DEFAULTS, by_league={"L": {"core": 1.0, "situational": 1.0}}))
        self.assertEqual(strict["tally"].get("Core", 0), sum(1 for p in strict["players"] if p["rate"] >= 1.0 and p["weeks_rostered"] >= 3))
        self.assertLessEqual(strict["tally"].get("Core", 0), base["tally"].get("Core", 0))
        self.assertEqual(R.apply_settings(data, dict(R.DEFAULTS, by_league={"X": {"core": 1.0}}))["tally"], base["tally"])   # another league's entry
        self.assertEqual(R.cutoffs(dict(R.DEFAULTS, by_league={"L": {"core": 0.3, "situational": 0.8}}), "L"), {"core": 0.3, "situational": 0.3})

    def test_registered_with_one_owner_and_in_the_weekly_builders(self):
        self.assertIn("roster_value.build", builders.BUILDERS)
        self.assertIn("roster_value.build", registry.owners("builder"))
        for t in R.TABLES:
            self.assertEqual(registry.owner_of(t), "roster_value.build")


if __name__ == "__main__":
    unittest.main()
