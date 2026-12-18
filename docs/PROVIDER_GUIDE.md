# Provider Guide

> Status: Phase 3 implemented — OpenAI-compatible adapter, registry,
> routing/fallback, health checks, usage/cost records. Tested against a
> local mock API server; live testing needs your own API key.

## Add a provider (example: OpenRouter free)
```bash
export OPENROUTER_API_KEY="your-own-key"   # never commit or share this
opencreative providers add --name openrouter --free \
    --base-url https://openrouter.ai/api/v1 \
    --model openrouter/free \
    --api-key-env OPENROUTER_API_KEY
opencreative providers test openrouter
opencreative models list
```
Any OpenAI-compatible endpoint works the same way: Groq, Gemini compatible
endpoint, a local llama.cpp/Ollama server, or a remote GPU endpoint.
Local servers usually need no key — omit `--api-key-env`.

## Rules enforced by the code
- The database stores only the env-var *name*; the key is read at call time,
  masked in displays, redacted from logs.
- Routing prefers free providers; a paid provider is never used (not even as
  fallback) without explicit approval (`allow_paid`).
- 429/5xx/network errors retry with backoff (honoring Retry-After), then
  fall back to the next provider. Auth errors (401/403) stop immediately.
- Cost is recorded only when the provider has declared prices; otherwise it
  stays "Unknown" — never invented.
- Every provider declares category + capabilities; unsupported operations
  error honestly instead of faking a result.
