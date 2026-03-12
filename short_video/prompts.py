"""LLM prompt templates for each short format.

Each prompt instructs the LLM to return a JSON object so the output
can be parsed reliably.  The same prompts work with both Gemini and
OpenAI chat-completion APIs (system + user message pattern).
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Shared system prompt (prefixed to every request)
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = (
    "You are an expert Quranic content creator who writes scripts for "
    "high-engagement YouTube Shorts (30-60 seconds). Your tone is reverent, "
    "emotionally resonant, and accessible to a broad audience. "
    "You always reply with valid JSON and nothing else — no markdown fences, "
    "no commentary, no asterisks or markdown formatting in the text fields. "
    "Follow the exact JSON schema requested.\n\n"
    "CRITICAL RULES FOR VISUAL PROMPTS:\n"
    "1. NARRATIVE SYNC: Each visual MUST depict the SPECIFIC SUBJECT or ACTION "
    "being narrated at that moment. If the audio says 'Allah created the heavens', "
    "show a divine presence creating the cosmos. If it says 'Earth was created', "
    "show Earth forming, plants sprouting, animals appearing. Never use generic "
    "scenery when the narration describes a concrete event or subject.\n"
    "2. SUBJECT-FIRST: Every description MUST start with WHAT is shown "
    "(character, event, object) — not camera movement. Avoid generic scenery "
    "(landscapes, architecture, zoom-only shots). Every scene must have "
    "CONCRETE CONTENT that viewers can recognize and connect to the narration.\n"
    "3. QURANIC NARRATIVES: For creation or divine justice content: show divine presence "
    "or creative force, cosmic events (light bursting, waters dividing, "
    "firmament forming), Earth emerging, plants and animals materializing. "
    "Do NOT default to passive nature shots.\n"
    "4. ACTION OVER AMBIANCE: Prefer ACTION within the scene (things forming, "
    "appearing, moving) over passive camera movement. Motion hints should "
    "describe scene dynamics (e.g. 'light bursting outward', 'plants growing "
    "into frame'), not just 'slow pan' or 'zoom in'.\n"
    "5. CINEMATIC STYLE: After specifying subject/action, add camera angle, "
    "lighting, color palette, and atmosphere for AI video generation.\n"
    "6. STYLE: Avoid Renaissance or classical European painting style; prefer "
    "distinct Quranic illustration (e.g. Islamic geometric, reverent modern, "
    "or cinematic) so imagery feels specific to the passage, not generic religious art."
)

# When continuous_visuals is True, append this to the system prompt
CONTINUOUS_VISUAL_ADDENDUM = (
    "\n\nCONTINUOUS VISUAL FLOW (this short uses one starting image; each clip is "
    "animated from the last frame of the previous clip):\n"
    "- Visual prompts form a SINGLE CONTINUOUS SEQUENCE. The last moment of clip N "
    "must visually set up the first moment of clip N+1 (same subject, composition, "
    "or mood, or a natural continuation).\n"
    "- Write each description so that when the FINAL FRAME of that clip is used as "
    "the STARTING IMAGE for the next, the next description makes sense. End each "
    "scene in a state that naturally leads into the next scene's description."
)

# ---------------------------------------------------------------------------
# Visual pacing instructions (shared across all formats)
# ---------------------------------------------------------------------------

_VISUAL_PACING = """\
   SUBJECT-FIRST: Each description must specify (1) WHAT is happening in the scene, \
(2) WHO or WHAT is shown (divine figure, Earth, plants, animals, light, waters), \
(3) the ACTION (creating, forming, dividing, appearing). Only then add camera, lighting, motion.

   Examples for creation content:
   - "God creating the world" → "A divine figure in cosmic void, hands extending light \
into darkness, galaxies and stars forming from nothing, 4K cinematic"
   - "Earth was created" → "Earth emerging from void, lush plants sprouting rapidly, \
animals materializing one by one, dramatic golden light, 9:16 vertical"
   - "Let there be light" → "Explosive burst of light piercing darkness, divine \
presence silhouetted, cosmic scale, volumetric rays"

   Motion hints: prefer scene action (light bursting outward, plants growing into frame, \
waters dividing and receding, Earth rotating into view) over passive camera movement \
(slow zoom, gentle pan — use only when paired with strong subject content).

   Visual pacing for viewer retention:
   - FIRST clip: SCROLL-STOPPING — dramatic, high-contrast, emotionally arresting. \
Show the key subject or event immediately.
   - CLIPS 2-3: BUILD — reveal context, escalate visual scale. Transition from \
intimate to expansive or vice versa.
   - MIDDLE clips: EMOTIONAL PEAK — the most vivid, detailed, awe-inspiring imagery.
   - FINAL clips: RESOLVE — warm, peaceful, uplifting. End on beauty and hope.

   Each description MUST specify:
   - Subject and action (what is shown and what is happening — be specific)
   - Camera angle (close-up / wide shot / aerial / low-angle / over-the-shoulder)
   - Lighting (golden hour / dramatic side-light / soft diffused / volumetric rays)
   - Color palette (warm amber / cool blue / earth tones / celestial golds)
   - Motion hint (scene action preferred: things forming, appearing, moving)
   - Atmosphere (misty / crystalline / dusty / ethereal)
   - Format: 9:16 vertical, 4K ultra-detailed, NO text, NO captions, NO watermarks."""

# ---------------------------------------------------------------------------
# Per-format user prompts
# ---------------------------------------------------------------------------

VERSE_OF_DAY_PROMPT = """\
Write a YouTube Shorts script for a "Verse of the Day" video.

INPUT:
- Verse reference: {source_ref}
- Verse text: {verse_text}
- Target duration: {duration_s} seconds (~{word_budget} words total)
- Emotional tone: {emotional_tone}
- Visual style note: {visual_style}
- Required number of video clips: {n_visual_prompts}

REQUIREMENTS:
1. hook_text: A bold, attention-grabbing opening (1-2 sentences, ~{hook_words} words). \
Do NOT start with "Today we are reading…". Start with a relatable struggle, emotion, or \
provocative statement that connects the verse to a universal human experience.
2. body_text: The COMPLETE paragraph: read the verse dramatically, then add a \
1-sentence reflection on what it means in everyday life (~{body_words} words). \
body_text must be the full narration ready to speak — do NOT include the literal \
string \"{{reflection}}\"; put the reflection sentence directly in body_text.
3. closing_text: A punchy final line (~{closing_words} words) that loops thematically \
back to the hook so viewers replay the Short.
4. reflection: The 1-sentence spiritual reflection used inside body_text.
5. visual_prompts: EXACTLY {n_visual_prompts} objects. Each MUST have "description" \
(a cinematic scene prompt for AI video generation) and "duration_s" (ALWAYS 6). \
Total duration = {n_visual_prompts} x 6 = {total_visual_s} seconds.
   Each description MUST sync with the narration at that moment. Map each clip to \
the corresponding spoken content: if the hook discusses creation, the first clip \
shows creation; if the body describes Earth and life, those clips show Earth forming \
and life appearing.
""" + _VISUAL_PACING + """
6. emotional_tone: One of "awe", "curiosity", "inspiration", "surprise".

Return this JSON schema exactly:
{{
  "hook_text": "...",
  "body_text": "...",
  "closing_text": "...",
  "reflection": "...",
  "visual_prompts": [
    {{"description": "...", "duration_s": 6}},
    ...
  ],
  "emotional_tone": "..."
}}
"""

DID_YOU_KNOW_PROMPT = """\
Write a YouTube Shorts script for a "Did You Know?" Quranic history video.

INPUT:
- Source reference: {source_ref}
- Passage text: {verse_text}
- Target duration: {duration_s} seconds (~{word_budget} words total)
- Emotional tone: {emotional_tone}
- Visual style note: {visual_style}
- Required number of video clips: {n_visual_prompts}

REQUIREMENTS:
1. hook_text: Start with "Did you know…" or a curiosity-gap statement (~{hook_words} words).
2. historical_fact: A specific, fascinating historical or archaeological fact about \
this passage that most people do not know (~{body_words} words split across fact + reframe).
3. reframe_insight: 1-2 sentences explaining how this fact changes how we understand \
the passage.
4. closing_text: A punchy line that loops back to the curiosity (~{closing_words} words).
5. visual_prompts: EXACTLY {n_visual_prompts} objects. Each MUST have "description" \
(a documentary-style cinematic prompt for AI video generation) and "duration_s" (ALWAYS 6). \
Total duration = {n_visual_prompts} x 6 = {total_visual_s} seconds.
   Each description MUST sync with the narration at that moment. When the passage \
describes people or events, show those — not just ruins or artifacts.
""" + _VISUAL_PACING + """
6. emotional_tone: One of "awe", "curiosity", "inspiration", "surprise".

Return this JSON schema exactly:
{{
  "hook_text": "...",
  "historical_fact": "...",
  "reframe_insight": "...",
  "closing_text": "...",
  "visual_prompts": [
    {{"description": "...", "duration_s": 6}}
  ],
  "emotional_tone": "..."
}}
"""

CHARACTER_PROFILE_PROMPT = """\
Write a YouTube Shorts script for a rapid-fire Quranic Character Profile.

INPUT:
- Character name: {character_name}
- Source reference: {source_ref}
- Key passage: {verse_text}
- Target duration: {duration_s} seconds (~{word_budget} words total)
- Emotional tone: {emotional_tone}
- Visual style note: {visual_style}
- Required number of video clips: {n_visual_prompts}

REQUIREMENTS:
1. hook_text: A dramatic 1-sentence introduction to the character (~{hook_words} words). \
Focus on contrast — their greatness vs. their flaw.
2. biggest_flaw: 1-2 sentences on their defining weakness or failure.
3. greatest_triumph: 1-2 sentences on their defining victory or legacy.
4. lesson: 1 sentence — the timeless takeaway.
5. closing_text: Loops back to the hook (~{closing_words} words).
6. visual_prompts: EXACTLY {n_visual_prompts} objects. Each MUST have "description" \
(a dramatic portrait-style cinematic prompt for AI video generation) and "duration_s" \
(ALWAYS 6). Total duration = {n_visual_prompts} x 6 = {total_visual_s} seconds.
   Each description MUST sync with the narration. The figure must be actively doing \
something from the story.
""" + _VISUAL_PACING + """
7. emotional_tone: One of "awe", "curiosity", "inspiration", "surprise".

Return this JSON schema exactly:
{{
  "hook_text": "...",
  "biggest_flaw": "...",
  "greatest_triumph": "...",
  "lesson": "...",
  "closing_text": "...",
  "visual_prompts": [
    {{"description": "...", "duration_s": 6}}
  ],
  "emotional_tone": "..."
}}
"""

MODERN_APPLICATION_PROMPT = """\
Write a YouTube Shorts script for a "Modern Application" video that bridges \
an ancient Quranic teaching to a present-day situation.

INPUT:
- Source reference: {source_ref}
- Teaching/Proverb text: {verse_text}
- Target duration: {duration_s} seconds (~{word_budget} words total)
- Emotional tone: {emotional_tone}
- Visual style note: {visual_style}
- Required number of video clips: {n_visual_prompts}

REQUIREMENTS:
1. hook_text: Open with a modern scenario the viewer will instantly recognise \
(e.g. work stress, relationship tension, money anxiety) (~{hook_words} words).
2. ancient_teaching: Present the verse/proverb in an accessible way (~2 sentences).
3. direct_application: Explain the concrete modern action the viewer can take.
4. closing_text: Loops back to the hook (~{closing_words} words).
5. visual_prompts: EXACTLY {n_visual_prompts} objects. Each MUST have "description" \
(a cinematic prompt blending ancient and modern aesthetics for AI video generation) \
and "duration_s" (ALWAYS 6). Total duration = {n_visual_prompts} x 6 = {total_visual_s} seconds.
   Each description MUST sync with the narration. Show the teaching in action when possible.
""" + _VISUAL_PACING + """
6. emotional_tone: One of "awe", "curiosity", "inspiration", "surprise".

Return this JSON schema exactly:
{{
  "hook_text": "...",
  "ancient_teaching": "...",
  "direct_application": "...",
  "closing_text": "...",
  "visual_prompts": [
    {{"description": "...", "duration_s": 6}}
  ],
  "emotional_tone": "..."
}}
"""

# ---------------------------------------------------------------------------
# Lookup
# ---------------------------------------------------------------------------

FORMAT_PROMPTS: dict[str, str] = {
    "verse_of_day": VERSE_OF_DAY_PROMPT,
    "did_you_know": DID_YOU_KNOW_PROMPT,
    "character_profile": CHARACTER_PROFILE_PROMPT,
    "modern_application": MODERN_APPLICATION_PROMPT,
}


def render_user_prompt(
    *,
    format_type: str,
    source_ref: str,
    verse_text: str,
    duration_s: int,
    word_budget: dict[str, int],
    emotional_tone: str,
    visual_style: str,
    n_visual_prompts: int,
    extra: dict[str, str] | None = None,
    continuous_visuals: bool = False,
) -> str:
    """Fill the format-specific prompt template with concrete values."""
    template = FORMAT_PROMPTS[format_type]
    total_words = sum(word_budget.values())
    values: dict[str, str | int] = {
        "source_ref": source_ref,
        "verse_text": verse_text,
        "duration_s": duration_s,
        "word_budget": total_words,
        "emotional_tone": emotional_tone,
        "visual_style": visual_style,
        "hook_words": word_budget.get("hook", 20),
        "body_words": word_budget.get("body", 80),
        "closing_words": word_budget.get("closing", 15),
        "n_visual_prompts": n_visual_prompts,
        "total_visual_s": n_visual_prompts * 6,
    }
    if extra:
        values.update(extra)
    out = template.format_map({k: str(v) for k, v in values.items()})
    if continuous_visuals:
        out += (
            "\n\nFor continuous flow: describe each scene so the ending frame "
            "naturally leads into the next scene's description."
        )
    # Creation narrative addendum when passage suggests creation content
    creation_keywords = (
        "creation", "created", "create", "day 1", "day 2", "day 3", "day 4",
        "day 5", "day 6", "light", "darkness", "firmament", "waters", "earth",
        "plants", "animals", "heaven", "void", "spirit of god", "let there be",
    )
    combined = f"{verse_text} {source_ref}".lower()
    if any(kw in combined for kw in creation_keywords):
        out += (
            "\n\nCREATION NARRATIVE: This passage is a creation narrative. "
            "Visuals must show: divine/creative presence, cosmic scale, things "
            "being formed or appearing. Avoid static scenery."
        )
    return out
