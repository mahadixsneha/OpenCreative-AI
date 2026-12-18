"""Universal provider manager (Phase 3).

Provider-independent architecture: every provider declares its category,
capabilities and free/paid status. The first real adapter is
OpenAI-compatible HTTP (works with OpenRouter, Groq, Gemini's compatible
endpoint, local llama.cpp/Ollama servers, remote GPU endpoints, ...),
implemented with stdlib urllib so Termux needs no extra wheels.

Security: the database stores only the *name* of the environment variable
holding the API key — never the key itself. Keys are read at call time,
masked in displays, and redacted from logs.

Safety: routing prefers free providers and never falls back to a paid
provider unless the caller explicitly allows paid use. Unknown pricing
stays None ("Unknown") — costs are never invented.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

CATEGORIES = ("llm", "image", "video", "tts", "stt", "music", "audio")


class ProviderError(Exception):
    """Base provider failure. `retryable` drives router fallback."""

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class RateLimitError(ProviderError):
    def __init__(self, message: str = "rate limited (429)"):
        super().__init__(message, retryable=True)


class AuthError(ProviderError):
    def __init__(self, message: str = "authentication failed — check your API key"):
        super().__init__(message, retryable=False)


@dataclass
class ProviderConfig:
    id: str
    name: str
    category: str
    base_url: str
    model: str = ""
    api_key_env: str = ""
    is_paid: bool = False
    capabilities: list | None = None
    kind: str = "openai-compatible"
    enabled: bool = True
    priority: int = 100
    input_price_per_1k: float | None = None
    output_price_per_1k: float | None = None

    @classmethod
    def from_row(cls, row: dict) -> "ProviderConfig":
        caps = row.get("capabilities") or "[]"
        if isinstance(caps, str):
            try:
                caps = json.loads(caps)
            except json.JSONDecodeError:
                caps = []
        return cls(
            id=row["id"], name=row["name"], category=row["category"],
            base_url=(row.get("base_url") or "").rstrip("/"),
            model=row.get("model") or "", api_key_env=row.get("api_key_env") or "",
            is_paid=bool(row.get("is_paid")), capabilities=caps,
            kind=row.get("kind") or "openai-compatible",
            enabled=bool(row.get("enabled", 1)), priority=row.get("priority", 100),
            input_price_per_1k=row.get("input_price_per_1k"),
            output_price_per_1k=row.get("output_price_per_1k"))

    def api_key(self) -> str | None:
        if not self.api_key_env:
            return None
        return os.environ.get(self.api_key_env) or None

    def masked(self) -> dict:
        return {"id": self.id, "name": self.name, "category": self.category,
                "kind": self.kind, "base_url": self.base_url, "model": self.model,
                "is_paid": self.is_paid, "capabilities": self.capabilities or [],
                "api_key_env": self.api_key_env,
                "api_key_set": bool(self.api_key()), "enabled": self.enabled,
                "priority": self.priority}


def estimate_cost(cfg: ProviderConfig, prompt_tokens: int | None,
                  completion_tokens: int | None) -> float | None:
    """USD cost from declared prices, or None (Unknown) if unpriced."""
    if cfg.input_price_per_1k is None and cfg.output_price_per_1k is None:
        return None
    total = 0.0
    if prompt_tokens and cfg.input_price_per_1k is not None:
        total += prompt_tokens / 1000 * cfg.input_price_per_1k
    if completion_tokens and cfg.output_price_per_1k is not None:
        total += completion_tokens / 1000 * cfg.output_price_per_1k
    return round(total, 6)


class OpenAICompatibleClient:
    """Minimal OpenAI-compatible client: /models and /chat/completions."""

    def __init__(self, cfg: ProviderConfig, timeout: float = 60.0,
                 max_retries: int = 2, sleep=time.sleep):
        self.cfg = cfg
        self.timeout = timeout
        self.max_retries = max_retries
        self._sleep = sleep

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        url = f"{self.cfg.base_url}{path}"
        data = json.dumps(payload).encode() if payload is not None else None
        last_error: ProviderError | None = None
        for attempt in range(self.max_retries + 1):
            req = urllib.request.Request(url, data=data, method=method)
            req.add_header("Content-Type", "application/json")
            key = self.cfg.api_key()
            if key:
                req.add_header("Authorization", f"Bearer {key}")
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                body = exc.read().decode("utf-8", "replace")[:300]
                if exc.code in (401, 403):
                    raise AuthError(f"{self.cfg.name}: authentication failed ({exc.code})") from exc
                if exc.code == 429:
                    last_error = RateLimitError(f"{self.cfg.name}: rate limited (429)")
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    delay = min(float(retry_after), 30.0) if retry_after and retry_after.isdigit() else 2 ** attempt
                elif exc.code >= 500:
                    last_error = ProviderError(f"{self.cfg.name}: server error {exc.code}: {body}", retryable=True)
                    delay = 2 ** attempt
                else:
                    raise ProviderError(f"{self.cfg.name}: HTTP {exc.code}: {body}") from exc
                if attempt < self.max_retries:
                    self._sleep(delay)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = ProviderError(f"{self.cfg.name}: unreachable ({exc})", retryable=True)
                if attempt < self.max_retries:
                    self._sleep(2 ** attempt)
        raise last_error or ProviderError(f"{self.cfg.name}: request failed")

    def list_models(self) -> list[str]:
        data = self._request("GET", "/models")
        return [m.get("id", "") for m in data.get("data", []) if m.get("id")]

    def health_check(self) -> dict:
        started = time.time()
        models = self.list_models()
        return {"ok": True, "provider": self.cfg.name, "models_found": len(models),
                "configured_model_available": (self.cfg.model in models) if self.cfg.model else None,
                "latency_ms": int((time.time() - started) * 1000)}

    def chat(self, messages: list[dict], model: str | None = None,
             temperature: float = 0.7) -> dict:
        use_model = model or self.cfg.model
        if not use_model:
            raise ProviderError(f"{self.cfg.name}: no model configured")
        payload = {"model": use_model, "messages": messages,
                   "temperature": temperature, "max_tokens": 1500}
        if "openrouter" in self.cfg.base_url or use_model.startswith("openrouter/"):
            # Free reasoning models can spend the whole budget thinking and
            # return null content; exclude reasoning from the response.
            payload["reasoning"] = {"exclude": True}
        data = self._request("POST", "/chat/completions", payload)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"{self.cfg.name}: unexpected response shape") from exc
        usage = data.get("usage") or {}
        return {"content": content, "model": data.get("model", use_model),
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "cost_usd": estimate_cost(self.cfg, usage.get("prompt_tokens"),
                                          usage.get("completion_tokens"))}


class ProviderRouter:
    """Selects providers by category/capability; free first; paid only if allowed."""

    def __init__(self, db, client_factory=None):
        self.db = db
        self._client_factory = client_factory or (lambda cfg: OpenAICompatibleClient(cfg))

    def candidates(self, category: str, capability: str | None = None,
                   allow_paid: bool = False) -> list[ProviderConfig]:
        result = []
        for row in self.db.list_providers():
            cfg = ProviderConfig.from_row(row)
            if not cfg.enabled or cfg.category != category:
                continue
            if capability and capability not in (cfg.capabilities or []):
                continue
            if cfg.is_paid and not allow_paid:
                continue
            result.append(cfg)
        # Free before paid, then priority.
        return sorted(result, key=lambda c: (c.is_paid, c.priority))

    def chat(self, messages: list[dict], allow_paid: bool = False,
              project_id: str | None = None) -> dict:
        candidates = self.candidates("llm", capability="chat", allow_paid=allow_paid)
        if not candidates:
            raise ProviderError(
                "no LLM provider configured with 'chat' capability"
                + ("" if allow_paid else " (paid providers need explicit approval)"))
        errors = []
        for cfg in candidates:
            try:
                result = self._client_factory(cfg).chat(messages)
            except ProviderError as exc:
                errors.append(str(exc))
                if not exc.retryable:
                    raise
                continue  # fallback to next provider
            self.db.record_usage(cfg.id, "chat", actual_cost_usd=result["cost_usd"],
                                 project_id=project_id)
            result["provider"] = cfg.name
            return result
        raise ProviderError("all LLM providers failed: " + "; ".join(errors), retryable=True)
