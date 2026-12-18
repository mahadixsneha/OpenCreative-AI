# OpenCreative AI

A modular, open-source AI multimedia production platform — image, video,
voice, music and automatic editing — designed to run from **Android Termux**,
Linux and Windows, through a CLI and a local web dashboard.

> **Status: v1.0.0 — all 10 phases implemented and tested** (mock providers; live keys are yours to add).
> arrive phase by phase. See [docs/DEVELOPMENT_STATUS.md](docs/DEVELOPMENT_STATUS.md)
> for exactly what is implemented, tested, or not yet built. Nothing in this
> project fakes a result: unimplemented commands say so and name their phase.

## Quick start (Termux)

```bash
pkg update && pkg install python ffmpeg git
git clone <this-repo> opencreative-ai
cd opencreative-ai
bash scripts/install-termux.sh
opencreative setup
opencreative doctor
```

## Quick start (Linux / Windows)

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate   Windows: .venv\Scripts\activate
pip install -e .
opencreative setup
opencreative doctor
```

The core CLI has **zero third-party dependencies** so it runs on Termux
without Docker or Node.js. Optional extras: `pip install -e ".[web]"` for the
dashboard stack, `".[media]"` for Pillow, `".[dev]"` for tests.

## Commands

| Command | What it does |
|---|---|
| `opencreative setup` | Create home, config and SQLite database |
| `opencreative doctor` | Check Python, FFmpeg, storage, environment |
| `opencreative config` | Show configuration (secrets are never shown) |
| `opencreative projects create/list` | Manage creative projects |
| `opencreative jobs list` | List persisted jobs |
| `opencreative resume` | List unfinished jobs after a restart |
| `opencreative providers list` | List configured AI providers |
| `opencreative chat` | Talk to the agent in Bengali/English (`-m` for one message) |
| `opencreative studio` | Interactive studio menu |
| `opencreative jobs approve/run/pause/cancel <id>` | Control a job |
| `opencreative resume <id>` | Resume a job from its first incomplete step |
| `opencreative providers add/test/remove` | Manage AI providers (your own key via env var) |
| `opencreative models list` | List models from the configured provider |

The agent plans productions, asks clarification when duration/aspect are
missing, and requires approval before generation. With an LLM provider
configured, the script step makes a real API call. Later phases add
image/video/voice/music studios, the FFmpeg editor and the dashboard — see
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Principles

- Real functionality only — no placeholder success responses.
- Provider-independent: free, paid, OpenAI-compatible, local and remote-GPU
  providers behind one capability-declaring interface (Phase 3).
- Paid operations always ask first; unknown prices show as "Unknown".
- Secrets live in environment variables, never in Git or logs.
- Dashboard binds to `127.0.0.1:8000` by default.

## License

Apache-2.0 for original project code. Third-party models/providers keep their
own licenses — audit before redistributing weights or generated media.
