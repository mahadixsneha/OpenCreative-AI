"""Phases 4-9 tests: studios (mock API), editor (real FFmpeg), dashboard."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from opencreative import cli, editor  # noqa: E402
from opencreative.config import load_settings  # noqa: E402
from opencreative.db import Database  # noqa: E402
from opencreative.media import probe  # noqa: E402
from opencreative.studios import Studios  # noqa: E402
from opencreative.web import make_handler  # noqa: E402

# 1x1 transparent PNG
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII=")


def make_mp3(path: Path, seconds: float = 1.0, freq: int = 440) -> Path:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", f"sine=frequency={freq}:duration={seconds}",
                    str(path)], check=True)
    return path


def make_mp4(path: Path, seconds: float = 1.0, color: str = "red") -> Path:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", f"color=c={color}:s=360x640:d={seconds}:r=30",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


class MockMediaAPI(BaseHTTPRequestHandler):
    mp3_bytes = b""

    def log_message(self, *args):
        pass

    def _json(self, payload):
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if "/videos/" in self.path:
            mp4 = make_mp4(Path(tempfile.mktemp(suffix=".mp4")))
            return self._json({"status": "completed",
                               "b64_json": base64.b64encode(mp4.read_bytes()).decode()})
        return self._json({"data": [{"id": "mock"}]})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        if self.path.endswith("/images/generations"):
            return self._json({"data": [{"b64_json": base64.b64encode(PNG).decode()}]})
        if self.path.endswith("/audio/speech"):
            body = MockMediaAPI.mp3_bytes
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if self.path.endswith("/audio/transcriptions"):
            return self._json({"text": "আসসালামু আলাইকুম"})
        if self.path.endswith("/audio/music"):
            return self._json({"data": [{"b64_json": base64.b64encode(MockMediaAPI.mp3_bytes).decode(),
                                         "license": "mock-license"}]})
        if self.path.endswith("/videos"):
            return self._json({"id": "job-1", "status": "processing"})
        return self._json({})


class Phases49Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        MockMediaAPI.mp3_bytes = make_mp3(tmp / "tone.mp3").read_bytes()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), MockMediaAPI)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}/v1"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["OPENCREATIVE_HOME"] = str(Path(self.tmp.name) / "home")
        self.settings = load_settings()
        self.settings.ensure_dirs()
        self.db = Database(self.settings.db_path)
        self.studios = Studios(self.settings, self.db)
        for category, cap in (("image", "generate"), ("tts", "speech"),
                              ("stt", "transcribe"), ("music", "generate"),
                              ("video", "generate")):
            self.db.add_provider(name=f"mock-{category}", category=category,
                                 base_url=self.base, model="mock", api_key_env="",
                                 is_paid=False, capabilities=[cap])

    def tearDown(self):
        self.db.close()
        os.environ.pop("OPENCREATIVE_HOME", None)
        self.tmp.cleanup()

    # Phase 4
    def test_image_generate_preset_batch_history(self):
        asset = self.studios.generate_image("ঈদের চাঁদ", preset="thumbnail")
        self.assertEqual(asset["format"], "png")
        self.assertTrue(Path(asset["path"]).is_file())
        batch = self.studios.generate_images_batch(["a", "b"], "9:16")
        self.assertEqual(len(batch), 2)
        self.assertEqual(len(self.db.list_assets("image")), 3)
        self.assertEqual(cli.main(["image", "generate", "cat", "--aspect", "9:16"]), 0)
        self.assertEqual(cli.main(["image", "list"]), 0)

    # Phase 5
    def test_voice_tts_and_stt(self):
        asset = self.studios.generate_voice("আসসালামু আলাইকুম", language="bn")
        self.assertEqual(asset["format"], "mp3")
        result = self.studios.transcribe(Path(asset["path"]), language="bn")
        self.assertEqual(result["text"], "আসসালামু আলাইকুম")

    # Phase 6
    def test_video_async_job(self):
        asset = self.studios.generate_video("cartoon cat", 5, "9:16",
                                            poll_seconds=0.01)
        self.assertEqual(asset["format"], "mp4")
        self.assertGreater(probe(Path(asset["path"]))["duration_seconds"], 0)

    # Phase 7
    def test_music_and_mix(self):
        asset = self.studios.generate_music("soft piano", 30)
        self.assertEqual(asset["license"], "mock-license")
        voice = make_mp3(Path(self.tmp.name) / "voice.mp3", 2, 660)
        out = Path(self.tmp.name) / "mix.mp3"
        info = editor.mix_audio(voice, Path(asset["path"]), out)
        self.assertGreater(info["duration_seconds"], 1.5)

    # Phase 8
    def test_editor_merge_trim_resize_subtitles_timeline(self):
        d = Path(self.tmp.name)
        c1, c2 = make_mp4(d / "a.mp4", 1, "red"), make_mp4(d / "b.mp4", 1, "blue")
        merged = editor.merge_clips([c1, c2], d / "merged.mp4", 360, 640)
        self.assertGreater(merged["duration_seconds"], 1.8)
        trimmed = editor.trim_clip(d / "merged.mp4", d / "trim.mp4", 0, 1)
        self.assertLess(trimmed["duration_seconds"], 1.4)
        resized = editor.resize_video(c1, d / "small.mp4", 180, 320)
        self.assertEqual((resized["width"], resized["height"]), (180, 320))
        srt = d / "subs.srt"
        srt.write_text(editor.make_srt([(0, 1, "হ্যালো")]), encoding="utf-8")
        subbed = editor.burn_subtitles(c1, srt, d / "subbed.mp4")
        self.assertGreater(subbed["duration_seconds"], 0)
        audio = make_mp3(d / "bg.mp3", 2)
        final = editor.render_timeline(
            {"width": 360, "height": 640, "clips": [str(c1), str(c2)],
             "audio": str(audio)}, d / "final.mp4")
        self.assertGreater(final["duration_seconds"], 1.8)
        self.assertEqual(cli.main(["editor", "merge", str(c1), str(c2),
                                   "--output", str(d / "cli.mp4")]), 0)

    # Phase 9
    def test_dashboard_api(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.settings))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            page = urllib.request.urlopen(base + "/").read().decode()
            self.assertIn("OpenCreative AI", page)
            overview = json.loads(urllib.request.urlopen(base + "/api/overview").read())
            self.assertEqual(overview["providers"], 5)
            req = urllib.request.Request(
                base + "/api/chat", method="POST",
                data=json.dumps({"message": "হ্যালো"}).encode(),
                headers={"Content-Type": "application/json"})
            chat = json.loads(urllib.request.urlopen(req).read())
            self.assertIn("OpenCreative", chat["reply"])
            req = urllib.request.Request(
                base + "/api/projects", method="POST",
                data=json.dumps({"name": "ঈদ প্রজেক্ট"}).encode(),
                headers={"Content-Type": "application/json"})
            created = json.loads(urllib.request.urlopen(req).read())
            self.assertEqual(created["project"]["name"], "ঈদ প্রজেক্ট")
        finally:
            server.shutdown()


if __name__ == "__main__":
    unittest.main()
