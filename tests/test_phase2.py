"""Phase 2 tests — planner, tools, task manager, agent, chat CLI."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opencreative import cli  # noqa: E402
from opencreative.agent import Agent  # noqa: E402
from opencreative.config import load_settings  # noqa: E402
from opencreative.db import Database  # noqa: E402
from opencreative.planner import plan_request  # noqa: E402
from opencreative.tasks import TaskManager  # noqa: E402
from opencreative.tools import Tool, ToolError, ToolRegistry  # noqa: E402


class Phase2Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["OPENCREATIVE_HOME"] = str(Path(self.tmp.name) / "home")
        self.settings = load_settings()
        self.settings.ensure_dirs()
        self.db = Database(self.settings.db_path)
        self.agent = Agent(self.settings, self.db)

    def tearDown(self):
        self.db.close()
        os.environ.pop("OPENCREATIVE_HOME", None)
        self.tmp.cleanup()

    def test_planner_bengali_video_full(self):
        plan = plan_request("ঈদের 30 সেকেন্ডের কার্টুন রিল ভিডিও বানাও")
        self.assertEqual(plan.intent, "video")
        self.assertEqual(plan.language, "bn")
        self.assertEqual(plan.duration_seconds, 30)
        self.assertEqual(plan.aspect_ratio, "9:16")
        self.assertEqual(plan.style, "cartoon")
        self.assertEqual(plan.missing, [])
        self.assertTrue(plan.requires_approval)
        self.assertIsNone(plan.estimated_cost_usd)  # Unknown, not invented
        self.assertIn("render_ffmpeg", plan.steps)

    def test_planner_english_and_missing_asks_clarification(self):
        plan = plan_request("make a video about a cat")
        self.assertEqual(plan.intent, "video")
        self.assertEqual(set(plan.missing), {"duration_seconds", "aspect_ratio"})
        result = self.agent.handle("make a video about a cat")
        self.assertIsNone(result["task_id"])
        self.assertEqual(len(result["clarification"]), 2)

    def test_agent_creates_approval_task_and_history(self):
        result = self.agent.handle("ঈদের 30 সেকেন্ডের কার্টুন রিল ভিডিও বানাও")
        self.assertIsNotNone(result["task_id"])
        task = self.db.get_task(result["task_id"])
        self.assertEqual(task["status"], "awaiting_approval")
        messages = self.db.list_messages(result["conversation_id"])
        self.assertEqual([m["role"] for m in messages], ["user", "assistant"])

    def test_task_run_blocks_honestly_without_provider(self):
        result = self.agent.handle("make a 30 second vertical cartoon video about Eid")
        manager = self.agent.tasks
        with self.assertRaises(ValueError):  # approval gate
            manager.run(result["task_id"])
        manager.approve(result["task_id"])
        task = manager.run(result["task_id"])
        self.assertEqual(task["status"], "blocked")
        self.assertIn("no LLM provider", task["error"])
        import json
        completed = json.loads(task["completed_steps"])
        self.assertEqual(completed, ["validate_plan", "estimate_cost"])

    def test_task_pause_cancel_and_resume_after_restart(self):
        manager = TaskManager(self.db, step_handlers={
            "step_a": lambda plan, task: "A", "step_b": lambda plan, task: "B"})
        task = manager.create("custom", {"steps": ["step_a", "step_b"]})
        manager.pause(task["id"])
        self.assertEqual(self.db.get_task(task["id"])["status"], "paused")
        # Simulate restart with a fresh manager on the same DB file.
        db2 = Database(self.settings.db_path)
        manager2 = TaskManager(db2, step_handlers={
            "step_a": lambda plan, task: "A", "step_b": lambda plan, task: "B"})
        done = manager2.run(task["id"])
        self.assertEqual(done["status"], "completed")
        db2.close()
        task2 = manager.create("custom", {"steps": ["step_a"]})
        manager.cancel(task2["id"])
        self.assertEqual(manager.run(task2["id"])["status"], "cancelled")

    def test_failed_step_retries_then_fails(self):
        def boom(plan, task):
            raise RuntimeError("boom")
        manager = TaskManager(self.db, step_handlers={"bad": boom})
        task = manager.create("custom", {"steps": ["bad"]})
        for _ in range(3):
            task = manager.run(task["id"])
        self.assertEqual(task["status"], "failed")
        self.assertEqual(task["retry_count"], 3)
        self.assertIn("boom", task["error"])

    def test_tool_registry_validation(self):
        registry = ToolRegistry()
        registry.register(Tool("echo", "echo", {"text": {"type": "string", "required": True}},
                               lambda text: text))
        self.assertEqual(registry.execute("echo", text="hi"), "hi")
        with self.assertRaises(ToolError):
            registry.execute("echo")
        with self.assertRaises(ToolError):
            registry.execute("nope")
        with self.assertRaises(ToolError):
            registry.execute("echo", text="hi", extra=1)

    def test_agent_local_tools_and_cli_chat(self):
        self.assertIn("প্রজেক্ট", self.agent.handle("প্রজেক্টগুলো দেখাও")["reply"])
        self.assertEqual(cli.main(["chat", "-m", "হ্যালো"]), 0)
        self.assertEqual(cli.main(["chat", "-m", "30 সেকেন্ডের রিল ভিডিও বানাও"]), 0)
        self.assertEqual(cli.main(["jobs", "list"]), 0)
        self.assertEqual(cli.main(["resume"]), 0)


if __name__ == "__main__":
    unittest.main()
