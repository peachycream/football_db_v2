"""/recap/ page: command line, validation, job start (subprocess faked), nav entries. Writes nothing to the database."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import create_app, recap, shell


class RecapPage(unittest.TestCase):
    def setUp(self):
        self.c = create_app().test_client()

    def test_command_is_an_argument_list(self):
        cmd = recap.command(2026, 11, "0018", "0024", True, 6.0, 2.0, Path("out"))
        self.assertEqual(cmd[1:5], ["-m", "fdb", "recap", "--league"])
        self.assertIn("--preview", cmd)
        self.assertEqual(cmd[cmd.index("--a") + 1], "0018")
        self.assertEqual(cmd[cmd.index("--b") + 1], "0024")
        self.assertNotIn("--preview", recap.command(2026, 11, "0018", "0024", False, 6.0, 2.0, Path("out")))

    def test_key_and_clamps(self):
        self.assertTrue(recap.KEY_RE.match(recap.key_for(2026, 11, "0018", "0024")))
        self.assertFalse(recap.KEY_RE.match("../x"))
        self.assertEqual(recap._float("99", 3, 12, 6), 12)
        self.assertEqual(recap._float("abc", 3, 12, 6), 6)

    def test_bad_requests_rejected_before_any_job(self):
        with mock.patch.object(recap.subprocess, "Popen") as p:
            r = self.c.post("/recap/run", data={"season": "2026", "week": "11", "home": "x", "away": "y", "mode": "preview"})
            self.assertEqual(r.status_code, 400)
            r = self.c.post("/recap/run", data={"season": "1999", "week": "1", "home": "a", "away": "b", "mode": "render"})
            self.assertEqual(r.status_code, 400)
            p.assert_not_called()
        self.assertEqual(self.c.get("/api/recap/status?key=../etc").status_code, 400)
        self.assertEqual(self.c.get("/recap/file/nope/x").status_code, 404)

    def test_job_start_uses_fake_process(self):
        fake = mock.Mock()
        fake.poll.return_value = 0
        fake.wait.return_value = 0
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d, mock.patch.object(recap, "OUT_ROOT", Path(d)), mock.patch.object(recap, "_JOBS", {}), \
                mock.patch.object(recap.subprocess, "Popen", return_value=fake) as p:
            key, why = recap.start_job(2026, 11, "0018", "0024", True, 6.0, 2.0)
            self.assertIsNone(why)
            self.assertEqual(key, "30590_2026_w11_0018_0024")
            self.assertIn("--preview", p.call_args[0][0])
            self.assertTrue((Path(d) / key / "job.json").exists())

    def test_one_job_at_a_time(self):
        live = mock.Mock()
        live.poll.return_value = None
        with mock.patch.object(recap, "_JOBS", {"k": {"proc": live, "mode": "render", "started": 0}}), mock.patch.object(recap.subprocess, "Popen") as p:
            key, why = recap.start_job(2026, 11, "0018", "0024", False, 6.0, 2.0)
            self.assertIsNone(key)
            self.assertIn("one at a time", why)
            p.assert_not_called()

    def test_page_and_nav(self):
        r = self.c.get("/recap/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(("/recap/", "RECAP VIDEO"), shell.NAV_LINKS)
        self.assertTrue(any(h == "/recap/" for h, _, _ in shell.HUB_APPS))


if __name__ == "__main__":
    unittest.main()
