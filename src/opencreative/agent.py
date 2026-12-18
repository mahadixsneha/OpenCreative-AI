"""Agent brain (Phase 2).

Understands Bengali/English requests via the planner, executes real local
tools through the registry, creates persistent production plans as tasks,
asks clarification when essentials are missing, and requires approval
before generation work. Conversation history is stored in SQLite.
Creative generation itself needs a provider (Phase 3) — the agent says so
plainly instead of pretending.
"""
from __future__ import annotations

from .config import Settings
from .db import Database
from .diagnostics import run_doctor
from .planner import clarification_questions, plan_request
from .providers import ProviderError, ProviderRouter
from .tasks import BlockedStep, TaskManager
from .tools import Tool, ToolRegistry

_T = {
    "greeting": {"bn": "হ্যালো! আমি OpenCreative AI। ভিডিও, ছবি, ভয়েস বা গান বানাতে চাইলে বলো — যেমন: \"ঈদের 30 সেকেন্ডের কার্টুন রিল বানাও\"।",
                 "en": "Hello! I'm OpenCreative AI. Ask me for a video, image, voice or music — e.g. \"make a 30 second cartoon reel about Eid\"."},
    "unknown": {"bn": "বুঝতে পারিনি। ভিডিও/ছবি/ভয়েস/গান বানানো, প্রজেক্ট লিস্ট, বা সিস্টেম চেক — এর যেকোনো একটা বলো।",
                "en": "I didn't understand that. Try asking for a video/image/voice/music, project list, or system check."},
    "plan_ready": {"bn": "প্ল্যান তৈরি। খরচ: Unknown (এখনো কোনো provider সেট করা নেই, Phase 3-তে আসবে)। শুরু করতে approve করো: opencreative jobs approve {tid}",
                   "en": "Plan ready. Cost: Unknown (no provider configured yet, arrives in Phase 3). Approve to start: opencreative jobs approve {tid}"},
    "clarify": {"bn": "প্ল্যান বানানোর আগে একটু জানতে হবে:", "en": "Before I make the plan, I need to know:"},
}


class Agent:
    def __init__(self, settings: Settings, db: Database):
        self.settings = settings
        self.db = db
        self.router = ProviderRouter(db)
        from .studios import Studios
        self.studios = Studios(settings, db)
        self.tasks = TaskManager(db, step_handlers={
            "generate_script": self._step_generate_script,
            "enhance_prompt": self._step_enhance_prompt,
            "create_storyboard": self._step_storyboard,
            "generate_image": self._step_image,
            "generate_voice": self._step_voice,
            "generate_narration": self._step_voice,
            "generate_music": self._step_music,
            "select_music": self._step_music,
            "generate_scenes": self._step_scenes,
            "create_subtitles": self._step_subtitles,
            "normalize_audio": self._step_normalize,
            "mix_audio": self._step_mix,
            "assemble_timeline": self._step_assemble,
            "render_ffmpeg": self._step_render,
            "validate_output": self._step_validate,
            "export": self._step_export,
        })
        self.tools = ToolRegistry()
        self._register_tools()

    def _register_tools(self) -> None:
        self.tools.register(Tool(
            "create_project", "Create a creative project",
            {"name": {"type": "string", "required": True},
             "description": {"type": "string", "required": False}},
            lambda name, description="": self.db.create_project(name, description)))
        self.tools.register(Tool(
            "list_projects", "List creative projects", {},
            lambda: self.db.list_projects()))
        self.tools.register(Tool(
            "doctor", "Run environment diagnostics", {},
            lambda: run_doctor(self.settings)))
        self.tools.register(Tool(
            "list_jobs", "List persisted jobs", {},
            lambda: self.db.list_tasks()))

    def handle(self, text: str, conversation_id: str | None = None) -> dict:
        if conversation_id is None:
            latest = self.db.latest_conversation()
            conversation_id = latest["id"] if latest else self.db.create_conversation()["id"]
        self.db.add_message(conversation_id, "user", text)

        plan = plan_request(text)
        lang = plan.language
        result: dict = {"conversation_id": conversation_id, "intent": plan.intent,
                        "plan": plan.to_dict(), "task_id": None}

        if plan.intent == "doctor":
            checks = self.tools.execute("doctor")
            bad = [c for c in checks if not c["ok"]]
            reply = ("সব ঠিক আছে ✅" if not bad else
                     "সমস্যা আছে: " + "; ".join(f"{c['name']}: {c['detail']}" for c in bad)) \
                if lang == "bn" else \
                ("All checks OK ✅" if not bad else
                 "Problems: " + "; ".join(f"{c['name']}: {c['detail']}" for c in bad))
            result["checks"] = checks
        elif plan.intent == "list_projects":
            projects = self.tools.execute("list_projects")
            if projects:
                reply = "\n".join(f"- {p['name']} ({p['id']})" for p in projects)
            else:
                reply = "এখনো কোনো প্রজেক্ট নেই।" if lang == "bn" else "No projects yet."
            result["projects"] = projects
        elif plan.intent == "create_project":
            name = text.strip()
            project = self.tools.execute("create_project", name=name)
            reply = (f"প্রজেক্ট তৈরি: {project['name']} ({project['id']})" if lang == "bn"
                     else f"Project created: {project['name']} ({project['id']})")
            result["project"] = project
        elif plan.intent in ("video", "image", "voice", "music"):
            if plan.missing:
                questions = clarification_questions(plan)
                reply = _T["clarify"][lang] + "\n" + "\n".join(f"- {q}" for q in questions)
                result["clarification"] = questions
            else:
                task = self.tasks.create(plan.intent, plan.to_dict(),
                                         requires_approval=plan.requires_approval)
                result["task_id"] = task["id"]
                steps = " → ".join(plan.steps)
                reply = (f"{plan.intent} প্ল্যান ({task['id']}): {steps}\n"
                         + _T["plan_ready"][lang].format(tid=task["id"]))
        elif text.strip().lower() in ("hi", "hello", "হাই", "হ্যালো", "salam", "সালাম"):
            reply = _T["greeting"][lang]
        else:
            reply = _T["unknown"][lang]

        result["reply"] = reply
        self.db.add_message(conversation_id, "assistant", reply,
                            meta={"intent": plan.intent, "task_id": result["task_id"]})
        return result


    # --- provider-backed steps (real LLM calls when configured) ---------
    def _llm(self, system: str, user: str) -> dict:
        try:
            return self.router.chat(
                [{"role": "system", "content": system},
                 {"role": "user", "content": user}])
        except ProviderError as exc:
            raise BlockedStep(str(exc)) from exc

    def _step_generate_script(self, plan: dict, task: dict) -> dict:
        lang = "Bengali" if plan.get("language") == "bn" else "English"
        result = self._llm(
            "You are a scriptwriter for short-form video. Write a scene-by-scene "
            "script with dialogue and visual description per scene.",
            f"Topic: {plan.get('topic')}\nLanguage: {lang}\n"
            f"Duration: {plan.get('duration_seconds')} seconds\n"
            f"Style: {plan.get('style') or 'natural'}")
        return {"script": result["content"], "provider": result["provider"],
                "model": result["model"], "cost_usd": result["cost_usd"]}

    def _step_enhance_prompt(self, plan: dict, task: dict) -> dict:
        result = self._llm(
            "You enhance image generation prompts. Return one detailed prompt only.",
            f"Enhance this image request: {plan.get('topic')} "
            f"(style: {plan.get('style') or 'natural'}, aspect: {plan.get('aspect_ratio')})")
        return {"enhanced_prompt": result["content"], "provider": result["provider"],
                "model": result["model"], "cost_usd": result["cost_usd"]}

    # --- studio / editor steps ------------------------------------------
    def _outputs(self, task: dict) -> list:
        import json as _json
        fresh = self.db.get_task(task["id"]) or task
        return _json.loads(fresh.get("outputs") or "[]")

    def _last_output(self, task: dict, step: str) -> dict:
        for item in reversed(self._outputs(task)):
            if item["step"] == step:
                return item["output"] if isinstance(item["output"], dict) else {}
        return {}

    def _step_storyboard(self, plan: dict, task: dict) -> dict:
        script = self._last_output(task, "generate_script").get("script", plan.get("topic", ""))
        result = self._llm(
            "You create storyboards. Return numbered scenes, each with visual "
            "description, dialogue and duration in seconds.",
            f"Script:\n{script}\nTotal duration: {plan.get('duration_seconds')}s, "
            f"aspect: {plan.get('aspect_ratio')}")
        return {"storyboard": result["content"], "provider": result["provider"]}

    def _step_image(self, plan: dict, task: dict) -> dict:
        prompt = self._last_output(task, "enhance_prompt").get(
            "enhanced_prompt", plan.get("topic", ""))
        try:
            return self.studios.generate_image(prompt, plan.get("aspect_ratio") or "1:1")
        except ProviderError as exc:
            raise BlockedStep(str(exc)) from exc

    def _step_voice(self, plan: dict, task: dict) -> dict:
        text = self._last_output(task, "generate_script").get("script", plan.get("topic", ""))
        try:
            return self.studios.generate_voice(text[:4000], language=plan.get("language", "bn"))
        except ProviderError as exc:
            raise BlockedStep(str(exc)) from exc

    def _step_music(self, plan: dict, task: dict) -> dict:
        try:
            return self.studios.generate_music(
                f"background music for: {plan.get('topic','')}",
                duration_seconds=plan.get("duration_seconds") or 30)
        except ProviderError as exc:
            raise BlockedStep(str(exc)) from exc

    def _step_scenes(self, plan: dict, task: dict) -> dict:
        storyboard = self._last_output(task, "create_storyboard").get("storyboard", "")
        prompts = [line.strip() for line in storyboard.splitlines() if line.strip()][:6]
        if not prompts:
            prompts = [plan.get("topic", "scene")]
        clips = []
        try:
            for prompt in prompts:
                clips.append(self.studios.generate_video(
                    prompt, duration_seconds=5,
                    aspect_ratio=plan.get("aspect_ratio") or "9:16"))
        except ProviderError as exc:
            raise BlockedStep(str(exc)) from exc
        return {"clips": [c["path"] for c in clips]}

    def _step_subtitles(self, plan: dict, task: dict) -> dict:
        from pathlib import Path as _Path
        from .editor import make_srt
        script = self._last_output(task, "generate_script").get("script", "")
        lines = [ln.strip() for ln in script.splitlines() if ln.strip()][:20] or [plan.get("topic", "")]
        total = plan.get("duration_seconds") or 30
        per = total / len(lines)
        srt = make_srt([(i * per, (i + 1) * per, ln) for i, ln in enumerate(lines)])
        path = self.studios.assets_dir / f"subtitles-{task['id']}.srt"
        path.write_text(srt, encoding="utf-8")
        return {"srt_path": str(path), "lines": len(lines)}

    def _step_normalize(self, plan: dict, task: dict) -> dict:
        from pathlib import Path as _Path
        from .editor import normalize_audio
        src = self._last_output(task, "generate_voice").get("path")
        if not src:
            raise BlockedStep("no voice asset to normalize")
        out = _Path(src).with_suffix(".norm.mp3")
        return normalize_audio(_Path(src), out)

    def _step_mix(self, plan: dict, task: dict) -> dict:
        from pathlib import Path as _Path
        from .editor import mix_audio
        music = self._last_output(task, "generate_music").get("path")
        voice = self._last_output(task, "generate_voice").get("path")
        if not music:
            raise BlockedStep("no music asset to mix")
        if not voice:
            return {"path": music, "note": "music only, no voice track"}
        out = _Path(music).with_suffix(".mix.mp3")
        return mix_audio(_Path(voice), _Path(music), out)

    def _step_assemble(self, plan: dict, task: dict) -> dict:
        clips = self._last_output(task, "generate_scenes").get("clips", [])
        if not clips:
            raise BlockedStep("no scene clips to assemble")
        audio = (self._last_output(task, "generate_narration").get("path")
                 or self._last_output(task, "select_music").get("path"))
        srt = self._last_output(task, "create_subtitles").get("srt_path")
        timeline = {"width": 720, "height": 1280, "clips": clips,
                    "audio": audio, "subtitles_srt": srt}
        return {"timeline": timeline}

    def _step_render(self, plan: dict, task: dict) -> dict:
        from pathlib import Path as _Path
        from .editor import render_timeline
        timeline = self._last_output(task, "assemble_timeline").get("timeline")
        if not timeline:
            raise BlockedStep("no timeline to render")
        out = self.studios.assets_dir / f"final-{task['id']}.mp4"
        info = render_timeline(timeline, out)
        self.db.add_asset("video", str(out), prompt=plan.get("topic", ""), meta=info)
        return {"path": str(out), **info}

    def _step_validate(self, plan: dict, task: dict) -> dict:
        from pathlib import Path as _Path
        from .media import probe, validate_media_file
        for step in ("render_ffmpeg", "generate_image", "generate_voice",
                     "generate_music", "mix_audio", "normalize_audio"):
            path = self._last_output(task, step).get("path")
            if path:
                info = validate_media_file(_Path(path))
                if info["format"] in ("mp4", "mp3", "wav", "ogg"):
                    info.update(probe(_Path(path)))
                return info
        raise BlockedStep("no output asset to validate")

    def _step_export(self, plan: dict, task: dict) -> dict:
        import shutil as _shutil
        from pathlib import Path as _Path
        validated = self._last_output(task, "validate_output")
        src = validated.get("path")
        if not src:
            raise BlockedStep("nothing validated to export")
        export_dir = self.settings.projects_dir / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        dest = export_dir / _Path(src).name
        _shutil.copyfile(src, dest)
        return {"exported_to": str(dest)}
