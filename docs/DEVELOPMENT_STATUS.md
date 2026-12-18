# Development Status

Last updated: 2026-12-18 · Version 1.0.0

## Summary
All 10 phases are implemented and tested on Linux (Python 3.12, FFmpeg 8.1)
against local mock provider APIs and real FFmpeg processing: **29/29 tests**.
Live-provider and on-device Termux testing require the maintainer's own API
key and phone — those are the only untested acceptance items, stated plainly
below rather than claimed.

## Phase status
| Phase | Status | Notes |
|---|---|---|
| 1 Foundation | Implemented, tested | Zero-dep CLI, SQLite, doctor, Termux scripts |
| 2 AI Core | Implemented, tested | Planner (bn/roman/en), tools, persistent tasks, chat |
| 3 Provider Manager | Implemented, tested (mock) | OpenAI-compatible, routing, fallback, costs |
| 4 Image Studio | Implemented, tested (mock) | Generate/presets/batch/history; no bg-removal/upscale yet |
| 5 Voice Studio | Implemented, tested (mock) | TTS/STT adapters, loudnorm normalization |
| 6 Video Studio | Implemented, tested (mock) | Async submit/poll/download adapter, scene pipeline |
| 7 Music Studio | Implemented, tested (mock) | Generate adapter, mix/fade; license recorded, never assumed |
| 8 Video Editor | Implemented, tested (real FFmpeg) | Merge/trim/resize/audio/subtitles/watermark/timeline |
| 9 Web Dashboard | Implemented, tested | Zero-build dark-purple UI + real API on 127.0.0.1:8000 |
| 10 Final Release | Prepared | CI, community docs, secret scan clean, changelog |

## Design decisions
- Core is stdlib-only (Termux-first); FastAPI/Typer/Pillow are optional extras.
- Dashboard is zero-build instead of React so no Node.js is needed on the
  phone; a React frontend can replace the page later without API changes.
- API keys are never stored — only the env-var name. Paid providers are
  never used without explicit approval. Unknown costs stay "Unknown".

## Acceptance criteria (master prompt §15)
1. CLI launches — ✅ tested
2. Termux install documented — ✅; on-device test — ⏳ maintainer's phone
3. Dashboard starts — ✅ tested via API tests
4. Agent processes a real task — ✅ plan/approval/execution tested
5. Real LLM provider integration — ✅ code + mock tests; live key test ⏳
6. Extensible provider registration — ✅
7. Real image adapter with valid credentials — ✅ code + mock tests; live ⏳
8. Real TTS with configuration — ✅ code + mock tests; live ⏳
9. FFmpeg produces valid output video — ✅ tested with ffprobe
10. Job recovery after restart — ✅ tested
11. Paid operations require confirmation — ✅ tested
12. Tests pass — ✅ 29/29
13. No real secrets committed — ✅ secret scan clean
14. Documentation complete — ✅
15. Public GitHub release prepared — ✅ local repo ready; publishing is the
    maintainer's action (account ownership)

## Known limitations
- Planner is rule-based until an LLM provider enriches it.
- Image background-removal/upscaling and video-to-video need providers that
  expose them; adapters will declare those capabilities when added.
- Music/video endpoints follow a documented generic contract
  (POST /audio/music, POST /videos + poll) since no universal standard exists.

## Next exact task
Maintainer: add a free provider key, run `providers test`, try a full chat
production, test on Termux, then publish the public GitHub repo.
