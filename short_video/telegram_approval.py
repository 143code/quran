"""Telegram approval gates: visual plan (3 options + custom) and first-image selection (2-3 options + back)."""

from __future__ import annotations

import json
import logging
import re
import shutil
from pathlib import Path
from typing import Any

from .config import ShortsConfig

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# LLM helpers (mirror script_gen for same provider/model)
# ---------------------------------------------------------------------------

def _call_llm(cfg: ShortsConfig, system: str, user: str) -> str:
    if cfg.llm_provider == "gemini":
        return _call_gemini(cfg.llm_model, system, user, cfg.gcp_project)
    if cfg.llm_provider == "openai":
        return _call_openai(cfg.llm_model, system, user)
    raise ValueError(f"Unknown LLM provider: {cfg.llm_provider}")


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
    gen_model = GenerativeModel(model_name=model, system_instruction=[system])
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


def _parse_json_response(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*\n?(.*?)```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    return json.loads(cleaned)


# ---------------------------------------------------------------------------
# Plan text and options
# ---------------------------------------------------------------------------

def build_plan_text(short_data: dict[str, Any]) -> str:
    """Build high-level visual plan message: scenes, first image idea, full script."""
    lines = [
        "=== VISUAL PLAN ===",
        "",
        "Source: " + (short_data.get("source_ref") or ""),
        "",
        "--- High-level scenes ---",
    ]
    prompts = short_data.get("visual_prompts") or []
    for i, vp in enumerate(prompts):
        desc = (vp.get("description") if isinstance(vp, dict) else str(vp)) or ""
        summary = desc[:120] + "..." if len(desc) > 120 else desc
        lines.append(f"  {i + 1}. {summary}")
    lines.append("")
    lines.append("--- First image idea ---")
    if prompts:
        first = prompts[0]
        first_desc = (first.get("description") if isinstance(first, dict) else str(first)) or ""
        lines.append(first_desc[:400] + ("..." if len(first_desc) > 400 else ""))
    lines.append("")
    lines.append("--- Full audio script ---")
    lines.append((short_data.get("hook_text") or "").strip())
    lines.append("")
    lines.append((short_data.get("narration_text") or short_data.get("body_text") or "").strip())
    lines.append("")
    lines.append((short_data.get("closing_text") or "").strip())
    cta = (short_data.get("cta_text") or "").strip()
    if cta:
        lines.append("")
        lines.append(cta)
    return "\n".join(lines)


VISUAL_OPTIONS_SYSTEM = (
    "You are a creative director. You output only valid JSON. "
    "Given a short's verse and script, produce exactly 3 distinct visual approaches for the video "
    "(different tone, style, or pacing). Each approach has a short label and a full list of "
    "visual_prompts: objects with 'description' (cinematic scene prompt for AI image gen) and 'duration_s' (6). "
    "Same number of clips per option; same total duration. No markdown, no commentary."
)

VISUAL_OPTIONS_USER_TEMPLATE = """Verse/source: {source_ref}
Script (hook + body + closing): {script}

Return JSON:
{{
  "options": [
    {{ "label": "Option 1: <short title>", "visual_prompts": [ {{ "description": "...", "duration_s": 6 }}, ... ] }},
    {{ "label": "Option 2: <short title>", "visual_prompts": [ ... ] }},
    {{ "label": "Option 3: <short title>", "visual_prompts": [ ... ] }}
  ]
}}
"""


def get_three_visual_options(cfg: ShortsConfig, short_data: dict[str, Any]) -> list[dict[str, Any]]:
    """Call LLM to get 3 distinct visual plan options. Returns list of {label, visual_prompts}."""
    source_ref = short_data.get("source_ref") or ""
    script = "\n".join([
        (short_data.get("hook_text") or "").strip(),
        (short_data.get("narration_text") or short_data.get("body_text") or "").strip(),
        (short_data.get("closing_text") or "").strip(),
    ])
    user = VISUAL_OPTIONS_USER_TEMPLATE.format(source_ref=source_ref, script=script)
    raw = _call_llm(cfg, VISUAL_OPTIONS_SYSTEM, user)
    data = _parse_json_response(raw)
    options = data.get("options") or []
    if len(options) < 3:
        # Fallback: use current visual_prompts as option 1, duplicate for 2 and 3 with slight variation
        current = short_data.get("visual_prompts") or []
        return [
            {"label": "Option 1: Default", "visual_prompts": current},
            {"label": "Option 2: Alternative A", "visual_prompts": current},
            {"label": "Option 3: Alternative B", "visual_prompts": current},
        ]
    return options[:3]


CUSTOM_PLAN_SYSTEM = (
    "You are a creative director. The user will give a custom idea for a short video's visuals. "
    "Output only valid JSON with a single key 'visual_prompts': an array of objects, each with "
    "'description' (cinematic scene prompt for AI image/video generation) and 'duration_s' (6). "
    "Match the number of clips to the original (about 6-8 for a 45s short). No markdown."
)

CUSTOM_PLAN_USER_TEMPLATE = """Verse/source: {source_ref}
Original script: {script}

User's custom idea: {custom_idea}

Return JSON: {{ "visual_prompts": [ {{ "description": "...", "duration_s": 6 }}, ... ] }}
"""


def regenerate_visual_plan_from_custom(
    cfg: ShortsConfig,
    short_data: dict[str, Any],
    user_idea: str,
) -> list[dict[str, Any]]:
    """Regenerate visual_prompts from user's custom idea using Gemini. Returns visual_prompts list."""
    source_ref = short_data.get("source_ref") or ""
    script = (short_data.get("hook_text") or "") + "\n" + (short_data.get("narration_text") or short_data.get("body_text") or "") + "\n" + (short_data.get("closing_text") or "")
    user = CUSTOM_PLAN_USER_TEMPLATE.format(
        source_ref=source_ref,
        script=script.strip(),
        custom_idea=user_idea.strip(),
    )
    raw = _call_llm(cfg, CUSTOM_PLAN_SYSTEM, user)
    data = _parse_json_response(raw)
    prompts = data.get("visual_prompts")
    if not isinstance(prompts, list) or not prompts:
        return short_data.get("visual_prompts") or []
    # Ensure duration_s
    for p in prompts:
        if isinstance(p, dict) and "duration_s" not in p:
            p["duration_s"] = 6
    return prompts


# ---------------------------------------------------------------------------
# Telegram state and polling
# ---------------------------------------------------------------------------

def _poll_reply(
    client: Any,
    chat_id: str | int,
    state_path: Path,
    timeout_s: int,
) -> str | None:
    from long_video.module2.telegram_client import poll_for_feedback
    return poll_for_feedback(
        client=client,
        chat_id=chat_id,
        state_path=state_path,
        timeout_s=timeout_s,
    )


def _normalize_reply(text: str | None) -> str:
    if not text:
        return ""
    return text.strip().upper()


# ---------------------------------------------------------------------------
# Visual plan gate
# ---------------------------------------------------------------------------

def run_visual_plan_gate(
    cfg: ShortsConfig,
    short_id: str,
    short_data: dict[str, Any],
    manifest_path: Path,
    chat_id: str | int,
    state_path: Path,
    client: Any,
) -> dict[str, Any]:
    """
    Send visual plan + 3 options + Custom/Back to Telegram, poll for reply.
    Returns updated short_data (with visual_prompts set from chosen option or custom).
    On BACK we re-send and poll again until we get 1/2/3 or Custom+confirm.
    """
    from long_video.module2.telegram_client import TelegramBotClient

    wait_s = getattr(cfg, "telegram_wait_seconds", 600)
    options = get_three_visual_options(cfg, short_data)
    plan_text = build_plan_text(short_data)

    while True:
        client.send_message(chat_id=chat_id, text=plan_text)
        client.send_message(
            chat_id=chat_id,
            text=(
                "OPTIONS:\n"
                "  1 — " + (options[0].get("label") or "Option 1") + "\n"
                "  2 — " + ((options[1].get("label") or "Option 2") if len(options) > 1 else "Option 2") + "\n"
                "  3 — " + ((options[2].get("label") or "Option 3") if len(options) > 2 else "Option 3") + "\n\n"
                "Reply with: 1, 2, 3, CUSTOM, or BACK.\n"
                "For CUSTOM, send your idea in the next message."
            ),
        )
        reply = _poll_reply(client, chat_id, state_path, timeout_s=wait_s)
        normalized = _normalize_reply(reply)

        if normalized in ("1", "2", "3"):
            idx = int(normalized) - 1
            chosen = options[idx].get("visual_prompts") or short_data.get("visual_prompts") or []
            out = dict(short_data)
            out["visual_prompts"] = chosen
            return out

        if normalized == "BACK":
            logger.info("User chose BACK; re-sending visual plan options.")
            continue

        if normalized == "CUSTOM":
            client.send_message(chat_id=chat_id, text="Send your custom visual idea in one message (e.g. style, mood, first scene).")
            custom_idea_reply = _poll_reply(client, chat_id, state_path, timeout_s=wait_s)
            custom_idea = (custom_idea_reply or "").strip()
            if not custom_idea:
                continue
            custom_prompts = regenerate_visual_plan_from_custom(cfg, short_data, custom_idea)
            out = dict(short_data)
            out["visual_prompts"] = custom_prompts
            client.send_message(
                chat_id=chat_id,
                text="Here's your custom plan (first scene): " + (
                    (custom_prompts[0].get("description") or "")[:200] + "..."
                    if custom_prompts else "—"
                ) + "\n\nReply OK to continue or BACK to choose again.",
            )
            reply2 = _poll_reply(client, chat_id, state_path, timeout_s=wait_s)
            norm2 = _normalize_reply(reply2)
            if norm2 == "BACK":
                continue
            if norm2 in ("OK", "GO", "YES"):
                return out
            continue

        if len(reply or "") > 20 and normalized not in ("OK", "GO", "YES"):
            # Treat as inline custom idea
            custom_prompts = regenerate_visual_plan_from_custom(cfg, short_data, (reply or "").strip())
            out = dict(short_data)
            out["visual_prompts"] = custom_prompts
            client.send_message(
                chat_id=chat_id,
                text="Custom plan applied. Reply OK to continue or BACK to choose again.",
            )
            reply2 = _poll_reply(client, chat_id, state_path, timeout_s=wait_s)
            norm2 = _normalize_reply(reply2)
            if norm2 == "BACK":
                continue
            if norm2 in ("OK", "GO", "YES"):
                return out
            continue

        logger.warning("Unrecognized reply %r; re-sending options.", reply)
        continue


# ---------------------------------------------------------------------------
# First-image selection gate
# ---------------------------------------------------------------------------

def run_first_image_gate(
    cfg: ShortsConfig,
    short_id: str,
    short_dir: Path,
    image_option_paths: list[Path],
    chat_id: str | int,
    state_path: Path,
    client: Any,
) -> int | str:
    """
    Send 2 or 3 first-image options as photos, poll for 1/2/3 or BACK.
    Returns 1, 2, or 3 (chosen index) or "back" if user said BACK.
    """
    wait_s = getattr(cfg, "telegram_wait_seconds", 600)
    for i, path in enumerate(image_option_paths):
        if path.exists():
            client.send_photo(
                chat_id=chat_id,
                photo_path=path,
                caption=f"Option {i + 1}",
            )
    n = len(image_option_paths)
    client.send_message(
        chat_id=chat_id,
        text=f"Reply with 1, 2, or {n} to choose the best visual. Reply BACK to go back to visual plan selection.",
    )
    reply = _poll_reply(client, chat_id, state_path, timeout_s=wait_s)
    normalized = _normalize_reply(reply)
    if normalized == "BACK":
        return "back"
    for k in ("1", "2", "3"):
        if normalized == k and int(k) <= n:
            return int(k)
    # Default to 1 on unrecognized
    return 1


def set_chosen_first_image(short_dir: Path, chosen_index: int, option_paths: list[Path]) -> Path:
    """Copy the chosen option image to img_0.png. Returns path to img_0.png."""
    img_0 = short_dir / "img_0.png"
    idx = max(0, min(chosen_index - 1, len(option_paths) - 1))
    src = option_paths[idx]
    if src.exists():
        shutil.copy2(src, img_0)
    return img_0


# ---------------------------------------------------------------------------
# First-image option prompts (for asset_gen)
# ---------------------------------------------------------------------------

FIRST_IMAGE_OPTIONS_SYSTEM = (
    "You output only valid JSON. Given one cinematic scene description for an AI image generator, "
    "produce exactly 3 alternative one-sentence prompts for the same scene with different mood, "
    "lighting, or composition. Return: {\"prompts\": [\"...\", \"...\", \"...\"]}. No markdown."
)


def get_first_image_option_prompts(cfg: ShortsConfig, short_data: dict[str, Any], count: int = 3) -> list[str]:
    """Return `count` alternative prompts for the first image only (for Telegram first-image gate)."""
    prompts_raw = short_data.get("visual_prompts") or []
    first_desc = ""
    if prompts_raw:
        first = prompts_raw[0]
        first_desc = (first.get("description") if isinstance(first, dict) else str(first)) or ""
    if not first_desc:
        first_desc = "Cinematic 9:16 vertical scene, reverent atmosphere."
    user = f"First scene description:\n{first_desc}\n\nReturn JSON: {{\"prompts\": [\"...\", \"...\", \"...\"]}}"
    try:
        raw = _call_llm(cfg, FIRST_IMAGE_OPTIONS_SYSTEM, user)
        data = _parse_json_response(raw)
        out = data.get("prompts") or []
        if isinstance(out, list) and len(out) >= count:
            return [str(p) for p in out[:count]]
    except Exception as e:
        logger.warning("get_first_image_option_prompts failed: %s; using duplicate prompts", e)
    return [first_desc] * count
