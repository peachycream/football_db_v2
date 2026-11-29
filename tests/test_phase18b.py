"""Phase 18b: eight recap columns on core_pbp (schema 060), the pbp contract, and reserved-word column quoting."""
import re
import unittest

from fdb import config, db
from fdb.loaders.nflverse_weekly import PbpLoader
from tests.helpers import TempEnv

NEW = ["time_of_day", "desc", "kicker_player_id", "passing_yards", "rushing_yards", "receiving_yards",
       "safety_player_id", "lateral_receiver_player_id"]


class RecapColumns(unittest.TestCase):
    def test_migration_adds_exactly_the_columns(self):
        sql = (config.SCHEMA_DIR / "060_pbp_recap_columns.sql").read_text(encoding="utf-8")
        added = re.findall(r'ADD COLUMN "?(\w+)"?', sql)
        self.assertEqual(added, NEW)

    def test_contract_requires_them_and_table_has_them(self):
        self.assertTrue(set(NEW) <= set(PbpLoader().expected_fields()))
        with TempEnv() as env:
            cols = db.columns(env.conn(), "core_pbp")
        self.assertTrue(set(NEW) <= set(cols))

    def test_reserved_word_column_hashes(self):
        with TempEnv() as env:
            c = env.conn()
            c.execute("CREATE TABLE t_desc (k INTEGER, \"desc\" TEXT, load_id INTEGER)")
            c.execute("INSERT INTO t_desc VALUES (1, 'x', 0)")
            self.assertEqual(len(db.table_hash(c, "t_desc")), 64)


if __name__ == "__main__":
    unittest.main()
