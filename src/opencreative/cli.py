"""Command-line interface.

Phase 1 implements the foundation commands for real (setup, doctor, config,
projects, jobs list, providers list, resume listing). Commands belonging to
later phases exist in help but exit with an honest "not implemented yet"
message naming their phase — never a fake success.
"""
from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .config import load_settings
from .db import Database
from .diagnostics import run_doctor
from .logging_setup import setup_logging

# command -> phase that implements it (for honest not-yet messages)
PLANNED = {
    "image": 4, "voice": 5, "video": 6, "music": 7, "web": 9,
}


def _not_yet(name: str, phase: int) -> int:
    print(f"'{name}' is not implemented yet — it arrives in Phase {phase}. "
          f"See docs/DEVELOPMENT_STATUS.md for current progress.", file=sys.stderr)
    return 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="opencreative",
                                description="OpenCreative AI — AI multimedia production platform")
    p.add_argument("--version", action="version", version=f"opencreative {__version__}")
    sub = p.add_subparsers(dest="command")

    sub.add_parser("setup", help="Create data directories, config and database")
    sub.add_parser("doctor", help="Check Python, FFmpeg, storage and environment")
    sub.add_parser("config", help="Show current configuration (secrets never shown)")
    chat = sub.add_parser("chat", help="Talk to the agent (Bengali/English)")
    chat.add_argument("--message", "-m", default=None,
                      help="Send one message and exit (for scripts/testing)")
    sub.add_parser("studio", help="Interactive studio menu")
    sub.add_parser("web", help="Start the web dashboard on 127.0.0.1:8000")
    resume = sub.add_parser("resume", help="List unfinished jobs, or resume one by id")
    resume.add_argument("task_id", nargs="?", default=None)

    prov = sub.add_parser("providers", help="Manage AI providers")
    prov_sub = prov.add_subparsers(dest="providers_command")
    prov_sub.add_parser("list", help="List configured providers")
    add = prov_sub.add_parser("add", help="Add an OpenAI-compatible provider")
    add.add_argument("--name", required=True)
    add.add_argument("--category", default="llm",
                     choices=["llm", "image", "video", "tts", "stt", "music", "audio"])
    add.add_argument("--base-url", required=True,
                     help="e.g. https://openrouter.ai/api/v1")
    add.add_argument("--model", default="")
    add.add_argument("--api-key-env", default="",
                     help="Name of env var holding the key (key itself is never stored)")
    add.add_argument("--capabilities", default="chat",
                     help="Comma-separated, e.g. chat,script")
    paid = add.add_mutually_exclusive_group()
    paid.add_argument("--paid", action="store_true", help="Paid provider (needs approval to use)")
    paid.add_argument("--free", action="store_true", help="Free provider (default)")
    add.add_argument("--priority", type=int, default=100)
    test = prov_sub.add_parser("test", help="Test a provider connection")
    test.add_argument("provider")
    remove = prov_sub.add_parser("remove", help="Remove a provider")
    remove.add_argument("provider")

    models = sub.add_parser("models", help="List models from a provider")
    models_sub = models.add_subparsers(dest="models_command")
    mlist = models_sub.add_parser("list")
    mlist.add_argument("--provider", default=None, help="Provider id or name (default: first LLM)")

    image = sub.add_parser("image", help="Image studio")
    img_sub = image.add_subparsers(dest="image_command")
    igen = img_sub.add_parser("generate", help="Generate an image")
    igen.add_argument("prompt")
    igen.add_argument("--aspect", default="1:1")
    igen.add_argument("--preset", default=None,
                      choices=["thumbnail", "poster", "banner", "reel-cover"])
    igen.add_argument("--count", type=int, default=1)
    img_sub.add_parser("list", help="Image history")

    voice = sub.add_parser("voice", help="Voice studio (TTS/STT)")
    voice_sub = voice.add_subparsers(dest="voice_command")
    vgen = voice_sub.add_parser("generate", help="Text to speech")
    vgen.add_argument("text")
    vgen.add_argument("--voice", default="alloy")
    vgen.add_argument("--language", default="bn")
    vtr = voice_sub.add_parser("transcribe", help="Speech to text")
    vtr.add_argument("audio_file")
    vtr.add_argument("--language", default=None)

    video = sub.add_parser("video", help="Video studio")
    video_sub = video.add_subparsers(dest="video_command")
    vid = video_sub.add_parser("create", help="Generate a video clip via provider")
    vid.add_argument("prompt")
    vid.add_argument("--duration", type=int, default=5)
    vid.add_argument("--aspect", default="9:16")
    vid.add_argument("--image", default=None, help="Reference image (image-to-video)")
    video_sub.add_parser("list", help="Video history")

    music = sub.add_parser("music", help="Music studio")
    music_sub = music.add_subparsers(dest="music_command")
    mgen = music_sub.add_parser("create", help="Generate music via provider")
    mgen.add_argument("prompt")
    mgen.add_argument("--duration", type=int, default=30)
    mmix = music_sub.add_parser("mix", help="Mix voice over background music")
    mmix.add_argument("voice_file")
    mmix.add_argument("music_file")
    mmix.add_argument("--output", required=True)
    mmix.add_argument("--music-volume", type=float, default=0.15)

    editor = sub.add_parser("editor", help="FFmpeg video editor")
    ed_sub = editor.add_subparsers(dest="editor_command")
    em = ed_sub.add_parser("merge", help="Merge clips")
    em.add_argument("clips", nargs="+")
    em.add_argument("--output", required=True)
    et = ed_sub.add_parser("trim", help="Trim a clip")
    et.add_argument("clip"); et.add_argument("--output", required=True)
    et.add_argument("--start", type=float, default=0)
    et.add_argument("--duration", type=float, default=None)
    er = ed_sub.add_parser("resize", help="Resize a video")
    er.add_argument("clip"); er.add_argument("--output", required=True)
    er.add_argument("--width", type=int, default=720)
    er.add_argument("--height", type=int, default=1280)
    ea = ed_sub.add_parser("add-audio", help="Add audio track to video")
    ea.add_argument("video"); ea.add_argument("audio")
    ea.add_argument("--output", required=True)
    es = ed_sub.add_parser("subtitles", help="Burn SRT subtitles into video")
    es.add_argument("video"); es.add_argument("srt")
    es.add_argument("--output", required=True)

    jobs = sub.add_parser("jobs", help="Inspect background jobs")
    jobs_sub = jobs.add_subparsers(dest="jobs_command")
    jobs_sub.add_parser("list", help="List jobs")
    for action in ("pause", "cancel", "approve", "run"):
        sp = jobs_sub.add_parser(action, help=f"{action} a job")
        sp.add_argument("task_id")

    projects = sub.add_parser("projects", help="Manage creative projects")
    proj_sub = projects.add_subparsers(dest="projects_command")
    proj_sub.add_parser("list", help="List projects")
    create = proj_sub.add_parser("create", help="Create a project")
    create.add_argument("name")
    create.add_argument("--description", default="")
    return p




def _studio_command(settings, db, args) -> int:
    from pathlib import Path as _Path
    from . import editor as ed
    from .providers import ProviderError
    from .studios import Studios
    studios = Studios(settings, db)
    try:
        if args.command == "image":
            if args.image_command == "list":
                for a in db.list_assets("image"):
                    print(f"{a['id']}  {a['path']}  {a['prompt'][:60]}")
                return 0
            prompts = [args.prompt] * max(1, args.count)
            for asset in studios.generate_images_batch(prompts, args.aspect) \
                    if not args.preset else [studios.generate_image(args.prompt, preset=args.preset)]:
                print(f"Image saved: {asset['path']} ({asset['format']}, {asset['bytes']} bytes)")
            return 0
        if args.command == "voice":
            if args.voice_command == "transcribe":
                result = studios.transcribe(_Path(args.audio_file), args.language)
                print(result["text"])
                return 0
            asset = studios.generate_voice(args.text, args.voice, args.language)
            print(f"Voice saved: {asset['path']} ({asset['bytes']} bytes)")
            return 0
        if args.command == "video":
            if args.video_command == "list":
                for a in db.list_assets("video"):
                    print(f"{a['id']}  {a['path']}  {a['prompt'][:60]}")
                return 0
            asset = studios.generate_video(
                args.prompt, args.duration, args.aspect,
                image_path=_Path(args.image) if args.image else None)
            print(f"Video saved: {asset['path']} ({asset['bytes']} bytes)")
            return 0
        if args.command == "music":
            if args.music_command == "mix":
                info = ed.mix_audio(_Path(args.voice_file), _Path(args.music_file),
                                    _Path(args.output), music_volume=args.music_volume)
                print(f"Mixed: {args.output} ({info['duration_seconds']:.1f}s)")
                return 0
            asset = studios.generate_music(args.prompt, args.duration)
            print(f"Music saved: {asset['path']} license={asset['license']}")
            return 0
        if args.command == "editor":
            if args.editor_command == "merge":
                info = ed.merge_clips([_Path(c) for c in args.clips], _Path(args.output))
            elif args.editor_command == "trim":
                info = ed.trim_clip(_Path(args.clip), _Path(args.output), args.start, args.duration)
            elif args.editor_command == "resize":
                info = ed.resize_video(_Path(args.clip), _Path(args.output), args.width, args.height)
            elif args.editor_command == "add-audio":
                info = ed.add_audio(_Path(args.video), _Path(args.audio), _Path(args.output))
            elif args.editor_command == "subtitles":
                info = ed.burn_subtitles(_Path(args.video), _Path(args.srt), _Path(args.output))
            else:
                print("Use: opencreative editor --help", file=sys.stderr)
                return 2
            print(f"Done: {args.output} ({info['duration_seconds']:.1f}s, "
                  f"{info.get('width')}x{info.get('height')})")
            return 0
    except (ProviderError, ed.EditorError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 2


def _providers_command(db, args) -> int:
    from .providers import OpenAICompatibleClient, ProviderConfig, ProviderError
    cmd = args.providers_command or "list"
    if cmd == "list":
        providers = db.list_providers()
        if not providers:
            print("No providers configured yet. Add one, e.g.:")
            print("  export OPENROUTER_API_KEY=...   # your own key, never shared")
            print("  opencreative providers add --name openrouter --free \\")
            print("      --base-url https://openrouter.ai/api/v1 \\")
            print("      --model openrouter/free --api-key-env OPENROUTER_API_KEY")
        for row in providers:
            cfg = ProviderConfig.from_row(row)
            paid = "paid" if cfg.is_paid else "free"
            key = "key set" if cfg.api_key() else "NO KEY in env"
            print(f"{cfg.id}  {cfg.name}  [{cfg.category}/{paid}]  {cfg.base_url}  "
                  f"model={cfg.model or '-'}  caps={','.join(cfg.capabilities or [])}  {key}")
        return 0
    if cmd == "add":
        row = db.add_provider(
            name=args.name, category=args.category, base_url=args.base_url,
            model=args.model, api_key_env=args.api_key_env, is_paid=args.paid,
            capabilities=[c.strip() for c in args.capabilities.split(",") if c.strip()],
            priority=args.priority)
        print(f"Added provider {row['id']}: {args.name} "
              f"({'paid' if args.paid else 'free'}) — test it: "
              f"opencreative providers test {args.name}")
        return 0
    if cmd == "remove":
        if db.remove_provider(args.provider):
            print(f"Removed provider {args.provider}")
            return 0
        print(f"No such provider: {args.provider}", file=sys.stderr)
        return 1
    if cmd == "test":
        row = db.get_provider(args.provider)
        if not row:
            print(f"No such provider: {args.provider}", file=sys.stderr)
            return 1
        cfg = ProviderConfig.from_row(row)
        try:
            health = OpenAICompatibleClient(cfg).health_check()
        except ProviderError as exc:
            print(f"FAIL {cfg.name}: {exc}", file=sys.stderr)
            return 1
        print(f"OK {cfg.name}: {health['models_found']} models, "
              f"{health['latency_ms']}ms, configured model available: "
              f"{health['configured_model_available']}")
        return 0
    return 2


def _models_list(db, provider: str | None) -> int:
    from .providers import OpenAICompatibleClient, ProviderConfig, ProviderError
    row = db.get_provider(provider) if provider else None
    if row is None:
        llms = [r for r in db.list_providers() if r["category"] == "llm"]
        row = llms[0] if llms else None
    if row is None:
        print("No LLM provider configured. Add one: opencreative providers add --help",
              file=sys.stderr)
        return 1
    cfg = ProviderConfig.from_row(row)
    try:
        models = OpenAICompatibleClient(cfg).list_models()
    except ProviderError as exc:
        print(f"FAIL {cfg.name}: {exc}", file=sys.stderr)
        return 1
    for model in models:
        mark = " *" if model == cfg.model else ""
        print(f"{model}{mark}")
    return 0


def _studio(agent) -> int:
    print("OpenCreative Studio")
    print("1) Chat with agent   2) Projects   3) Jobs   4) Doctor   0) Exit")
    while True:
        try:
            choice = input("studio> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if choice == "0":
            return 0
        elif choice == "1":
            text = input("you> ").strip()
            if text:
                print(agent.handle(text)["reply"])
        elif choice == "2":
            print(agent.handle("project list")["reply"])
        elif choice == "3":
            jobs = agent.tools.execute("list_jobs")
            print("\n".join(f"{j['id']} {j['kind']} {j['status']}" for j in jobs) or "No jobs yet.")
        elif choice == "4":
            print(agent.handle("doctor")["reply"])
        else:
            print("Choose 0-4.")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0

    settings = load_settings()

    if args.command == "setup":
        settings.ensure_dirs()
        cfg = settings.save()
        db = Database(settings.db_path)
        db.close()
        logger = setup_logging(settings.logs_dir, settings.log_level)
        logger.info("setup complete home=%s", settings.home)
        print(f"OpenCreative AI {__version__} is set up.")
        print(f"  Home:     {settings.home}")
        print(f"  Config:   {cfg}")
        print(f"  Database: {settings.db_path}")
        print("Next: run 'opencreative doctor' to verify your environment.")
        return 0

    if args.command == "doctor":
        checks = run_doctor(settings)
        for c in checks:
            mark = "OK  " if c["ok"] else "FAIL"
            print(f"[{mark}] {c['name']}: {c['detail']}")
        return 0 if all(c["ok"] for c in checks) else 1

    if args.command == "config":
        print(json.dumps(settings.masked(), indent=2, ensure_ascii=False))
        return 0

    if args.command in ("chat", "studio"):
        settings.ensure_dirs()
        from .agent import Agent
        db = Database(settings.db_path)
        try:
            agent = Agent(settings, db)
            if args.command == "studio":
                return _studio(agent)
            if args.message:
                print(agent.handle(args.message)["reply"])
                return 0
            print("OpenCreative AI chat — 'exit' লিখলে বের হবে।")
            while True:
                try:
                    text = input("you> ").strip()
                except (EOFError, KeyboardInterrupt):
                    print()
                    return 0
                if text.lower() in ("exit", "quit", "বের হও"):
                    return 0
                if text:
                    print(agent.handle(text)["reply"])
        finally:
            db.close()
    if args.command == "web":
        from .web import serve
        serve(settings)
        return 0
    if args.command == "models":
        settings.ensure_dirs()
        db = Database(settings.db_path)
        try:
            return _models_list(db, args.provider)
        finally:
            db.close()
    if args.command in ("image", "voice", "video", "music", "editor"):
        settings.ensure_dirs()
        db = Database(settings.db_path)
        try:
            return _studio_command(settings, db, args)
        finally:
            db.close()

    # Commands that need the database
    settings.ensure_dirs()
    db = Database(settings.db_path)
    try:
        if args.command == "providers":
            return _providers_command(db, args)

        if args.command == "jobs":
            if args.jobs_command in (None, "list"):
                tasks = db.list_tasks()
                if not tasks:
                    print("No jobs yet.")
                for t in tasks:
                    print(f"{t['id']}  {t['kind']}  status={t['status']}  step={t['current_step'] or '-'}")
                return 0
            from .agent import Agent
            manager = Agent(settings, db).tasks
            try:
                if args.jobs_command == "approve":
                    task = manager.approve(args.task_id)
                    print(f"Approved {task['id']} — run it: opencreative jobs run {task['id']}")
                elif args.jobs_command == "run":
                    task = manager.run(args.task_id)
                    print(f"{task['id']} status={task['status']} step={task['current_step'] or '-'}")
                    if task["error"]:
                        print(task["error"])
                elif args.jobs_command == "pause":
                    print(f"Paused {manager.pause(args.task_id)['id']}")
                elif args.jobs_command == "cancel":
                    print(f"Cancelled {manager.cancel(args.task_id)['id']}")
            except ValueError as exc:
                print(str(exc), file=sys.stderr)
                return 1
            return 0

        if args.command == "resume":
            if args.task_id:
                from .agent import Agent
                try:
                    task = Agent(settings, db).tasks.run(args.task_id)
                except ValueError as exc:
                    print(str(exc), file=sys.stderr)
                    return 1
                print(f"{task['id']} status={task['status']} step={task['current_step'] or '-'}")
                if task["error"]:
                    print(task["error"])
                return 0
            tasks = db.unfinished_tasks()
            if not tasks:
                print("No unfinished jobs to resume.")
            for t in tasks:
                print(f"{t['id']}  {t['kind']}  status={t['status']}  step={t['current_step'] or '-'}")
            if tasks:
                print("Resume one with: opencreative resume <job-id>")
            return 0

        if args.command == "projects":
            if args.projects_command == "create":
                project = db.create_project(args.name, args.description)
                print(f"Created project {project['id']}: {project['name']}")
                return 0
            projects = db.list_projects()
            if not projects:
                print("No projects yet. Create one: opencreative projects create \"My Video\"")
            for proj in projects:
                print(f"{proj['id']}  {proj['name']}  status={proj['status']}  created={proj['created_at']}")
            return 0
    finally:
        db.close()

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
