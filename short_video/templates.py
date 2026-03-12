"""Template skeletons for each short format.

Each template defines:
- hook patterns (categorised by emotional tone)
- body structure
- closing pattern (designed to loop back into the hook)
- default CTA
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScriptSkeleton:
    """Partially-filled script that Phase 2 (LLM) enriches."""

    format_type: str
    hook: str
    body: str
    closing: str
    cta: str
    visual_style: str
    emotional_tone: str


# ---------------------------------------------------------------------------
# Hook banks — keyed by emotional tone
# {verse} / {book} / {chapter} / {topic} are filled at Phase 1
# ---------------------------------------------------------------------------

HOOKS: dict[str, dict[str, list[str]]] = {
    "verse_of_day": {
        "awe": [
            "This single verse has brought millions to their knees.",
            "One line of scripture — and it changes everything.",
        ],
        "curiosity": [
            "Why does this one verse keep showing up in people's darkest moments?",
            "You've heard this verse a hundred times — but never like this.",
        ],
        "inspiration": [
            "This one verse changed how I handle fear.",
            "When life feels heavy, this verse cuts through the noise.",
        ],
        "surprise": [
            "Most people completely miss what this verse actually means.",
            "This verse doesn't say what you think it says.",
        ],
    },
    "did_you_know": {
        "awe": [
            "The archaeology behind this story is staggering.",
            "What they found in the ruins rewrites everything.",
        ],
        "curiosity": [
            "Did you know {topic}?",
            "Here's a fact about {book} that scholars rarely mention.",
        ],
        "inspiration": [
            "When you learn the history, this story hits differently.",
            "The real history makes this passage even more powerful.",
        ],
        "surprise": [
            "This is the detail your Quran teacher never told you.",
            "Historians were shocked when they discovered this about {book}.",
        ],
    },
    "character_profile": {
        "awe": [
            "One of the most extraordinary lives in all of scripture.",
            "No Hollywood script could match this real story.",
        ],
        "curiosity": [
            "What if I told you this Quranic figure had a fatal flaw?",
            "Everyone remembers the triumph — almost nobody knows the failure.",
        ],
        "inspiration": [
            "From the lowest point imaginable to an unbelievable comeback.",
            "This person's story proves that no failure is final.",
        ],
        "surprise": [
            "This is the darkest chapter of a Quranic figure's life.",
            "The part of this story they skip in religious education.",
        ],
    },
    "modern_application": {
        "awe": [
            "A three-thousand-year-old piece of advice that outperforms any self-help book.",
            "Ancient wisdom that modern science is only now catching up to.",
        ],
        "curiosity": [
            "What does a Proverb written millennia ago have to do with your Monday morning?",
            "Before therapists existed, there was this.",
        ],
        "inspiration": [
            "Struggling with {topic}? This ancient verse has the answer.",
            "The most practical life advice was written thousands of years ago.",
        ],
        "surprise": [
            "This ancient teaching predicted a problem we face every single day.",
            "You already follow this rule — you just don't know where it came from.",
        ],
    },
}

# ---------------------------------------------------------------------------
# Closing lines — designed to loop back into the hook
# ---------------------------------------------------------------------------

CLOSINGS: dict[str, list[str]] = {
    "verse_of_day": [
        "And that is why this single verse keeps changing lives.",
        "One verse. A lifetime of strength.",
    ],
    "did_you_know": [
        "The more you dig, the more the Quran reveals.",
        "History doesn't just confirm the story — it deepens it.",
    ],
    "character_profile": [
        "Every great story has a turning point. This was theirs.",
        "From failure to legacy — the Quran never hides the truth.",
    ],
    "modern_application": [
        "Three thousand years later, the advice still works.",
        "Ancient words. Modern power.",
    ],
}

# ---------------------------------------------------------------------------
# Visual style descriptions per format (used in visual prompts)
# ---------------------------------------------------------------------------

VISUAL_STYLES: dict[str, str] = {
    "verse_of_day": (
        "Narrative-driven Quranic illustration showing the exact subject or event "
        "from the verse — divine presence, creation events, or key imagery. "
        "No generic landscapes. 9:16 vertical, reverent atmosphere, 4K ultra-detailed. "
        "No text, no captions, no watermarks."
    ),
    "did_you_know": (
        "Documentary-style cinematic illustration. When the passage describes people "
        "or events, show those — not just ruins or artifacts. Ancient artifacts, "
        "archaeological ruins, or historical reconstruction when relevant. "
        "Dramatic side-lighting, 9:16 vertical composition, 4K. "
        "No text, no captions, no watermarks."
    ),
    "character_profile": (
        "Dramatic portrait-style Quranic illustration. Single figure, period-accurate "
        "clothing, actively doing something from the story. Intense lighting, "
        "9:16 vertical composition, oil-painting quality, 4K. "
        "No text, no captions, no watermarks."
    ),
    "modern_application": (
        "Split-tone cinematic scene blending ancient and modern aesthetics. "
        "Show the teaching in action when possible. Warm tones, contemplative mood, "
        "9:16 vertical composition, 4K. No text, no captions, no watermarks."
    ),
}

# ---------------------------------------------------------------------------
# Word budget per section (at ~2.5 words/second narration pace at 1.0 rate)
# ---------------------------------------------------------------------------

BASELINE_WPS: float = 2.5  # words per second at speaking_rate=1.0

WORD_BUDGETS: dict[int, dict[str, int]] = {
    30: {"hook": 15, "body": 45, "closing": 10, "cta": 5},
    45: {"hook": 20, "body": 80, "closing": 15, "cta": 8},
    60: {"hook": 25, "body": 110, "closing": 15, "cta": 10},
}


def get_word_budget(
    duration_s: int,
    duration_max_s: int | None = None,
    tts_speaking_rate: float = 1.0,
) -> dict[str, int]:
    """Return word budget for script sections. If duration_max_s and tts_speaking_rate
    are set, cap total words so audio at that rate stays <= duration_max_s (e.g. 60s).
    """
    if duration_s in WORD_BUDGETS:
        raw = WORD_BUDGETS[duration_s].copy()
    else:
        closest = min(WORD_BUDGETS, key=lambda k: abs(k - duration_s))
        raw = WORD_BUDGETS[closest].copy()

    if duration_max_s is not None and tts_speaking_rate > 0:
        max_words = int(duration_max_s * BASELINE_WPS * tts_speaking_rate)
        total = sum(raw.values())
        if total > max_words and total > 0:
            scale = max_words / total
            raw = {k: max(1, int(v * scale)) for k, v in raw.items()}
    return raw


# ---------------------------------------------------------------------------
# Body template per format (Phase 1 fills placeholders, Phase 2 enriches)
# ---------------------------------------------------------------------------

BODY_TEMPLATES: dict[str, str] = {
    "verse_of_day": (
        "{verse_text} ... "
        "{reflection}"
    ),
    "did_you_know": (
        "{historical_fact} "
        "{reframe_insight}"
    ),
    "character_profile": (
        "{character_intro} "
        "{biggest_flaw} "
        "{greatest_triumph} "
        "{lesson}"
    ),
    "modern_application": (
        "{modern_scenario} "
        "{ancient_teaching} "
        "{direct_application}"
    ),
}


def build_skeleton(
    *,
    format_type: str,
    emotional_tone: str,
    duration_s: int,
    cta: str,
    placeholders: dict[str, str] | None = None,
) -> ScriptSkeleton:
    """Assemble a Phase-1 script skeleton from templates.

    *placeholders* can pre-fill known values like {verse_text}, {book}, etc.
    Unfilled placeholders remain as ``{key}`` markers for the LLM to replace.
    """
    tone = emotional_tone if emotional_tone in ("awe", "curiosity", "inspiration", "surprise") else "inspiration"

    hooks = HOOKS.get(format_type, HOOKS["verse_of_day"])
    hook_list = hooks.get(tone, hooks["inspiration"])
    hook = hook_list[0]

    closing_list = CLOSINGS.get(format_type, CLOSINGS["verse_of_day"])
    closing = closing_list[0]

    body = BODY_TEMPLATES.get(format_type, BODY_TEMPLATES["verse_of_day"])

    visual_style = VISUAL_STYLES.get(format_type, VISUAL_STYLES["verse_of_day"])

    subs = placeholders or {}
    for key, val in subs.items():
        hook = hook.replace(f"{{{key}}}", val)
        body = body.replace(f"{{{key}}}", val)
        closing = closing.replace(f"{{{key}}}", val)

    return ScriptSkeleton(
        format_type=format_type,
        hook=hook,
        body=body,
        closing=closing,
        cta=cta,
        visual_style=visual_style,
        emotional_tone=tone,
    )
