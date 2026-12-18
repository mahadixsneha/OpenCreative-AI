"""Phase 3 tests — provider manager against a local mock OpenAI API server.

No real API key is used; the mock implements /models and
/chat/completions, including 429-retry and 401 behaviour.
"""
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opencreative import cli  # noqa: E402
from opencreative.agent import Agent  # noqa: E402
from opencreative.config import load_settings  # noqa: E402
from opencreative.db import Database  # noqa: E402
from opencreative.providers import (AuthError, OpenAICompatibleClient,  # noqa: E402
                                    ProviderConfig, ProviderError, ProviderRouter,
                                    estimate_cost)


class MockAPI(BaseHTTPRequestHandler):
    calls = {"chat": 0}
    flaky_429_once = False

    def log_message(self, *args):
        pass

    def _send(self, code, payload, headers=None):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.endswith("/models"):
            if self.headers.get("Authorization") == "Bearer bad-key":
                return self._send(401, {"error": "invalid key"})
            return self._send(200, {"data": [{"id": "mock-model-1"}, {"id": "mock-model-2"}]})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        if self.path.endswith("/chat/completions"):
            MockAPI.calls["chat"] += 1
            if MockAPI.flaky_429_once and MockAPI.calls["chat"] == 1:
                return self._send(429, {"error": "slow down"}, {"Retry-After": "0"})
            topic = payload["messages"][-1]["content"]
            return self._send(200, {
                "model": payload["model"],
                "choices": [{"message": {"content": f"SCRIPT about: {topic[:40]}"}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 200}})
        return self._send(404, {"error": "not found"})


class Phase3Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockAPI)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}/v1"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        MockAPI.calls = {"chat": 0}
        MockAPI.flaky_429_once = False
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["OPENCREATIVE_HOME"] = str(Path(self.tmp.name) / "home")
        os.environ["MOCK_API_KEY"] = "test-key-123"
        self.settings = load_settings()
        self.settings.ensure_dirs()
        self.db = Database(self.settings.db_path)

    def tearDown(self):
        self.db.close()
        os.environ.pop("OPENCREATIVE_HOME", None)
        os.environ.pop("MOCK_API_KEY", None)
        self.tmp.cleanup()

    def add_mock(self, name="mock", paid=False, priority=100, **kw):
        return self.db.add_provider(
            name=name, category="llm", base_url=self.base, model="mock-model-1",
            api_key_env="MOCK_API_KEY", is_paid=paid, capabilities=["chat"],
            priority=priority, **kw)

    def test_key_never_stored_only_env_name(self):
        row = self.add_mock()
        self.assertEqual(row["api_key_env"], "MOCK_API_KEY")
        self.assertNotIn("test-key-123", json.dumps(row))
        cfg = ProviderConfig.from_row(row)
        self.assertTrue(cfg.masked()["api_key_set"])
        self.assertNotIn("test-key-123", json.dumps(cfg.masked()))

    def test_health_models_and_chat(self):
        cfg = ProviderConfig.from_row(self.add_mock())
        client = OpenAICompatibleClient(cfg, sleep=lambda s: None)
        health = client.health_check()
        self.assertTrue(health["ok"])
        self.assertEqual(health["models_found"], 2)
        self.assertTrue(health["configured_model_available"])
        result = client.chat([{"role": "user", "content": "Eid cartoon"}])
        self.assertIn("SCRIPT about", result["content"])
        self.assertIsNone(result["cost_usd"])  # unpriced -> Unknown

    def test_cost_estimation_when_priced(self):
        cfg = ProviderConfig.from_row(self.add_mock(
            input_price_per_1k=1.0, output_price_per_1k=2.0))
        self.assertEqual(estimate_cost(cfg, 1000, 1000), 3.0)

    def test_429_retries_then_succeeds(self):
        MockAPI.flaky_429_once = True
        cfg = ProviderConfig.from_row(self.add_mock())
        client = OpenAICompatibleClient(cfg, sleep=lambda s: None)
        result = client.chat([{"role": "user", "content": "hi"}])
        self.assertIn("SCRIPT", result["content"])
        self.assertEqual(MockAPI.calls["chat"], 2)

    def test_auth_error_not_retried(self):
        os.environ["MOCK_API_KEY"] = "bad-key"
        cfg = ProviderConfig.from_row(self.add_mock())
        client = OpenAICompatibleClient(cfg, sleep=lambda s: None)
        with self.assertRaises(AuthError):
            client.list_models()

    def test_router_free_first_paid_needs_permission(self):
        self.add_mock(name="paid-one", paid=True, priority=1)
        router = ProviderRouter(self.db)
        with self.assertRaises(ProviderError):  # paid not allowed by default
            router.chat([{"role": "user", "content": "hi"}])
        self.add_mock(name="free-one", paid=False, priority=50)
        result = router.chat([{"role": "user", "content": "hi"}])
        self.assertEqual(result["provider"], "free-one")
        usage = self.db.list_usage()
        self.assertEqual(len(usage), 1)
        self.assertEqual(usage[0]["operation"], "chat")

    def test_router_fallback_on_unreachable(self):
        self.db.add_provider(name="dead", category="llm",
                             base_url="http://127.0.0.1:9/v1", model="x",
                             api_key_env="", is_paid=False, capabilities=["chat"],
                             priority=1)
        self.add_mock(name="alive", priority=2)
        router = ProviderRouter(
            self.db, client_factory=lambda cfg: OpenAICompatibleClient(
                cfg, timeout=2, max_retries=0, sleep=lambda s: None))
        result = router.chat([{"role": "user", "content": "hi"}])
        self.assertEqual(result["provider"], "alive")

    def test_agent_script_step_uses_provider(self):
        self.add_mock()
        agent = Agent(self.settings, self.db)
        result = agent.handle("ঈদের 30 সেকেন্ডের কার্টুন রিল ভিডিও বানাও")
        agent.tasks.approve(result["task_id"])
        task = agent.tasks.run(result["task_id"])
        # Script step done via provider; storyboard step blocks honestly.
        self.assertEqual(task["status"], "blocked")
        completed = json.loads(task["completed_steps"])
        self.assertIn("generate_script", completed)
        outputs = json.loads(task["outputs"])
        script_out = next(o for o in outputs if o["step"] == "generate_script")
        self.assertIn("SCRIPT about", script_out["output"]["script"])

    def test_cli_providers_flow(self):
        self.assertEqual(cli.main(["providers", "add", "--name", "mock", "--free",
                                   "--base-url", self.base, "--model", "mock-model-1",
                                   "--api-key-env", "MOCK_API_KEY"]), 0)
        self.assertEqual(cli.main(["providers", "list"]), 0)
        self.assertEqual(cli.main(["providers", "test", "mock"]), 0)
        self.assertEqual(cli.main(["models", "list"]), 0)
        self.assertEqual(cli.main(["providers", "remove", "mock"]), 0)
        self.assertEqual(cli.main(["providers", "test", "mock"]), 1)


if __name__ == "__main__":
    unittest.main()
