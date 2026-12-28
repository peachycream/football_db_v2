import gzip
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fdb import snapshot


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.executescript("""
            CREATE TABLE mart_x (season INT, week INT, v INT);
            INSERT INTO mart_x VALUES (2025, 1, 1), (2026, 1, 2);
            CREATE TABLE mart_roster_ownership (season INT, league_id TEXT, snapshot_at TEXT, p TEXT);
            INSERT INTO mart_roster_ownership VALUES (2026, 'a', '1', 'old'), (2026, 'a', '2', 'new');
        """)
        self.root = Path(tempfile.mkdtemp())

    def take(self, week):
        with mock.patch.object(snapshot.schedule, "current_season", return_value=2026), \
             mock.patch.object(snapshot.schedule, "completed_weeks", return_value=[("REG", week)] if week else []):
            return snapshot.write(self.conn, self.root)

    def read(self, folder, name):
        with gzip.open(folder / f"{name}.csv.gz", "rt", encoding="utf-8") as f:
            return f.read().splitlines()

    def test_current_season_and_latest_roster_only(self):
        out, rows, failures = self.take(1)
        self.assertEqual(failures, [])
        self.assertEqual(self.read(out, "mart_x"), ["season,week,v", "2026,1,2"])
        self.assertEqual(rows["mart_roster_ownership"], 1)

    def test_earlier_week_is_kept_and_same_week_replaced(self):
        first = self.take(1)[0]
        self.conn.execute("UPDATE mart_x SET v = 9")
        second = self.take(2)[0]
        self.assertEqual(self.read(first, "mart_x")[1], "2026,1,2")
        self.assertEqual(self.read(second, "mart_x")[1], "2026,1,9")
        self.conn.execute("UPDATE mart_x SET v = 7")
        self.assertEqual(self.read(self.take(2)[0], "mart_x")[1], "2026,1,7")

    def test_no_completed_week(self):
        self.assertIsNone(self.take(None))


if __name__ == "__main__":
    unittest.main()
