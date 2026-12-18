# Architecture

```
User (Bengali / English)
        |
   CLI (Termux-first, zero-dep)        Web Dashboard (Phase 9, React)
        |                                      |
        +---------- Agent Core (Phase 2) ------+
                   planner / tools / memory
                            |
                Provider Manager (Phase 3)
        LLM | Image | Video | TTS | STT | Music
        free / paid / OpenAI-compatible / local / remote GPU
                            |
        Studios (Phases 4-7) -> FFmpeg Editor (Phase 8)
                            |
        SQLite (projects, tasks, providers, usage) + local files
```

## Rules that shape the design
- The core never depends on one provider; every provider declares its
  capabilities explicitly and unsupported operations are reported, not faked.
- Every task persists state after each step, so a killed Termux session can
  resume without re-paying for completed generation.
- Paid operations require user confirmation; unknown prices display as
  "Unknown", never invented.
- Media files are validated (exists, non-empty, probe-able) before a step is
  marked complete.
- FFmpeg is invoked with argument lists, never shell strings built from user
  input.

## Phase map
1. Foundation (done) — config, DB, logging, CLI, doctor, Termux scripts
2. AI Core — agent, planner, tools, task manager, recovery
3. Provider Manager — interfaces, registry, routing, fallback, costs
4. Image Studio · 5. Voice Studio · 6. Video Studio · 7. Music Studio
8. Video Editor (FFmpeg timeline) · 9. Web Dashboard · 10. Release
