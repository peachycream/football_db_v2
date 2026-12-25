"""Depth chart landscape Phase 5 (fdb/landscape_refresh.py). No network, no real database."""
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from fdb import config, db
from fdb import landscape_refresh as R


class Refresh(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.live = self.dir / "fdb.db"
        conn = db.connect(self.live)
        db.apply_schema(conn)
        conn.close()

    def run_main(self, argv, **kw):
        with mock.patch.object(config, "DB_PATH", self.live), mock.patch.object(R, "steps", **kw) as steps:
            return R.main(argv), steps

    def test_dry_run_works_on_a_copy_and_leaves_no_backup(self):
        rc, steps = self.run_main([])
        self.assertEqual(rc, 0)
        self.assertNotEqual(steps.call_args.args[0], self.live)
        self.assertEqual(list(self.dir.glob(f"{R.PREFIX}*")), [])

    def test_apply_backs_up_first_and_keeps_two_of_its_own(self):
        for name in (f"{R.PREFIX}20200101_000000.db", f"{R.PREFIX}20200102_000000.db", "pre_other.db"):
            (self.dir / name).write_bytes(b"x")
        rc, steps = self.run_main(["--apply"])
        self.assertEqual((rc, steps.call_args.args), (0, (self.live, None)))
        left = sorted(p.name for p in self.dir.glob("pre_*"))
        self.assertEqual(len(left), 3)
        self.assertIn("pre_other.db", left)
        self.assertNotIn(f"{R.PREFIX}20200101_000000.db", left)

    def test_off_season_falls_back_until_the_new_chart_is_published(self):
        with mock.patch.object(R.fw, "fetch", side_effect=[R.fw.NotPublished("404"), None]) as fetch, \
                mock.patch.object(R.fw, "load", return_value={"failures": [], "rows": 1}) as load:
            R.load_depth_charts(None, date(2027, 3, 10))
        self.assertEqual([c.args[2] for c in fetch.call_args_list], ["2027", "2026"])
        self.assertEqual(load.call_args.args[2].season, 2026)

    def test_failure_returns_1_and_keeps_every_backup(self):
        (self.dir / f"{R.PREFIX}20200101_000000.db").write_bytes(b"x")
        (self.dir / f"{R.PREFIX}20200102_000000.db").write_bytes(b"x")
        rc, _ = self.run_main(["--apply"], side_effect=RuntimeError("boom"))
        self.assertEqual((rc, len(list(self.dir.glob(f"{R.PREFIX}*")))), (1, 3))


if __name__ == "__main__":
    unittest.main()
