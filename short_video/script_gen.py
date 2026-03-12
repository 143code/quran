"""Hybrid script generation engine.

Phase 1 (deterministic): Assemble a template skeleton with known values.
Phase 2 (cloud LLM):     Send the skeleton + context to Gemini/OpenAI for
                          creative enrichment (hook, reflection, visual prompts).
Fallback:                 If the LLM is unavailable or returns invalid output,
                          the template-only script is used as-is.
"""

from __future__ import annotations

import json
import logging
import math
import re
from typing import Any

from .config import ShortsConfig
from .intake import ShortsInput
from .output import ShortsScript, build_shorts_script
from .prompts import CONTINUOUS_VISUAL_ADDENDUM, SYSTEM_PROMPT, render_user_prompt
from .templates import build_skeleton, get_word_budget

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# LLM client helpers (lazy-loaded to avoid import errors when provider=none)
# ---------------------------------------------------------------------------

def _call_gemini(model: str, system: str, user: str, gcp_project: str | None) -> str:
    import os

    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if api_key:
        import google.generativeai as genai  # type: ignore
        genai.configure(api_key=api_key)
        gen_model = genai.GenerativeModel(model_name=model, system_instruction=system)
        response = gen_model.generate_content(user)
        return response.text

    from vertexai.generative_models import GenerativeModel  # type: ignore
    import vertexai  # type: ignore

    project = gcp_project or os.getenv("GOOGLE_CLOUD_PROJECT")
    location = os.getenv("VERTEX_LOCATION", "us-central1")
    vertexai.init(project=project, location=location)

    gen_model = GenerativeModel(
        model_name=model,
        system_instruction=[system],
    )
    response = gen_model.generate_content(user)
    return response.text


def _call_openai(model: str, system: str, user: str) -> str:
    import openai  # type: ignore

    client = openai.OpenAI()
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        temperature=0.8,
    )
    return response.choices[0].message.content or ""


def _call_llm(cfg: ShortsConfig, system: str, user: str) -> str:
    if cfg.llm_provider == "gemini":
        return _call_gemini(cfg.llm_model, system, user, cfg.gcp_project)
    if cfg.llm_provider == "openai":
        return _call_openai(cfg.llm_model, system, user)
    raise ValueError(f"Unknown LLM provider: {cfg.llm_provider}")


def _parse_json_response(raw: str) -> dict[str, Any]:
    """Extract JSON from LLM response, tolerating markdown fences."""
    cleaned = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*\n?(.*?)```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    return json.loads(cleaned)


_MARKDOWN_RE = re.compile(r"[*_#]+")


def _sanitize_text(text: str) -> str:
    """Strip markdown formatting artifacts that LLMs inject into prose."""
    return _MARKDOWN_RE.sub("", text).strip()


def _count_narration_words(result: dict[str, Any]) -> int:
    """Count words in the assembled narration from a result dict."""
    parts = [
        result.get("hook_text", ""),
        result.get("body_text", ""),
        result.get("closing_text", ""),
        result.get("cta_text", ""),
    ]
    return len(" ".join(parts).split())


# ---------------------------------------------------------------------------
# Phase 1 — template-only script assembly
# ---------------------------------------------------------------------------

def _phase1_template(
    inp: ShortsInput,
    cfg: ShortsConfig,
    duration_s: int,
) -> dict[str, Any]:
    """Build a template-only script (no LLM). Always succeeds."""
    budget = get_word_budget(
        duration_s,
        duration_max_s=getattr(cfg, "duration_max_s", None),
        tts_speaking_rate=getattr(cfg, "tts_speaking_rate", 1.0),
    )
    placeholders: dict[str, str] = {
        "verse_text": inp.verse_text,
        "book": inp.source_ref.split()[0] if inp.source_ref else "Quran",
        "topic": inp.extra.get("topic", inp.title),
        "character_name": inp.extra.get("character_name", ""),
    }
    skeleton = build_skeleton(
        format_type=inp.format_type,
        emotional_tone="inspiration",
        duration_s=duration_s,
        cta=cfg.cta_default,
        placeholders=placeholders,
    )

    max_seg = getattr(cfg, "max_segment_duration_s", 6.0)
    base_clips = max(
        math.ceil(duration_s / cfg.grok_clip_duration_s),
        math.ceil(duration_s / max_seg),
    )
    # For 45–60s shorts, always plan at least 10 visual prompts so we can trim to 8–10 later.
    if 45 <= duration_s <= getattr(cfg, "duration_max_s", duration_s):
        n_clips = max(10, base_clips)
    else:
        n_clips = base_clips
    cap_dur = min(float(cfg.grok_clip_duration_s), max_seg)
    default_visuals = [
        {
            "description": f"{skeleton.visual_style} Scene {i + 1}: {inp.title}",
            "duration_s": cap_dur,
        }
        for i in range(n_clips)
    ]

    return {
        "hook_text": skeleton.hook,
        "body_text": skeleton.body,
        "closing_text": skeleton.closing,
        "cta_text": skeleton.cta,
        "visual_prompts": default_visuals,
        "emotional_tone": skeleton.emotional_tone,
    }


# ---------------------------------------------------------------------------
# Phase 2 — LLM enrichment
# ---------------------------------------------------------------------------

def _assemble_body_from_llm(format_type: str, llm: dict[str, Any]) -> str:
    """Construct the body_text from format-specific LLM fields."""
    if format_type == "verse_of_day":
        body = (llm.get("body_text") or "").strip()
        reflection = (llm.get("reflection") or "").strip()
        if reflection and "{reflection}" in body:
            body = body.replace("{reflection}", reflection)
        return body
    if format_type == "did_you_know":
        fact = llm.get("historical_fact", "")
        reframe = llm.get("reframe_insight", "")
        return f"{fact} {reframe}".strip()
    if format_type == "character_profile":
        flaw = llm.get("biggest_flaw", "")
        triumph = llm.get("greatest_triumph", "")
        lesson = llm.get("lesson", "")
        return f"{flaw} {triumph} {lesson}".strip()
    if format_type == "modern_application":
        teaching = llm.get("ancient_teaching", "")
        application = llm.get("direct_application", "")
        return f"{teaching} {application}".strip()
    return llm.get("body_text", "")


def _phase2_llm(
    inp: ShortsInput,
    cfg: ShortsConfig,
    fallback: dict[str, Any],
    duration_s: int,
) -> dict[str, Any]:
    """Call the LLM and merge its output over the template fallback.

    If the LLM's word count is below 80% of the budget, re-prompt once
    with an explicit expansion instruction.
    """
    budget_dict = get_word_budget(
        duration_s,
        duration_max_s=getattr(cfg, "duration_max_s", None),
        tts_speaking_rate=getattr(cfg, "tts_speaking_rate", 1.0),
    )
    budget_total = sum(budget_dict.values())
    min_words = int(budget_total * 0.80)
    from .templates import VISUAL_STYLES

    visual_style = VISUAL_STYLES.get(inp.format_type, VISUAL_STYLES["verse_of_day"])
    max_seg = getattr(cfg, "max_segment_duration_s", 6.0)
    base_clips = max(
        math.ceil(duration_s / cfg.grok_clip_duration_s),
        math.ceil(duration_s / max_seg),
    )
    if 45 <= duration_s <= getattr(cfg, "duration_max_s", duration_s):
        n_clips = max(10, base_clips)
    else:
        n_clips = base_clips
    extra_prompt: dict[str, str] = {}
    if inp.extra.get("character_name"):
        extra_prompt["character_name"] = inp.extra["character_name"]

    user_prompt = render_user_prompt(
        format_type=inp.format_type,
        source_ref=inp.source_ref,
        verse_text=inp.verse_text,
        duration_s=duration_s,
        word_budget=budget_dict,
        emotional_tone="inspiration",
        visual_style=visual_style,
        n_visual_prompts=n_clips,
        extra=extra_prompt if extra_prompt else None,
        continuous_visuals=cfg.continuous_visuals,
    )
    system_prompt = SYSTEM_PROMPT + (CONTINUOUS_VISUAL_ADDENDUM if cfg.continuous_visuals else "")

    try:
        raw = _call_llm(cfg, system_prompt, user_prompt)
        llm = _parse_json_response(raw)
    except Exception as exc:
        logger.warning("LLM call failed for %s, using template fallback: %s", inp.input_id, exc)
        return fallback

    result = _merge_llm_result(llm, inp.format_type, fallback)
    word_count = _count_narration_words(result)

    if word_count < min_words:
        logger.warning(
            "LLM produced only %d words (need >= %d for %ds). Re-prompting...",
            word_count, min_words, duration_s,
        )
        expand_prompt = (
            f"{user_prompt}\n\n"
            f"IMPORTANT: Your previous response was only {word_count} words. "
            f"The target is {budget_total} words for a {duration_s}-second short. "
            f"You MUST produce at least {min_words} words of narration. "
            f"Expand the body with more detail, context, or reflection."
        )
        try:
            raw2 = _call_llm(cfg, system_prompt, expand_prompt)
            llm2 = _parse_json_response(raw2)
            result2 = _merge_llm_result(llm2, inp.format_type, fallback)
            word_count2 = _count_narration_words(result2)
            if word_count2 > word_count:
                logger.info("Re-prompt improved word count: %d -> %d", word_count, word_count2)
                result = result2
            else:
                logger.warning("Re-prompt did not improve word count (%d). Keeping original.", word_count2)
        except Exception as exc:
            logger.warning("Re-prompt failed: %s. Keeping original.", exc)

    return result


def _merge_llm_result(
    llm: dict[str, Any],
    format_type: str,
    fallback: dict[str, Any],
) -> dict[str, Any]:
    """Merge LLM JSON output into the template fallback, sanitizing markdown."""
    hook = _sanitize_text(llm.get("hook_text", "")) or fallback["hook_text"]
    body = _sanitize_text(_assemble_body_from_llm(format_type, llm)) or fallback["body_text"]
    # Safety net: ensure verse_of_day never leaves {reflection} placeholder in manifest
    if format_type == "verse_of_day" and "{reflection}" in body:
        body = body.replace("{reflection}", (llm.get("reflection") or "").strip())
    closing = _sanitize_text(llm.get("closing_text", "")) or fallback["closing_text"]
    visuals = llm.get("visual_prompts") or fallback["visual_prompts"]
    tone = llm.get("emotional_tone") or fallback["emotional_tone"]

    return {
        "hook_text": hook,
        "body_text": body,
        "closing_text": closing,
        "cta_text": fallback["cta_text"],
        "visual_prompts": visuals if isinstance(visuals, list) else fallback["visual_prompts"],
        "emotional_tone": tone,
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_short(
    inp: ShortsInput,
    cfg: ShortsConfig,
    *,
    use_llm: bool = True,
    duration_override_s: int | None = None,
) -> ShortsScript:
    """Generate a single ShortsScript from a ShortsInput.

    When *use_llm* is True and cfg.llm_provider != "none", Phase 2 runs.
    Otherwise only the deterministic template is used.
    """
    # Effective duration: allow an override (e.g. for 45–60s regen) while keeping cfg default for normal runs.
    duration_s = duration_override_s or cfg.duration_target_s

    template_result = _phase1_template(inp, cfg, duration_s)

    if use_llm and cfg.llm_provider != "none":
        result = _phase2_llm(inp, cfg, fallback=template_result, duration_s=duration_s)
    else:
        result = template_result

    return build_shorts_script(
        short_id=inp.input_id,
        format_type=inp.format_type,
        source_ref=inp.source_ref,
        hook_text=result["hook_text"],
        body_text=result["body_text"],
        closing_text=result["closing_text"],
        cta_text=result["cta_text"],
        visual_prompts_raw=result["visual_prompts"],
        duration_target_s=duration_s,
        emotional_tone=result["emotional_tone"],
        metadata={
            "segment_id": inp.segment_id,
            "title": inp.title,
            "llm_provider": cfg.llm_provider if use_llm else "none",
            "llm_model": cfg.llm_model if use_llm and cfg.llm_provider != "none" else None,
        },
        max_segment_duration_s=getattr(cfg, "max_segment_duration_s", 6.0),
    )
