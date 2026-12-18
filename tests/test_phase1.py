"""Phase 1 tests — stdlib unittest, also runnable under pytest."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opencreative import cli  # noqa: E402
from opencreative.config import load_settings  # noqa: E402
from opencreative.db import Database  # noqa: E402
from opencreative.diagnostics import run_doctor  # noqa: E402
from opencreative.logging_setup import redact  # noqa: E402


class Phase1Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "oc-home"
        os.environ["OPENCREATIVE_HOME"] = str(self.home)

    def tearDown(self):
        os.environ.pop("OPENCREATIVE_HOME", None)
        self.tmp.cleanup()

    def test_setup_creates_dirs_config_and_db(self):
        self.assertEqual(cli.main(["setup"]), 0)
        settings = load_settings()
        self.assertTrue(settings.config_path.is_file())
        self.assertTrue(settings.db_path.is_file())
        self.assertTrue(settings.projects_dir.is_dir())

    def test_doctor_reports_checks(self):
        checks = run_doctor(load_settings())
        names = {c["name"] for c in checks}
        self.assertTrue({"python", "ffmpeg", "sqlite", "data_dir_writable"} <= names)
        self.assertTrue(next(c for c in checks if c["name"] == "python")["ok"])

    def test_project_and_task_persistence_across_reopen(self):
        db = Database(self.home / "data" / "test.db")
        project = db.create_project("ঈদের ভিডিও", "test")
        task = db.create_task("video", {"duration": 30}, project_id=project["id"])
        db.update_task(task["id"], status="running", current_step="script",
                       completed_steps=["plan"])
        db.close()
        # Simulate restart: unfinished job must still be visible for resume.
        db2 = Database(self.home / "data" / "test.db")
        unfinished = db2.unfinished_tasks()
        self.assertEqual(len(unfinished), 1)
        self.assertEqual(unfinished[0]["current_step"], "script")
        self.assertEqual(db2.list_projects()[0]["name"], "ঈদের ভিডিও")
        db2.close()

    def test_cli_projects_create_and_list(self):
        self.assertEqual(cli.main(["setup"]), 0)
        self.assertEqual(cli.main(["projects", "create", "Demo"]), 0)
        self.assertEqual(cli.main(["projects", "list"]), 0)
        self.assertEqual(cli.main(["jobs", "list"]), 0)
        self.assertEqual(cli.main(["providers", "list"]), 0)
        self.assertEqual(cli.main(["resume"]), 0)

    def test_no_provider_is_honest_error(self):
        # Generation without a configured provider fails honestly (exit 1),
        # never with a fake success.
        self.assertEqual(cli.main(["image", "generate", "a cat"]), 1)
        self.assertEqual(cli.main(["voice", "generate", "hello"]), 1)

    def test_secret_redaction(self):
        self.assertNotIn("sk-abcdef123456", redact("key is sk-abcdef123456 ok"))
        self.assertNotIn("hunter2", redact("password=hunter2"))
        self.assertNotIn("abc123", redact("Authorization: Bearer abc123"))


if __name__ == "__main__":
    unittest.main()
