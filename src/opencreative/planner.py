"""Deterministic task planner (Phase 2).

No LLM provider exists until Phase 3, so planning here is honest rule-based
NLU: it understands Bengali (script + romanized) and English creative
requests, extracts duration / aspect ratio / style / language, decomposes
them into ordered steps, and asks for clarification when essentials are
missing instead of guessing. When an LLM provider is configured (Phase 3)
it will enrich plans through the same Plan structure.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

_BENGALI = re.compile(r"[\u0980-\u09FF]")

# intent -> keywords (Bengali script, romanized Bangla, English)
_INTENTS: list[tuple[str, tuple[str, ...]]] = [
    ("video", ("ভিডিও", "video", "reel", "রিল", "animation", "অ্যানিমেশন", "cartoon", "কার্টুন")),
    ("image", ("ছবি", "image", "picture", "poster", "পোস্টার", "thumbnail", "থাম্বনেইল", "banner", "ব্যানার", "chobi")),
    ("voice", ("ভয়েস", "voice", "tts", "narration", "কণ্ঠ", "voiceover", "voice-over")),
    ("music", ("গান", "music", "song", "background music", "ব্যাকগ্রাউন্ড মিউজিক", "সুর")),
    ("doctor", ("doctor", "diagnostic", "সিস্টেম চেক", "system check", "ঠিক আছে কিনা")),
    ("list_projects", ("project list", "projects", "প্রজেক্ট লিস্ট", "প্রজেক্টগুলো", "amar project")),
    ("create_project", ("create project", "new project", "প্রজেক্ট তৈরি", "project banao", "প্রজেক্ট বানাও")),
]

_CREATE_WORDS = ("বানাও", "তৈরি", "banao", "banaw", "create", "make", "generate", "chai", "চাই", "করো", "koro", "দাও", "dao")

_STYLES = {
    "cartoon": ("cartoon", "কার্টুন"), "anime": ("anime", "অ্যানিমে"),
    "realistic": ("realistic", "বাস্তব", "real"), "3d": ("3d", "থ্রিডি"),
    "emotional": ("emotional", "আবেগ", "কান্না", "sad", "দুঃখ"),
    "funny": ("funny", "মজার", "হাসির", "comedy"), "horror": ("horror", "ভূত", "ভয়ের"),
}

# Production steps per creative kind (master-prompt workflow, section 5)
_STEPS = {
    "video": ["validate_plan", "estimate_cost", "generate_script", "create_storyboard",
              "generate_scenes", "generate_narration", "select_music",
              "create_subtitles", "assemble_timeline", "render_ffmpeg",
              "validate_output", "export"],
    "image": ["validate_plan", "estimate_cost", "enhance_prompt",
              "generate_image", "validate_output", "export"],
    "voice": ["validate_plan", "estimate_cost", "generate_voice",
              "normalize_audio", "validate_output", "export"],
    "music": ["validate_plan", "estimate_cost", "generate_music",
              "mix_audio", "validate_output", "export"],
}

# Steps that need an AI provider (Phase 3+) — executed honestly as blocked
# until a provider is configured; never faked.
PROVIDER_STEPS = {"generate_script", "create_storyboard", "generate_scenes",
                  "generate_narration", "generate_image", "generate_voice",
                  "generate_music", "enhance_prompt"}


@dataclass
class Plan:
    intent: str
    topic: str
    language: str  # bn | en
    duration_seconds: int | None = None
    aspect_ratio: str | None = None
    style: str | None = None
    steps: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    requires_approval: bool = False
    estimated_cost_usd: float | None = None  # None = Unknown, never invented

    def to_dict(self) -> dict:
        return asdict(self)


def detect_language(text: str) -> str:
    return "bn" if _BENGALI.search(text) else "en"


def _extract_duration(text: str) -> int | None:
    m = re.search(r"(\d+)\s*(সেকেন্ড|second|sec|s\b)", text, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d+)\s*(মিনিট|minute|min\b)", text, re.I)
    if m:
        return int(m.group(1)) * 60
    return None


def _extract_aspect(text: str) -> str | None:
    m = re.search(r"\b(9:16|16:9|1:1|4:5|4:3|3:4)\b", text)
    if m:
        return m.group(1)
    low = text.lower()
    if any(w in low for w in ("vertical", "ভার্টিকাল", "reel", "রিল", "shorts", "শর্টস")):
        return "9:16"
    if any(w in low for w in ("horizontal", "landscape", "হরিজন্টাল", "youtube", "ইউটিউব")):
        return "16:9"
    if any(w in low for w in ("square", "স্কয়ার")):
        return "1:1"
    return None


def _extract_style(text: str) -> str | None:
    low = text.lower()
    for style, words in _STYLES.items():
        if any(w in low for w in words):
            return style
    return None


def plan_request(text: str) -> Plan:
    """Turn a natural-language request into a structured plan."""
    low = text.lower()
    language = detect_language(text)
    intent = "unknown"
    for name, keywords in _INTENTS:
        if any(k in low for k in keywords):
            intent = name
            break
    # A bare creative noun without a create verb is still a creative request
    # in chat context ("ঈদের কার্টুন ভিডিও"), but greetings stay unknown.
    if intent in _STEPS and not any(w in low for w in _CREATE_WORDS) and len(text.split()) <= 2:
        pass  # short request still plans; clarification will ask the rest

    plan = Plan(intent=intent, topic=text.strip(), language=language)
    if intent in _STEPS:
        plan.steps = list(_STEPS[intent])
        plan.style = _extract_style(text)
        plan.requires_approval = True  # generation may cost money (Phase 3)
        if intent == "video":
            plan.duration_seconds = _extract_duration(text)
            plan.aspect_ratio = _extract_aspect(text)
            if plan.duration_seconds is None:
                plan.missing.append("duration_seconds")
            if plan.aspect_ratio is None:
                plan.missing.append("aspect_ratio")
        elif intent == "image":
            plan.aspect_ratio = _extract_aspect(text)
            if plan.aspect_ratio is None:
                plan.missing.append("aspect_ratio")
    return plan


_QUESTIONS = {
    "duration_seconds": {"bn": "ভিডিওটা কত সেকেন্ডের হবে? (যেমন: 30 সেকেন্ড)",
                         "en": "How long should the video be? (e.g. 30 seconds)"},
    "aspect_ratio": {"bn": "কোন সাইজে হবে — vertical 9:16 (Reel), horizontal 16:9, নাকি square 1:1?",
                     "en": "Which aspect ratio — vertical 9:16 (Reel), horizontal 16:9, or square 1:1?"},
}


def clarification_questions(plan: Plan) -> list[str]:
    return [_QUESTIONS[m][plan.language] for m in plan.missing if m in _QUESTIONS]
