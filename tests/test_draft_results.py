"""Phase 20a: mfl.draft_results. Offline: payloads are fixtures in the raw store.

Shape (draftResults.draftUnit[].draftPick[] with franchise / player / timestamp) is the one fdb/parity.py reads
from the live API; `round` and `pick` are MFL's documented fields and are checked at the first live load."""
import json
import os
import unittest
from datetime import datetime, timezone
from unittest import mock

from fdb import loader as fw, registry
from fdb.loaders import LOADERS, get
from tests.test_fantasy import FantasyEnv, mfl_league, write_raw

L = "11111"
T0 = int(datetime(2026, 8, 1, 14, 0, tzinfo=timezone.utc).timestamp())   # inside the 2026 window, before FDB_NOW


def pk(rnd, pick, fr, player="", ts=None, **extra):
    d = {"round": rnd, "pick": pick, "franchise": fr, "player": player, "timestamp": str(ts) if ts else "", "comments": ""}
    d.update(extra)
    return d


def payload(*units):
    """units: [(attrs, [picks])]; one unit / one pick come back as a BARE OBJECT, like MFL's JSON."""
    us = [{**a, "draftPick": ps[0] if len(ps) == 1 else ps} for a, ps in units]
    return {"version": "1.0", "draftResults": {"draftUnit": us[0] if len(us) == 1 else us}}


def full(units=None):
    return payload(({"unit": "LEAGUE", "draftType": "SOFT"}, [
        pk("01", "01", "0002", "13589", T0), pk("01", "02", "0001", "13592", T0 + 90),
        pk("01", "03", "0004", "13600", T0 + 200), pk("01", "04", "0003", "13601", T0 + 300)]))


def later_write(obj):
    """Raw files are immutable and named by fetch time: a second fetch needs a later clock."""
    with mock.patch.dict(os.environ, {"FDB_NOW": "2026-09-26T18:00:00Z"}):
        write_raw("mfl", "draftResults", f"2026/{L}", obj)


class Env(FantasyEnv):
    def seed(self, obj, final=False, rpp="1"):
        write_raw("mfl", "league", f"2026/{L}", mfl_league(rpp=rpp))
        for lid in ("mfl.league", "mfl.divisions", "mfl.conferences", "mfl.franchises"):
            self.load_all(lid)
        write_raw("mfl", "draftResults", f"2026/{L}", obj, final)
        return self.run_load()

    def run_load(self, apply=True):
        ld = get("mfl.draft_results")
        return [fw.load(self.c, ld, sc, apply=apply) for sc in fw.scopes(self.c, ld) if fw.raw_for(ld, sc)]

    def rows(self):
        return self.c.execute("SELECT * FROM core_mfl_draft_results ORDER BY round, pick").fetchall()


class Parse(unittest.TestCase):
    def test_fields_cover_the_contract_and_the_bare_object_quirk_is_handled(self):
        ld = get("mfl.draft_results")
        fields, rows = ld.parse(json.dumps(payload(({"unit": "LEAGUE"}, [pk("01", "01", "0001", "13589", T0)]))).encode())
        self.assertEqual(len(rows), 1)
        for f in ld.expected_fields():
            self.assertIn(f, fields)

    def test_a_division_draft_keeps_each_units_attributes(self):
        ld = get("mfl.draft_results")
        _, rows = ld.parse(json.dumps(payload(({"unit": "DIVISION", "division": "00"}, [pk("01", "01", "0001")]),
                                              ({"unit": "DIVISION", "division": "01"}, [pk("01", "01", "0003")]))).encode())
        self.assertEqual(len({r["draftUnit"] for r in rows}), 2)

    def test_an_empty_payload_parses_to_no_rows(self):
        self.assertEqual(get("mfl.draft_results").parse(b'{"version":"1.0","draftResults":{}}')[1], [])


class Load(unittest.TestCase):
    def test_loads_every_slot_with_verbatim_names_and_casts(self):
        with Env() as env:
            (res,) = env.seed(full())
            self.assertEqual(res["failures"], [], res)
            self.assertEqual(len(env.rows()), 4)
            r = env.rows()[0]
            self.assertEqual((r["round"], r["pick"], r["franchise"], r["player"], r["timestamp"]), (1, 1, "0002", "13589", T0))

    def test_an_unmade_slot_is_stored_with_a_null_player_and_timestamp(self):
        with Env() as env:
            obj = payload(({"unit": "LEAGUE"}, [pk("01", "01", "0001", "13589", T0), pk("01", "02", "0002")]))
            (res,) = env.seed(obj)
            self.assertEqual(res["failures"], [])
            last = env.rows()[1]
            self.assertIsNone(last["player"])
            self.assertIsNone(last["timestamp"])

    def test_a_division_draft_with_the_same_slot_in_two_units_loads(self):
        with Env() as env:
            obj = payload(({"unit": "DIVISION", "division": "00"}, [pk("01", "01", "0001", "13589", T0)]),
                          ({"unit": "DIVISION", "division": "01"}, [pk("01", "01", "0003", "13589", T0 + 5)]))
            (res,) = env.seed(obj)
            self.assertEqual(res["failures"], [], res)   # the same player in two divisions' drafts is legal
            self.assertEqual(len(env.rows()), 2)

    def test_skipped_picks_load_verbatim_even_when_repeated(self):
        with Env() as env:
            obj = payload(({"unit": "LEAGUE"}, [pk("01", "01", "0001", "0000", T0), pk("01", "02", "0002", "0000", T0 + 1),
                                                pk("01", "03", "0003", "----", T0 + 2), pk("01", "04", "0004", "----", T0 + 3)]))
            (res,) = env.seed(obj)
            self.assertEqual(res["failures"], [], res)
            self.assertEqual([r["player"] for r in env.rows()], ["0000", "0000", "----", "----"])

    def test_a_two_copy_league_allows_one_player_on_two_franchises(self):
        with Env() as env:
            obj = payload(({"unit": "LEAGUE"}, [pk("01", "01", "0001", "13589", T0), pk("01", "02", "0002", "13589", T0 + 1)]))
            (res,) = env.seed(obj, rpp="2")
            self.assertEqual(res["failures"], [], res)
            self.assertEqual(len(env.rows()), 2)

    def test_devy_placeholder_ids_may_repeat(self):
        with Env() as env:
            obj = payload(({"unit": "LEAGUE"}, [pk("01", "01", "0001", "0800", T0), pk("01", "02", "0002", "0800", T0 + 1),
                                                pk("01", "03", "0003", "0999", T0 + 2), pk("01", "04", "0004", "0999", T0 + 3)]))
            (res,) = env.seed(obj)
            self.assertEqual(res["failures"], [], res)

    def test_reloading_from_raw_is_idempotent(self):
        with Env() as env:
            env.seed(full())
            sc = fw.scopes(env.c, get("mfl.draft_results"))[0]
            ok, before, after = fw.check_idempotent(env.c, get("mfl.draft_results"), sc)
            self.assertTrue(ok, (before, after))

    def test_lines_up_with_the_registry(self):
        self.assertIn("mfl.draft_results", LOADERS)
        registry.assert_owner("mfl.draft_results", "core_mfl_draft_results")


class Refusals(unittest.TestCase):
    def _fails(self, obj, rpp="1"):
        with Env() as env:
            (res,) = env.seed(obj, rpp=rpp)
            self.assertEqual(env.rows(), [], "a failed load must write nothing")
            return " | ".join(res["failures"])

    def test_unknown_franchise(self):
        self.assertIn("not in core_mfl_franchises",
                      self._fails(payload(({"unit": "LEAGUE"}, [pk("01", "01", "0999", "13589", T0)]))))

    def test_one_slot_held_by_two_franchises(self):
        self.assertIn("held by two franchises",
                      self._fails(payload(({"unit": "LEAGUE"}, [pk("01", "01", "0001", "1", T0), pk("01", "01", "0002", "2", T0 + 1)]))))

    def test_a_player_drafted_twice_in_one_draft(self):
        self.assertIn("drafted twice",
                      self._fails(payload(({"unit": "LEAGUE"}, [pk("01", "01", "0001", "13589", T0), pk("01", "02", "0002", "13589", T0 + 1)]))))

    def test_more_copies_than_the_league_allows(self):
        self.assertIn("drafted twice", self._fails(payload(({"unit": "LEAGUE"}, [
            pk("01", "01", "0001", "13589", T0), pk("01", "02", "0002", "13589", T0 + 1),
            pk("01", "03", "0003", "13589", T0 + 2)])), rpp="2"))

    def test_one_franchise_cannot_draft_both_copies(self):
        self.assertIn("twice by one franchise", self._fails(payload(({"unit": "LEAGUE"}, [
            pk("01", "01", "0001", "13589", T0), pk("01", "02", "0001", "13589", T0 + 1)])), rpp="2"))

    def test_an_id_just_outside_the_devy_range_still_cannot_repeat(self):
        self.assertIn("drafted twice", self._fails(payload(({"unit": "LEAGUE"}, [
            pk("01", "01", "0001", "1000", T0), pk("01", "02", "0002", "1000", T0 + 1)]))))

    def test_a_pick_asset_is_not_a_player(self):
        self.assertIn("not an MFL player id",
                      self._fails(payload(({"unit": "LEAGUE"}, [pk("01", "01", "0001", "FP_0001_2027_1", T0)]))))

    def test_a_made_pick_without_a_timestamp(self):
        self.assertIn("no timestamp", self._fails(payload(({"unit": "LEAGUE"}, [pk("01", "01", "0001", "13589")]))))

    def test_a_timestamp_outside_the_season_window(self):
        old = int(datetime(2019, 1, 1, tzinfo=timezone.utc).timestamp())
        self.assertIn("outside", self._fails(payload(({"unit": "LEAGUE"}, [pk("01", "01", "0001", "13589", old)]))))

    def test_a_missing_contract_field_fails_the_load_and_keeps_the_old_rows(self):
        with Env() as env:
            env.seed(full())
            bad = full()
            for p in bad["draftResults"]["draftUnit"]["draftPick"]:
                del p["round"]
            later_write(bad)
            (res,) = env.run_load()
            self.assertIn("missing expected fields", " ".join(res["failures"]))
            self.assertEqual(len(env.rows()), 4)


class Empty(unittest.TestCase):
    EMPTY = {"version": "1.0", "draftResults": {}}

    def test_a_league_with_no_draft_loads_as_empty_when_nothing_is_stored(self):
        with Env() as env:
            (res,) = env.seed(self.EMPTY)
            self.assertEqual(res["failures"], [], res)
            self.assertEqual(env.rows(), [])

    def test_an_empty_payload_never_wipes_stored_rows(self):
        with Env() as env:
            env.seed(full())
            later_write(self.EMPTY)
            (res,) = env.run_load()
            self.assertTrue(res["failures"])
            self.assertEqual(len(env.rows()), 4)


class Finality(unittest.TestCase):
    def _final(self, obj, now):
        with Env() as env, mock.patch.dict(os.environ, {"FDB_NOW": now}):
            ld = get("mfl.draft_results")
            ld._fetched = ld._summary(json.dumps(obj).encode())
            return ld.raw_is_final(env.c, f"2026/{L}")

    def test_a_complete_settled_draft_is_final(self):
        self.assertTrue(self._final(full(), "2026-08-05T00:00:00Z"))

    def test_a_complete_draft_is_not_final_until_a_day_after_the_last_pick(self):
        self.assertFalse(self._final(full(), "2026-08-01T15:00:00Z"))

    def test_any_open_slot_means_not_final(self):
        obj = payload(({"unit": "LEAGUE"}, [pk("01", "01", "0001", "13589", T0), pk("01", "02", "0002")]))
        self.assertFalse(self._final(obj, "2026-12-01T00:00:00Z"))

    def test_an_empty_draft_is_never_final(self):
        self.assertFalse(self._final({"version": "1.0", "draftResults": {}}, "2026-12-01T00:00:00Z"))


if __name__ == "__main__":
    unittest.main()
