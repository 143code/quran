# Project Details — Bible Long Video Generation System

## Objective: what we want to achieve

Build a **fully automated, agent-driven Python pipeline** that converts structured scripture text (chapters and verses) into **high-quality, polished audio-visual videos**.

The system will:
- **Segment** the text into coherent, chronological units (“scenes”).
- Use **cloud-based AI** to generate professional **voiceovers** and **contextual visuals**.
- **Assemble** everything into a final, synchronized **MP4** with high production value and cost-efficiency.

## High-level architecture: how we will achieve it

The project is intentionally decomposed into three modules so the workflow is modular, scalable, and easy to debug.

### Module 1 — Intelligent Text Segmentation & Orchestration (current focus)

**Goal**
- Read a raw text file (starting with Genesis Chapter 1) and break it into logical segments.
- Produce structured JSON containing discrete **scenes/segments**.

**How**
- Parse and clean the document in Python.
- (Planned) Integrate an **AI agent framework** (LangChain, AutoGen, smolagents, etc.).
- (Planned) An LLM interprets the text and outputs JSON where each scene includes:
  - Text to be spoken (narration)
  - A description of the visual needed (prompt intent)
  - Stable identifiers and metadata so Modules 2/3 can run deterministically

**Tools**
- Python
- Cloud LLM (e.g., Gemini 1.5 Pro / GPT-4o) for high-level reasoning (later)

**Repo status**
- Implemented: deterministic Genesis 1 segmentation into days + validation + JSON output at `output/segments.json`.
- Next evolution: extend the JSON contract to include “spoken text” + “visual description/prompt” fields per scene.

### Module 2 — Cloud AI Asset Generation (planned)

**Goal**
- Convert Module 1’s JSON into audio and visual assets.

**How**
- **Audio pipeline**: iterate scenes → send narration text to a high-quality **TTS API** → store audio clips.
- **Visual pipeline**: create a contextual **visual prompt** per scene → send to an **image/video generation API** → store assets.

**Tools**
- ElevenLabs or OpenAI TTS (voice)
- Midjourney / DALL·E 3 / Google Imagen (visuals)

**Constraint**
- **No local generation models** (keeps hardware requirements low; cloud-first architecture).

### Module 3 — Video Assembly & Rendering (planned)

**Goal**
- Combine audio and visuals into a final synchronized MP4.

**How**
- Compute exact audio durations per scene.
- Display the scene’s visual for the exact duration of the audio.
- Add basic transitions, optional background music, and subtitles.

**Tools**
- Python + MoviePy and/or FFmpeg wrappers

## Budget & quality strategy

To keep quality high without overspending:
- **Logic & segmentation**: use cost-effective but capable cloud LLMs for “understanding + structuring”.
- **Asset generation**: allocate most budget to TTS + visuals (audio quality is the #1 factor for perceived professionalism).

## Summary of strategy & improvements

- **Clarity**: move to an agentic, **JSON-driven workflow** so Modules 2/3 can be automated reliably.
- **Efficiency**: keep strict module boundaries; perfect Module 1 before investing in rendering.
- **Quality control**: use an agent/LLM to produce **contextually accurate** visual prompts (avoid generic imagery).

## Original high-level plan (verbatim)

### Project Objective: What We Want to Achieve

To build a fully automated, agent-driven Python pipeline that converts structured text (chapters and verses) into high-quality, polished audio-visual videos. The system will intelligently segment the text, use cloud-based AI models to generate professional voiceovers and relevant visuals, and stitch them together into a final video file, balancing cost-efficiency with high production value.

---

### High-Level Architecture: How We Will Achieve It

The project is divided into three distinct modules to keep the workflow modular, scalable, and easy to debug.

#### Module 1: Intelligent Text Segmentation & Orchestration (Focus Area)

- Goal: Read the raw text file (Chapter 1) and break it down into logical, chronological segments (e.g., Verse + Detailed Explanation).
- How:
  - Use Python to parse the document.
  - Integrate an AI Agent framework (like LangChain, AutoGen, or smolagents).
  - The Agent analyzes the text and outputs a structured JSON file containing discrete "scenes." Each scene will include the text to be spoken and a description of the visual needed.
- Tools: Python, Cloud LLM (e.g., Gemini 1.5 Pro or GPT-4o) for high-level reasoning.

#### Module 2: Cloud AI Asset Generation

- Goal: Convert the segmented text into audio and visual assets.
- How:
  - Audio Pipeline: Python iterates through the JSON segments, sending the text to a high-quality, cloud-based Text-to-Speech (TTS) API.
  - Visual Pipeline: The AI Agent generates a "prompt" based on the segment's context and sends it to a cloud-based Image or Video Generation API.
- Tools: ElevenLabs or OpenAI TTS (for voice); Midjourney, DALL-E 3, or Google Imagen (for visuals).
- Constraint: No local generation models are used to keep hardware requirements low.

#### Module 3: Video Assembly & Rendering

- Goal: Combine the generated audio and visuals into a final, synchronized MP4 file.
- How:
  - Use Python scripts to calculate the exact duration of each audio clip.
  - Display the corresponding visual for the exact duration of the audio.
  - Add basic transitions, background music (optional), and subtitles.
- Tools: Python libraries such as `MoviePy` or wrappers for `FFmpeg`.

---

### Budget & Quality Strategy

To maintain a minimum standard of high quality without overspending:

- Logic & Segmentation: Use cost-effective but highly capable cloud LLMs for the heavy lifting of reading and segmenting.
- Asset Generation: Allocate the majority of the budget to the TTS and Image generation APIs. High-quality audio is the most critical factor in preventing the video from feeling like a "stupid script."

---

### Summary of Project Strategy & Improvements

- Clarity: Shifted from a manual, scattered segmentation approach to an Agentic, JSON-driven workflow. This ensures the data passed to the audio/video generators is perfectly structured.
- Efficiency: Decoupled the project into three distinct modules. This allows you to test and perfect Module 1 (Segmentation) in Cursor without worrying about video rendering yet.
- Quality Control: By using an AI Agent to interpret the verses and write the visual prompts, the resulting imagery will be deeply contextual and accurate to the detailed explanations, rather than generic.

