"""AI review agent for generated shorts.

Analyzes script, visuals, and audio metadata using Gemini multimodal.
Scores across multiple dimensions, predicts engagement metrics,
and generates actionable improvement suggestions.
Supports an iterative improvement loop with user permission gates.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import ShortsConfig
from .video_utils import get_latest_video_path

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data contracts
# ---------------------------------------------------------------------------

@dataclass
class ReviewScoreCard:
    hook_strength: int = 0
    narration_flow: int = 0
    visual_relevance: int = 0
    visual_quality: int = 0
    caption_readability: int = 0
    audio_pacing: int = 0
    cta_effectiveness: int = 0
    emotional_impact: int = 0
    loop_design: int = 0
    overall: int = 0


@dataclass
class EngagementPrediction:
    estimated_retention_pct: int = 0
    shareability_score: int = 0
    hook_stop_scroll: int = 0
    replay_likelihood: int = 0


@dataclass
class ReviewResult:
    short_id: str
    iteration: int
    scores: ReviewScoreCard
    engagement: EngagementPrediction
    issues: list[str] = field(default_factory=list)
    suggestions: list[dict[str, Any]] = field(default_factory=list)
    approved: bool = False
    raw_response: str = ""
    diagnostics: dict[str, Any] = field(default_factory=dict)


def _compute_diagnostics(
    *,
    short_data: dict[str, Any],
    assets_meta: dict[str, Any] | None,
    image_paths: list[str],
) -> dict[str, Any]:
    """Compute simple, deterministic diagnostics about durations and visual coverage."""
    if assets_meta is None:
        assets_meta = {}

    audio_duration_s = assets_meta.get("audio_duration_s")
    try:
        audio_duration = float(audio_duration_s) if audio_duration_s is not None else 0.0
    except (TypeError, ValueError):
        audio_duration = 0.0

    visual_durations = assets_meta.get("visual_durations_s") or []
    if not isinstance(visual_durations, list):
        visual_durations = []

    # Fallback: if we have images but no durations, assume 6s per image.
    if not visual_durations and image_paths:
        visual_durations = [6.0] * len(image_paths)

    visual_coverage_s = float(sum(float(d) for d in visual_durations if isinstance(d, (int, float))))
    visual_coverage_pct = (
        (visual_coverage_s / audio_duration * 100.0) if audio_duration > 0 and visual_coverage_s > 0 else 0.0
    )

    captions = short_data.get("caption_segments") or []
    last_caption_end = 0.0
    if captions:
        try:
            last_caption_end = float(captions[-1].get("end_s") or 0.0)
        except (TypeError, ValueError):
            last_caption_end = 0.0
    caption_coverage_pct = (
        (last_caption_end / audio_duration * 100.0) if audio_duration > 0 and last_caption_end > 0 else 0.0
    )

    planned_visuals = len(short_data.get("visual_prompts") or [])
    realized_visuals = len(image_paths)
    missing_visuals = max(planned_visuals - realized_visuals, 0)

    critical_visual_shortfall = False
    if audio_duration > 0:
        if visual_coverage_pct and visual_coverage_pct < 70.0:
            critical_visual_shortfall = True
        if realized_visuals == 1 and audio_duration > 20.0:
            critical_visual_shortfall = True

    diagnostics = {
        "audio_duration_s": audio_duration,
        "image_count": realized_visuals,
        "planned_visuals": planned_visuals,
        "visual_coverage_s": visual_coverage_s,
        "visual_coverage_pct": visual_coverage_pct,
        "missing_visuals": missing_visuals,
        "caption_coverage_pct": caption_coverage_pct,
        "critical_visual_shortfall": critical_visual_shortfall,
    }
    return diagnostics


# ---------------------------------------------------------------------------
# Review prompt
# ---------------------------------------------------------------------------

REVIEW_SYSTEM_PROMPT = """\
You are an expert YouTube Shorts content strategist and video quality reviewer.
You analyze Quran-themed short-form videos and provide precise, actionable feedback.

You are watching the ACTUAL RENDERED VIDEO. Pay close attention to:
- What you SEE on screen: captions, text artifacts (stray *, **, _, # characters),
  image quality, transitions, visual pacing, whether static images feel lifeless
- What you HEAR: narration clarity, audio pacing, presence or absence of background
  music, whether the duration feels right for the content
- Caption rendering: are captions clean and readable? Do they break at natural phrases
  or at awkward mid-word/mid-phrase points? Any formatting artifacts visible on screen?
- Motion: do the images just sit static, or is there subtle zoom/pan (Ken Burns)?
  Static images held for 10+ seconds feel lifeless and should be flagged.
- Background music: professional shorts almost always have subtle background music.
  If the video has ONLY narration with no music, flag this.

You understand viral short-form content patterns:
- The 3-second hook rule: the opening must stop the scroll instantly
- 30-60 second sweet spot: completion rate is the #1 algorithm signal
- Infinite loop design: the closing should connect back to the hook
- Visual pacing: change the visual every 2-3 seconds to maintain attention
- Dynamic captions: clean, readable, no artifacts
- Emotional resonance: awe, curiosity, surprise, or inspiration

CRITICAL scoring rules:
- If the video duration is less than 75% of the target duration, audio_pacing
  MUST be scored 4 or below. This is a fundamental content shortfall.
- If captions contain literal markdown characters (*, **, _) visible on screen,
  caption_readability MUST be scored 5 or below.
- If there is no background music at all, emotional_impact should be penalized
  by at least 2 points.
- If images are completely static (no zoom/pan) for more than 5 seconds,
  visual_quality should be penalized by at least 1 point.
- If the effective visuals or motion stop well before the narration/audio ends
  (for example, a long static frame or black screen while audio continues),
  you MUST treat this as a critical pacing and visual issue: penalize
  visual_quality, visual_relevance, and audio_pacing by at least 2 points and
  explicitly mention this problem in the issues list.

Scoring calibration:
- 9-10: Exceptional, ready to go viral
- 8: Publish-ready, meets professional standards
- 5-7: Needs improvement in specific areas
- 1-4: Fundamental issues, requires significant rework

You ALWAYS reply with valid JSON only. No markdown fences, no commentary.
"""


def _build_review_user_prompt(
    *,
    short_data: dict[str, Any],
    audio_duration_s: float | None,
    image_count: int,
    has_video: bool = False,
    diagnostics: dict[str, Any] | None = None,
) -> str:
    diagnostics = diagnostics or {}
    narration = short_data.get("narration_text", "")
    word_count = len(narration.split())
    target_dur = short_data.get("duration_target_s", 45)
    wps = word_count / audio_duration_s if audio_duration_s and audio_duration_s > 0 else 0
    captions = short_data.get("caption_segments", [])
    visual_prompts = short_data.get("visual_prompts", [])

    duration_pct = (audio_duration_s / target_dur * 100) if audio_duration_s and target_dur else 0
    duration_warning = ""
    if audio_duration_s and duration_pct < 75:
        duration_warning = (
            f"\n!! CRITICAL: Audio is only {audio_duration_s:.1f}s out of {target_dur}s target "
            f"({duration_pct:.0f}%). This is a major duration shortfall. !!"
        )

    planned_visuals = len(visual_prompts)
    visual_coverage_pct = float(diagnostics.get("visual_coverage_pct") or 0.0)
    caption_coverage_pct = float(diagnostics.get("caption_coverage_pct") or 0.0)
    planned_visuals_diag = int(diagnostics.get("planned_visuals") or planned_visuals)
    image_count_diag = int(diagnostics.get("image_count") or image_count)
    critical_visual_shortfall = bool(diagnostics.get("critical_visual_shortfall"))

    visual_coverage_line = ""
    if visual_coverage_pct:
        visual_coverage_line = (
            f"- Visual coverage estimate: {visual_coverage_pct:.0f}% of audio duration\n"
        )
    caption_coverage_line = ""
    if caption_coverage_pct:
        caption_coverage_line = (
            f"- Caption coverage estimate: {caption_coverage_pct:.0f}% of audio duration\n"
        )

    coverage_warning = ""
    if critical_visual_shortfall and visual_coverage_pct:
        coverage_warning = (
            f"\n!! CRITICAL: Visual coverage is very low relative to audio "
            f"(only {visual_coverage_pct:.0f}%). If this matches what you see, "
            f"treat it as a major pacing and visuals problem. !!"
        )

    media_note = (
        "I am providing the ACTUAL RENDERED MP4 VIDEO for your review. "
        "Watch it carefully — check the audio, visuals, captions, pacing, "
        "transitions, and overall viewer experience as it plays."
        if has_video
        else "I am providing the generated images for visual analysis."
    )

    return f"""\
Review this YouTube Short for a Quran content channel.

SHORT METADATA:
- Format: {short_data.get("format_type", "unknown")}
- Source: {short_data.get("source_ref", "unknown")}
- Target duration: {target_dur}s
- Actual audio duration: {audio_duration_s or "unknown"}s
- Duration fill: {duration_pct:.0f}%{duration_warning}
- Image count: {image_count_diag} (planned: {planned_visuals_diag})
{visual_coverage_line}{caption_coverage_line}{coverage_warning}
- Target emotional tone: {short_data.get("emotional_tone", "inspiration")}
- Word count: {word_count} words at {wps:.1f} words/sec

SCRIPT:
- Hook: "{short_data.get("hook_text", "")}"
- Full narration:
  "{narration}"
- Closing: "{short_data.get("closing_text", "")}"
- CTA: "{short_data.get("cta_text", "")}"

VISUALS:
- {image_count_diag} images generated (out of {planned_visuals_diag} planned)
- Visual prompts: {json.dumps([vp.get("description", "") if isinstance(vp, dict) else str(vp) for vp in visual_prompts], indent=2)}

CAPTIONS:
- {len(captions)} caption segments
- Sample first 3: {json.dumps(captions[:3], indent=2)}

{media_note}

CHECK SPECIFICALLY FOR THESE COMMON ISSUES:
1. Are there any markdown artifacts (*, **, _, #) visible in the captions or narration text?
2. Is the video duration significantly shorter than the target? (below 75% = critical)
3. Are the images completely static or do they have subtle motion (Ken Burns zoom/pan)?
4. Is there background music or only bare narration?
5. Do caption breaks fall at natural phrase boundaries or at awkward mid-sentence points?
6. Are all planned visuals present or are some missing?
7. Does each visual directly relate to the scripture content, or is any image generic/irrelevant?
   For any irrelevant visual, note its 0-based image_index in your suggestion.
8. Does meaningful visual content (changes, motion, or captions) continue for most of the
   audio runtime, or does the video feel like it ends early while audio continues?
9. If visuals or visible motion stop early, describe approximately when that happens and
   how much runtime remains.

IMPORTANT: When suggesting a visual replacement, you MUST include the "image_index" field
(0-based) identifying which specific image should be replaced. This allows the system to
replace the exact image rather than just appending a new one.

Analyze this short and return this EXACT JSON schema:
{{
  "scores": {{
    "hook_strength": <1-10>,
    "narration_flow": <1-10>,
    "visual_relevance": <1-10>,
    "visual_quality": <1-10>,
    "caption_readability": <1-10>,
    "audio_pacing": <1-10>,
    "cta_effectiveness": <1-10>,
    "emotional_impact": <1-10>,
    "loop_design": <1-10>,
    "overall": <1-10>
  }},
  "engagement": {{
    "estimated_retention_pct": <0-100>,
    "shareability_score": <1-10>,
    "hook_stop_scroll": <1-10>,
    "replay_likelihood": <1-10>
  }},
  "issues": [
    "specific issue 1",
    "specific issue 2"
  ],
  "suggestions": [
    {{
      "area": "script_hook|script_body|script_closing|visuals|captions|pacing|cta",
      "action": "specific actionable instruction for improvement",
      "priority": "high|medium|low",
      "revised_content": "the improved text or prompt (if applicable)",
      "image_index": null or 0-based index of the specific image to replace (only for area=visuals)
    }}
  ]
}}
"""


# ---------------------------------------------------------------------------
# Gemini multimodal call
# ---------------------------------------------------------------------------

def _call_gemini_with_video(
    *,
    model: str,
    system: str,
    user_text: str,
    video_path: str | None,
    image_paths: list[str],
    gcp_project: str | None,
) -> str:
    """Call Gemini with text + video (preferred) or images via Vertex AI."""
    from vertexai.generative_models import GenerativeModel, Image, Part  # type: ignore
    import vertexai  # type: ignore

    project = gcp_project or os.getenv("GOOGLE_CLOUD_PROJECT")
    location = os.getenv("VERTEX_LOCATION", "us-central1")
    vertexai.init(project=project, location=location)

    gen_model = GenerativeModel(
        model_name=model,
        system_instruction=[system],
    )

    parts: list[Any] = [user_text]

    if video_path and Path(video_path).exists():
        video_bytes = Path(video_path).read_bytes()
        parts.append(Part.from_data(data=video_bytes, mime_type="video/mp4"))
        logger.info("Sending video (%d KB) to Gemini for review", len(video_bytes) // 1024)
    else:
        for img_path in image_paths:
            p = Path(img_path)
            if p.exists() and p.suffix.lower() == ".png":
                parts.append(Image.load_from_file(str(p)))
        logger.info("No video found; sending %d images to Gemini for review",
                     sum(1 for p in image_paths if Path(p).exists()))

    response = gen_model.generate_content(parts)
    return response.text


def _parse_review_json(raw: str) -> dict[str, Any]:
    cleaned = raw.strip()
    fence = re.search(r"```(?:json)?\s*\n?(.*?)```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1).strip()
    return json.loads(cleaned)


# ---------------------------------------------------------------------------
# Core review function
# ---------------------------------------------------------------------------

def review_short(
    *,
    short_id: str,
    cfg: ShortsConfig,
    manifest_path: Path | None = None,
    iteration: int = 0,
) -> ReviewResult:
    """Review a single short and return scores + suggestions."""
    mpath = manifest_path or (cfg.out_dir / "shorts_manifest.json")
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    short_data = manifest.get("shorts", {}).get(short_id)
    if not short_data:
        raise ValueError(f"Short {short_id!r} not found in manifest")

    assets_dir = cfg.out_dir / "assets"
    meta_path = assets_dir / short_id / "assets_meta.json"
    audio_duration: float | None = None
    image_paths: list[str] = []
    assets_meta: dict[str, Any] | None = None

    if meta_path.exists():
        assets_meta = json.loads(meta_path.read_text(encoding="utf-8"))
        audio_duration = assets_meta.get("audio_duration_s")
        image_paths = [p for p in assets_meta.get("image_paths", []) if Path(p).exists()]

    video_path: str | None = None
    video_file = get_latest_video_path(cfg.out_dir / "videos", short_id)
    if video_file is not None:
        video_path = str(video_file)

    diagnostics = _compute_diagnostics(
        short_data=short_data,
        assets_meta=assets_meta,
        image_paths=image_paths,
    )

    # Log a concise diagnostics summary for operator visibility.
    diag_audio = diagnostics.get("audio_duration_s") or audio_duration or 0.0
    diag_images = diagnostics.get("image_count") or len(image_paths)
    diag_planned = diagnostics.get("planned_visuals") or len(short_data.get("visual_prompts") or [])
    diag_vis_pct = diagnostics.get("visual_coverage_pct") or 0.0
    crit_flag = " (CRITICAL)" if diagnostics.get("critical_visual_shortfall") else ""
    logger.info(
        "Diagnostics: audio=%.1fs, images=%d/%d, visual_coverage≈%.0f%%%s",
        float(diag_audio),
        int(diag_images),
        int(diag_planned),
        float(diag_vis_pct),
        crit_flag,
    )

    user_prompt = _build_review_user_prompt(
        short_data=short_data,
        audio_duration_s=audio_duration,
        image_count=len(image_paths),
        has_video=video_path is not None,
        diagnostics=diagnostics,
    )

    try:
        raw = _call_gemini_with_video(
            model=cfg.llm_model,
            system=REVIEW_SYSTEM_PROMPT,
            user_text=user_prompt,
            video_path=video_path,
            image_paths=image_paths,
            gcp_project=cfg.gcp_project,
        )
        parsed = _parse_review_json(raw)
    except Exception as exc:
        logger.error("Review call failed: %s", exc)
        return ReviewResult(
            short_id=short_id,
            iteration=iteration,
            scores=ReviewScoreCard(),
            engagement=EngagementPrediction(),
            issues=[f"Review failed: {exc!r}"],
            approved=False,
            raw_response="",
        )

    scores_raw = parsed.get("scores", {})
    scores = ReviewScoreCard(**{k: int(v) for k, v in scores_raw.items() if hasattr(ReviewScoreCard, k)})

    engage_raw = parsed.get("engagement", {})
    engagement = EngagementPrediction(**{k: int(v) for k, v in engage_raw.items() if hasattr(EngagementPrediction, k)})

    issues = parsed.get("issues", [])
    suggestions = parsed.get("suggestions", [])

    # Apply deterministic clamping based on diagnostics so severe shortfalls are always reflected.
    visual_coverage_pct = float(diagnostics.get("visual_coverage_pct") or 0.0)
    critical_visual_shortfall = bool(diagnostics.get("critical_visual_shortfall"))
    planned_visuals = int(diagnostics.get("planned_visuals") or len(short_data.get("visual_prompts") or []))
    realized_visuals = int(diagnostics.get("image_count") or len(image_paths))
    missing_visuals = int(diagnostics.get("missing_visuals") or max(planned_visuals - realized_visuals, 0))

    if critical_visual_shortfall or (visual_coverage_pct and visual_coverage_pct < 70.0):
        # Clamp relevant dimensions to avoid overly generous scores.
        scores.visual_quality = min(scores.visual_quality, 6)
        scores.visual_relevance = min(scores.visual_relevance, 6)
        scores.audio_pacing = min(scores.audio_pacing, 6)
        scores.overall = min(scores.overall, 6)

        msg = (
            f"Visual coverage is only {visual_coverage_pct:.0f}% of audio duration; "
            "video likely feels like it ends early or holds a static frame too long."
        )
        if msg not in issues:
            issues.append(msg)

    if missing_visuals > 0:
        msg = (
            f"Only {realized_visuals}/{planned_visuals} planned visuals were generated; "
            "consider regenerating missing images or adjusting prompts."
        )
        if msg not in issues:
            issues.append(msg)

    approved = scores.overall >= cfg.quality_threshold

    result = ReviewResult(
        short_id=short_id,
        iteration=iteration,
        scores=scores,
        engagement=engagement,
        issues=issues,
        suggestions=suggestions,
        approved=approved,
        raw_response=raw,
        diagnostics=diagnostics,
    )

    save_review(short_id=short_id, iteration=iteration, result=result, cfg=cfg)
    return result


# ---------------------------------------------------------------------------
# Review output persistence
# ---------------------------------------------------------------------------

def save_review(
    *,
    short_id: str,
    iteration: int,
    result: ReviewResult,
    cfg: ShortsConfig,
) -> Path:
    reviews_dir = cfg.out_dir / "reviews" / short_id
    reviews_dir.mkdir(parents=True, exist_ok=True)
    path = reviews_dir / f"review_iter_{iteration}.json"

    payload = {
        "short_id": short_id,
        "iteration": iteration,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "approved": result.approved,
        "scores": asdict(result.scores),
        "engagement": asdict(result.engagement),
        "issues": result.issues,
        "suggestions": result.suggestions,
        "diagnostics": result.diagnostics,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Saved review iter %d to %s", iteration, path)
    return path


# ---------------------------------------------------------------------------
# Suggestion-to-action mapper
# ---------------------------------------------------------------------------

def _apply_script_fix(
    *,
    short_id: str,
    area: str,
    revised_content: str,
    cfg: ShortsConfig,
    manifest_path: Path,
) -> None:
    """Patch a script field in the manifest with the reviewer's revised content."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    short_data = manifest["shorts"][short_id]

    field_map = {
        "script_hook": "hook_text",
        "script_body": None,
        "script_closing": "closing_text",
        "cta": "cta_text",
    }
    field_name = field_map.get(area)
    if field_name and revised_content:
        short_data[field_name] = revised_content

    hook = short_data.get("hook_text", "")
    closing = short_data.get("closing_text", "")
    cta = short_data.get("cta_text", "")
    narration = short_data.get("narration_text", "")

    body_start = narration.find(hook) + len(hook) if hook in narration else 0
    body_end = narration.rfind(closing) if closing in narration else len(narration)
    body = narration[body_start:body_end].strip() if body_start < body_end else narration

    if area == "script_body" and revised_content:
        body = revised_content

    short_data["narration_text"] = f"{hook} {body} {closing} {cta}".strip()

    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _apply_visual_fix(
    *,
    short_id: str,
    suggestion: dict[str, Any],
    cfg: ShortsConfig,
) -> None:
    """Regenerate an image with a revised prompt from the reviewer.

    If `image_index` is provided in the suggestion, the specific image at
    that index is replaced. Otherwise a new image is appended.
    """
    revised_prompt = suggestion.get("revised_content", "")
    if not revised_prompt:
        return

    from .asset_gen import _generate_image

    assets_dir = cfg.out_dir / "assets" / short_id
    meta_path = assets_dir / "assets_meta.json"

    image_index = suggestion.get("image_index")

    if image_index is not None and meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        image_paths = meta.get("image_paths", [])

        if 0 <= image_index < len(image_paths):
            target_path = Path(image_paths[image_index])
            backup = target_path.with_suffix(".old.png")
            if target_path.exists():
                target_path.rename(backup)
            try:
                _generate_image(prompt=revised_prompt, out_path=target_path, cfg=cfg)
                logger.info("Replaced image %d: %s", image_index, target_path)
                if backup.exists():
                    backup.unlink()
            except Exception as e:
                logger.error("Visual replace failed for index %d: %s", image_index, e)
                if backup.exists():
                    backup.rename(target_path)
            return

    existing = sorted(assets_dir.glob("img_*.png"))
    idx = len(existing)
    img_path = assets_dir / f"img_{idx}.png"

    try:
        _generate_image(prompt=revised_prompt, out_path=img_path, cfg=cfg)
        logger.info("Generated additional image: %s", img_path)

        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["image_paths"].append(str(img_path))
            meta["visual_durations_s"].append(15.0)
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        logger.error("Visual fix failed: %s", e)


def _apply_caption_fix(
    *,
    short_id: str,
    cfg: ShortsConfig,
    manifest_path: Path,
) -> None:
    """Rebuild caption segments from the (potentially updated) narration."""
    from .output import _estimate_caption_segments

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    short_data = manifest["shorts"][short_id]
    narration = short_data.get("narration_text", "")
    duration = short_data.get("duration_target_s", 45)

    new_captions = _estimate_caption_segments(narration, duration)
    short_data["caption_segments"] = [asdict(c) for c in new_captions]

    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _re_render_short(
    *,
    short_id: str,
    cfg: ShortsConfig,
    manifest_path: Path,
) -> Path | None:
    """Re-render a single short to MP4."""
    from .render import render_short

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    short_data = manifest["shorts"][short_id]

    return render_short(
        short_data=short_data,
        assets_dir=cfg.out_dir / "assets",
        videos_dir=cfg.out_dir / "videos",
        cfg=cfg,
    )


def apply_suggestions(
    *,
    short_id: str,
    suggestions: list[dict[str, Any]],
    cfg: ShortsConfig,
    manifest_path: Path | None = None,
) -> None:
    """Map each suggestion to an automated fix and apply it."""
    mpath = manifest_path or (cfg.out_dir / "shorts_manifest.json")

    sorted_suggestions = sorted(
        suggestions,
        key=lambda s: {"high": 0, "medium": 1, "low": 2}.get(s.get("priority", "low"), 3),
    )

    needs_caption_rebuild = False

    for sug in sorted_suggestions:
        area = sug.get("area", "")
        revised = sug.get("revised_content", "")
        action_desc = sug.get("action", "")
        logger.info("  Applying fix [%s] %s: %s", sug.get("priority", "?"), area, action_desc[:80])

        if area in ("script_hook", "script_body", "script_closing", "cta"):
            _apply_script_fix(
                short_id=short_id,
                area=area,
                revised_content=revised,
                cfg=cfg,
                manifest_path=mpath,
            )
            needs_caption_rebuild = True

        elif area == "visuals":
            _apply_visual_fix(short_id=short_id, suggestion=sug, cfg=cfg)

        elif area == "captions":
            needs_caption_rebuild = True

        elif area == "pacing":
            if revised:
                _apply_script_fix(
                    short_id=short_id,
                    area="script_body",
                    revised_content=revised,
                    cfg=cfg,
                    manifest_path=mpath,
                )
                needs_caption_rebuild = True

    if needs_caption_rebuild:
        _apply_caption_fix(short_id=short_id, cfg=cfg, manifest_path=mpath)

    if any(s.get("area") in ("script_hook", "script_body", "script_closing", "pacing") for s in sorted_suggestions):
        manifest = json.loads(mpath.read_text(encoding="utf-8"))
        narration = manifest["shorts"][short_id].get("narration_text", "")
        audio_path = cfg.out_dir / "assets" / short_id / "audio.wav"
        if audio_path.exists():
            logger.info("  Re-generating TTS audio for updated script...")
            try:
                from .asset_gen import _generate_audio
                _generate_audio(narration_text=narration, out_path=audio_path, cfg=cfg)
            except Exception as e:
                logger.error("  TTS re-generation failed: %s", e)


# ---------------------------------------------------------------------------
# Print helpers
# ---------------------------------------------------------------------------

def print_review_summary(result: ReviewResult) -> None:
    s = result.scores
    e = result.engagement
    # Structured log for JSON log file
    logger.info(
        "Review %s iteration %d: overall=%d/10 %s",
        result.short_id,
        result.iteration,
        s.overall,
        "APPROVED" if result.approved else "NEEDS WORK",
        extra={
            "short_id": result.short_id,
            "iteration": result.iteration,
            "approved": result.approved,
            "scores": asdict(s),
            "engagement": asdict(e),
            "issues": list(result.issues),
            "suggestions": result.suggestions,
        },
    )
    # Pretty console output
    print(f"\n{'='*60}")
    print(f"  REVIEW -- {result.short_id} (iteration {result.iteration})")
    print(f"{'='*60}")
    print(f"  Overall Score:  {s.overall}/10  {'APPROVED' if result.approved else 'NEEDS WORK'}")
    print(f"{'-'*60}")
    print(f"  Hook Strength:      {s.hook_strength}/10")
    print(f"  Narration Flow:     {s.narration_flow}/10")
    print(f"  Visual Relevance:   {s.visual_relevance}/10")
    print(f"  Visual Quality:     {s.visual_quality}/10")
    print(f"  Caption Readability:{s.caption_readability}/10")
    print(f"  Audio Pacing:       {s.audio_pacing}/10")
    print(f"  CTA Effectiveness:  {s.cta_effectiveness}/10")
    print(f"  Emotional Impact:   {s.emotional_impact}/10")
    print(f"  Loop Design:        {s.loop_design}/10")
    print(f"{'-'*60}")
    print(f"  Engagement Predictions:")
    print(f"    Retention:        {e.estimated_retention_pct}%")
    print(f"    Shareability:     {e.shareability_score}/10")
    print(f"    Hook Stop-Scroll: {e.hook_stop_scroll}/10")
    print(f"    Replay:           {e.replay_likelihood}/10")

    if result.issues:
        print(f"{'-'*60}")
        print(f"  Issues:")
        for issue in result.issues:
            print(f"    - {issue}")

    if result.suggestions:
        print(f"{'-'*60}")
        print(f"  Suggestions:")
        for sug in result.suggestions:
            prio = sug.get("priority", "?").upper()
            area = sug.get("area", "?")
            action = sug.get("action", "")
            print(f"    [{prio}] {area}: {action}")

    print(f"{'='*60}\n")


def ask_user_permission(next_iteration: int) -> bool:
    """Prompt the user for permission to run the next improvement iteration."""
    try:
        answer = input(
            f"Score below threshold. Run improvement iteration {next_iteration}? [y/N]: "
        ).strip().lower()
        return answer in ("y", "yes")
    except (EOFError, KeyboardInterrupt):
        return False


# ---------------------------------------------------------------------------
# Iteration loop
# ---------------------------------------------------------------------------

def review_and_improve_loop(
    *,
    short_id: str,
    cfg: ShortsConfig,
    manifest_path: Path | None = None,
) -> ReviewResult:
    """Review -> suggest -> fix -> re-render loop with user permission gates."""
    mpath = manifest_path or (cfg.out_dir / "shorts_manifest.json")
    max_iter = cfg.max_review_iterations

    result: ReviewResult | None = None

    for iteration in range(max_iter):
        logger.info("=== Review iteration %d for %s ===", iteration, short_id)
        result = review_short(
            short_id=short_id,
            cfg=cfg,
            manifest_path=mpath,
            iteration=iteration,
        )

        print_review_summary(result)

        if result.approved:
            logger.info("Short %s approved at iteration %d (score: %d/10)",
                        short_id, iteration, result.scores.overall)
            _save_final_review(short_id=short_id, result=result, cfg=cfg)
            return result

        if not result.suggestions:
            logger.info("No actionable suggestions. Shipping current version.")
            _save_final_review(short_id=short_id, result=result, cfg=cfg)
            return result

        if not ask_user_permission(iteration + 1):
            logger.info("User declined iteration %d. Shipping current version.", iteration + 1)
            _save_final_review(short_id=short_id, result=result, cfg=cfg)
            return result

        logger.info("Applying %d suggestions...", len(result.suggestions))
        apply_suggestions(
            short_id=short_id,
            suggestions=result.suggestions,
            cfg=cfg,
            manifest_path=mpath,
        )

        logger.info("Re-rendering video...")
        try:
            _re_render_short(short_id=short_id, cfg=cfg, manifest_path=mpath)
        except Exception:
            logger.exception("Re-render failed")

    if result:
        logger.info("Max iterations (%d) reached for %s", max_iter, short_id)
        _save_final_review(short_id=short_id, result=result, cfg=cfg)
        return result

    return ReviewResult(short_id=short_id, iteration=0, scores=ReviewScoreCard(),
                        engagement=EngagementPrediction(), approved=False)


def _save_final_review(
    *,
    short_id: str,
    result: ReviewResult,
    cfg: ShortsConfig,
) -> None:
    reviews_dir = cfg.out_dir / "reviews" / short_id
    reviews_dir.mkdir(parents=True, exist_ok=True)
    path = reviews_dir / "review_final.json"
    payload = {
        "short_id": short_id,
        "final_iteration": result.iteration,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "approved": result.approved,
        "scores": asdict(result.scores),
        "engagement": asdict(result.engagement),
        "issues": result.issues,
        "suggestions": result.suggestions,
        "diagnostics": result.diagnostics,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("Saved final review to %s", path)


# ---------------------------------------------------------------------------
# Batch review entry point
# ---------------------------------------------------------------------------

def run_review(
    *,
    cfg: ShortsConfig,
    manifest_path: Path | None = None,
    short_ids: set[str] | None = None,
    auto_improve: bool = False,
) -> list[ReviewResult]:
    """Review all (or selected) shorts. With auto_improve, runs the full loop."""
    mpath = manifest_path or (cfg.out_dir / "shorts_manifest.json")
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    shorts = manifest.get("shorts", {})

    if short_ids:
        shorts = {k: v for k, v in shorts.items() if k in short_ids}

    results: list[ReviewResult] = []
    for i, sid in enumerate(shorts, 1):
        logger.info("[%d/%d] Reviewing %s", i, len(shorts), sid)

        if auto_improve:
            result = review_and_improve_loop(
                short_id=sid,
                cfg=cfg,
                manifest_path=mpath,
            )
        else:
            result = review_short(
                short_id=sid,
                cfg=cfg,
                manifest_path=mpath,
            )
            print_review_summary(result)

        results.append(result)

    approved = sum(1 for r in results if r.approved)
    logger.info("Review complete: %d/%d approved", approved, len(results))
    return results
