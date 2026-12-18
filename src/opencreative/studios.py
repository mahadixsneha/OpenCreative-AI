"""Studios (Phases 4-7): image, voice, music, video provider adapters.

All adapters talk to OpenAI-compatible endpoints (or a documented generic
async-job endpoint for video/music where no standard exists) using the
user's own provider. Every generated file is validated by magic bytes
before it is recorded as an asset. No provider configured = honest error.
"""
from __future__ import annotations

import base64
import json
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from .media import validate_media_file
from .providers import ProviderConfig, ProviderError, ProviderRouter

ASPECT_SIZES = {"9:16": "1024x1792", "16:9": "1792x1024", "1:1": "1024x1024",
                "4:5": "1024x1280", "4:3": "1024x768", "3:4": "768x1024"}
PRESETS = {"thumbnail": "16:9", "poster": "3:4", "banner": "16:9", "reel-cover": "9:16"}


def _headers(cfg: ProviderConfig) -> dict:
    h = {"Content-Type": "application/json"}
    key = cfg.api_key()
    if key:
        h["Authorization"] = f"Bearer {key}"
    return h


def _post_json(cfg: ProviderConfig, path: str, payload: dict, timeout: float = 120) -> dict:
    req = urllib.request.Request(f"{cfg.base_url}{path}",
                                 data=json.dumps(payload).encode(),
                                 headers=_headers(cfg), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise ProviderError(f"{cfg.name}: HTTP {exc.code}: "
                            f"{exc.read().decode('utf-8', 'replace')[:200]}",
                            retryable=exc.code >= 500 or exc.code == 429) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise ProviderError(f"{cfg.name}: unreachable ({exc})", retryable=True) from exc


def _post_bytes(cfg: ProviderConfig, path: str, payload: dict, timeout: float = 120) -> bytes:
    req = urllib.request.Request(f"{cfg.base_url}{path}",
                                 data=json.dumps(payload).encode(),
                                 headers=_headers(cfg), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        raise ProviderError(f"{cfg.name}: HTTP {exc.code}", retryable=exc.code >= 500) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise ProviderError(f"{cfg.name}: unreachable ({exc})", retryable=True) from exc


def _download(url: str, timeout: float = 120) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.read()


class Studios:
    def __init__(self, settings, db):
        self.settings = settings
        self.db = db
        self.router = ProviderRouter(db)
        self.assets_dir = settings.data_dir / "assets"
        self.assets_dir.mkdir(parents=True, exist_ok=True)

    def _provider(self, category: str, capability: str, allow_paid: bool = False) -> ProviderConfig:
        candidates = self.router.candidates(category, capability, allow_paid=allow_paid)
        if not candidates:
            raise ProviderError(
                f"no {category} provider configured with '{capability}' capability — "
                f"add one: opencreative providers add --category {category} "
                f"--capabilities {capability} ...")
        return candidates[0]

    def _save_asset(self, kind: str, data: bytes, ext: str, prompt: str,
                    provider: str, kinds: tuple) -> dict:
        path = self.assets_dir / f"{kind}-{uuid.uuid4().hex[:8]}.{ext}"
        path.write_bytes(data)
        try:
            info = validate_media_file(path, kinds=kinds)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        asset = self.db.add_asset(kind, str(path), prompt=prompt, provider=provider,
                                  meta=info)
        asset.update(info)
        return asset

    # --- Phase 4: Image -------------------------------------------------
    def generate_image(self, prompt: str, aspect_ratio: str = "1:1",
                       preset: str | None = None, allow_paid: bool = False) -> dict:
        if preset:
            if preset not in PRESETS:
                raise ProviderError(f"unknown preset '{preset}' (have: {sorted(PRESETS)})")
            aspect_ratio = PRESETS[preset]
        size = ASPECT_SIZES.get(aspect_ratio)
        if not size:
            raise ProviderError(f"unsupported aspect ratio {aspect_ratio} "
                                f"(have: {sorted(ASPECT_SIZES)})")
        cfg = self._provider("image", "generate", allow_paid)
        data = _post_json(cfg, "/images/generations", {
            "model": cfg.model or "default", "prompt": prompt,
            "size": size, "n": 1, "response_format": "b64_json"})
        try:
            item = data["data"][0]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"{cfg.name}: unexpected image response") from exc
        if item.get("b64_json"):
            raw = base64.b64decode(item["b64_json"])
        elif item.get("url"):
            raw = _download(item["url"])
        else:
            raise ProviderError(f"{cfg.name}: image response has no data")
        self.db.record_usage(cfg.id, "image_generate")
        return self._save_asset("image", raw, "png", prompt, cfg.name,
                                kinds=("png", "jpeg", "webp"))

    def generate_images_batch(self, prompts: list[str], aspect_ratio: str = "1:1",
                              allow_paid: bool = False) -> list[dict]:
        return [self.generate_image(p, aspect_ratio, allow_paid=allow_paid) for p in prompts]

    # --- Phase 5: Voice -------------------------------------------------
    def generate_voice(self, text: str, voice: str = "alloy", language: str = "bn",
                       allow_paid: bool = False) -> dict:
        cfg = self._provider("tts", "speech", allow_paid)
        raw = _post_bytes(cfg, "/audio/speech", {
            "model": cfg.model or "tts-1", "input": text, "voice": voice,
            "response_format": "mp3"})
        self.db.record_usage(cfg.id, "tts")
        asset = self._save_asset("voice", raw, "mp3", text[:200], cfg.name,
                                 kinds=("mp3", "wav", "ogg"))
        asset["language"] = language
        asset["voice"] = voice
        return asset

    def transcribe(self, audio_path: Path, language: str | None = None,
                   allow_paid: bool = False) -> dict:
        validate_media_file(audio_path, kinds=("mp3", "wav", "ogg", "flac", "mp4"))
        cfg = self._provider("stt", "transcribe", allow_paid)
        boundary = uuid.uuid4().hex
        fields = {"model": cfg.model or "whisper-1"}
        if language:
            fields["language"] = language
        body = b""
        for name, value in fields.items():
            body += (f"--{boundary}\r\nContent-Disposition: form-data; "
                     f"name=\"{name}\"\r\n\r\n{value}\r\n").encode()
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
                 f"filename=\"{audio_path.name}\"\r\n"
                 f"Content-Type: application/octet-stream\r\n\r\n").encode()
        body += audio_path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        headers = _headers(cfg)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        req = urllib.request.Request(f"{cfg.base_url}/audio/transcriptions",
                                     data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ProviderError(f"{cfg.name}: HTTP {exc.code}", retryable=exc.code >= 500) from exc
        self.db.record_usage(cfg.id, "stt")
        if "text" not in data:
            raise ProviderError(f"{cfg.name}: transcription response has no text")
        return {"text": data["text"], "provider": cfg.name}

    # --- Phase 7: Music -------------------------------------------------
    def generate_music(self, prompt: str, duration_seconds: int = 30,
                       allow_paid: bool = False) -> dict:
        """Generic music endpoint: POST /audio/music -> {data:[{b64_json|url}]}.
        Generated music is NOT assumed royalty-free; license metadata is
        recorded as unknown unless the provider returns it."""
        cfg = self._provider("music", "generate", allow_paid)
        data = _post_json(cfg, "/audio/music", {
            "model": cfg.model or "default", "prompt": prompt,
            "duration_seconds": duration_seconds})
        try:
            item = data["data"][0]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"{cfg.name}: unexpected music response") from exc
        raw = base64.b64decode(item["b64_json"]) if item.get("b64_json") else _download(item["url"])
        self.db.record_usage(cfg.id, "music_generate")
        asset = self._save_asset("music", raw, "mp3", prompt, cfg.name,
                                 kinds=("mp3", "wav", "ogg"))
        asset["license"] = item.get("license", "unknown — verify with provider")
        return asset

    # --- Phase 6: Video -------------------------------------------------
    def generate_video(self, prompt: str, duration_seconds: int = 5,
                       aspect_ratio: str = "9:16", image_path: Path | None = None,
                       allow_paid: bool = False, poll_seconds: float = 5.0,
                       timeout_seconds: float = 900.0, sleep=time.sleep) -> dict:
        """Generic async video endpoint (cloud API or remote GPU):
        POST /videos -> {id}; GET /videos/{id} -> {status, url|b64_json}."""
        cfg = self._provider("video", "generate", allow_paid)
        payload = {"model": cfg.model or "default", "prompt": prompt,
                   "duration_seconds": duration_seconds, "aspect_ratio": aspect_ratio}
        if image_path:
            validate_media_file(image_path, kinds=("png", "jpeg", "webp"))
            payload["image_b64"] = base64.b64encode(image_path.read_bytes()).decode()
        job = _post_json(cfg, "/videos", payload)
        job_id = job.get("id")
        if not job_id:
            raise ProviderError(f"{cfg.name}: video submit returned no job id")
        deadline = time.time() + timeout_seconds
        while True:
            status_data = job if job.get("status") in ("completed", "failed") else None
            if status_data is None:
                req = urllib.request.Request(f"{cfg.base_url}/videos/{job_id}",
                                             headers=_headers(cfg), method="GET")
                try:
                    with urllib.request.urlopen(req, timeout=60) as resp:
                        status_data = json.loads(resp.read().decode("utf-8"))
                except urllib.error.HTTPError as exc:
                    raise ProviderError(f"{cfg.name}: HTTP {exc.code} polling video",
                                        retryable=exc.code >= 500) from exc
            status = status_data.get("status")
            if status == "completed":
                raw = (base64.b64decode(status_data["b64_json"])
                       if status_data.get("b64_json") else _download(status_data["url"]))
                self.db.record_usage(cfg.id, "video_generate")
                return self._save_asset("video", raw, "mp4", prompt, cfg.name,
                                        kinds=("mp4",))
            if status == "failed":
                raise ProviderError(f"{cfg.name}: video job failed: "
                                    f"{status_data.get('error', 'unknown')}")
            if time.time() > deadline:
                raise ProviderError(f"{cfg.name}: video job {job_id} timed out "
                                    f"after {timeout_seconds}s (job may still finish)")
            sleep(poll_seconds)
            job = {}
