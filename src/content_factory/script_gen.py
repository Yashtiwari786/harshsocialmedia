"""Original short-form script generator (35-60s) with EN / HI / Hinglish support.

Features:
- 3 hook options per script (user can select one).
- Optional "Add my take" commentary woven into the narration.
- Template rotation across runs so videos don't feel repetitive.
- Hinglish -> Devanagari conversion + custom pronunciation dictionary for Piper TTS.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from content_factory.models import Language, ResearchReport, ScriptScene, VideoScript
from content_factory.ollama_client import OllamaClient

SCRIPT_TEMPLATES = (
    "dark-kinetic-a",
    "breaking-grid-b",
    "split-fact-c",
    "minimal-editorial-d",
)

SCRIPT_SYSTEM_PROMPT = """You are a senior short-form video scriptwriter for YouTube Shorts, Instagram Reels, and Facebook Reels.
Write punchy, original, conversational scripts lasting 35 to 60 seconds (about 95-145 spoken words).
NEVER fabricate facts. Only state facts supported by the provided research summary and verified facts.
Do not use stage directions like [Music] or emojis inside narration text.
Respond ONLY with valid JSON."""


def choose_template(seed_index: int) -> str:
    return SCRIPT_TEMPLATES[seed_index % len(SCRIPT_TEMPLATES)]


def load_pronunciation_dict(dict_path: str | Path) -> dict[str, dict[str, str]]:
    path = Path(dict_path)
    if not path.exists():
        return {"hinglish_to_devanagari": {}, "phonetic_overrides": {}}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {
        "hinglish_to_devanagari": {k.lower(): v for k, v in raw.get("hinglish_to_devanagari", {}).items()},
        "phonetic_overrides": raw.get("phonetic_overrides", {}),
    }


def prepare_tts_text(text: str, language: Language, dict_path: str | Path | None = None) -> str:
    """Convert Hinglish words to Devanagari (for Hindi Piper voice) and apply phonetic overrides."""
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not dict_path:
        return cleaned

    pdict = load_pronunciation_dict(dict_path)
    h2d = pdict.get("hinglish_to_devanagari", {})
    overrides = pdict.get("phonetic_overrides", {})

    tokens = re.findall(r"[A-Za-z0-9\u0900-\u097f']+|[^A-Za-z0-9\u0900-\u097f']+", cleaned)
    out: list[str] = []
    for tok in tokens:
        if tok in overrides:
            out.append(overrides[tok])
        elif language == Language.HINGLISH and tok.lower() in h2d:
            out.append(h2d[tok.lower()])
        else:
            out.append(tok)
    return "".join(out)


def _language_instructions(language: Language) -> str:
    if language == Language.HI:
        return "Write the narration, hooks, titles, and engagement question in natural conversational Hindi using Devanagari script."
    if language == Language.HINGLISH:
        return (
            "Write in natural Indian Hinglish (mix of everyday Hindi written in Latin script and simple English tech/news words, "
            "like Indian YouTube Shorts creators). Keep it crisp and easy to speak aloud."
        )
    return "Write in crisp, natural, global English suitable for a fast-paced vertical short."


def estimate_duration_seconds(word_count: int, language: Language) -> float:
    wpm = 148.0 if language == Language.EN else 135.0
    return round(max(1.0, (word_count / wpm) * 60.0), 1)


def generate_script(
    report: ResearchReport,
    client: OllamaClient,
    model_name: str,
    language: Language = Language.EN,
    tone: str = "engaging, clear, factual, fast-paced",
    target_duration_sec: int = 48,
    template_id: str = "dark-kinetic-a",
    user_take: str = "",
    pronunciation_dict_path: str | Path | None = None,
) -> VideoScript:
    """Generate a structured 35-60s VideoScript with 3 hooks and scene visual prompts."""
    facts_text = "\n".join(
        f"- {f.claim} (source: {f.source_urls[0]})" for f in report.verified_facts if f.source_urls
    ) or f"- {report.summary}"

    take_instruction = (
        f"\nIncorporate this creator viewpoint naturally into the conclusion or twist: \"{user_take.strip()}\""
        if user_take.strip()
        else ""
    )

    target_words = max(55, int(round((target_duration_sec / 60.0) * (148.0 if language == Language.EN else 135.0))))
    prompt = f"""Create an original {target_duration_sec}-second vertical video script (~{target_words} spoken words total, spread across 5 crisp scenes of 14-18 words each).

Topic: {report.topic_title}
Summary: {report.summary}
Tone: {tone}
Language rule: {_language_instructions(language)}
Verified facts (use ONLY these facts):
{facts_text}{take_instruction}

Every script must have EXACTLY 5 scenes:
1. Scene 1 (hook): bold opening hook
2. Scene 2 (context): what happened and why it matters
3. Scene 3 (fact): key verified fact or detail
4. Scene 4 (impact): broader takeaway or why viewers care
5. Scene 5 (cta): short conclusion + engagement question

Return JSON with this exact schema:
{{
  "title": "Compelling YouTube Shorts title under 75 characters",
  "hook_options": ["Hook 1 (curiosity)", "Hook 2 (bold fact)", "Hook 3 (question)"],
  "scenes": [
    {{
      "index": 1,
      "label": "hook",
      "narration": "Exact spoken words for this scene",
      "visual_prompt": "Short concrete visual description for vertical background",
      "on_screen_text": "2-5 punchy words"
    }}
  ],
  "engagement_question": "One short question inviting comments",
  "description": "2-line SEO description mentioning verified facts",
  "hashtags": ["#shorts", "#trending"]
}}"""

    data = client.generate_json(prompt=prompt, system=SCRIPT_SYSTEM_PROMPT, model=model_name, temperature=0.5)

    # If a small local model returned too few words/scenes (common with sparse RSS snippets),
    # run one focused expansion pass so the video consistently hits the target ~30s length.
    draft_words = sum(
        len(str(sc.get("narration", "")).split())
        for sc in data.get("scenes", [])
        if isinstance(sc, dict)
    )
    if len(data.get("scenes", [])) < 4 or draft_words < max(50, int(target_words * 0.72)):
        expand_prompt = f"""The previous draft was too short ({draft_words} words, {len(data.get('scenes', []))} scenes).
Rewrite it into EXACTLY 5 engaging scenes totaling {target_words} to {target_words + 15} spoken words (~{target_duration_sec} seconds).
Topic: {report.topic_title}
Summary: {report.summary}
Verified facts:
{facts_text}
Do NOT invent fake numbers, scores, or dates. Instead, add clear context, why viewers in India care, and a crisp concluding question.
Language rule: {_language_instructions(language)}
Return ONLY the same JSON schema with 5 scenes (hook, context, fact, impact, cta)."""
        expanded = client.generate_json(prompt=expand_prompt, system=SCRIPT_SYSTEM_PROMPT, model=model_name, temperature=0.55)
        exp_words = sum(
            len(str(sc.get("narration", "")).split())
            for sc in expanded.get("scenes", [])
            if isinstance(sc, dict)
        )
        if exp_words > draft_words:
            data = expanded

    raw_hooks = [str(h).strip() for h in data.get("hook_options", []) if str(h).strip()]
    hook_options = raw_hooks[:3]

    scenes: list[ScriptScene] = []
    for idx, sc in enumerate(data.get("scenes", []), start=1):
        if not isinstance(sc, dict):
            continue
        narration = str(sc.get("narration", "")).strip()
        if not narration:
            continue
        wc = len(narration.split())
        scenes.append(
            ScriptScene(
                index=idx,
                label=str(sc.get("label", "story")).strip(),
                narration=narration,
                visual_prompt=str(sc.get("visual_prompt", report.topic_title)).strip(),
                on_screen_text=str(sc.get("on_screen_text", "")).strip()[:48],
                estimated_duration_sec=max(3.5, estimate_duration_seconds(wc, language)),
            )
        )

    if not scenes:
        raise ValueError("Ollama returned a script with zero narration scenes.")

    if not hook_options:
        hook_options = [scenes[0].narration]

    engagement_q = str(data.get("engagement_question", "")).strip()
    full_narration = " ".join(sc.narration for sc in scenes)
    if engagement_q and engagement_q.lower() not in full_narration.lower():
        full_narration = f"{full_narration} {engagement_q}"

    word_count = len(full_narration.split())
    est_dur = estimate_duration_seconds(word_count, language)
    tts_text = prepare_tts_text(full_narration, language=language, dict_path=pronunciation_dict_path)

    hashtags = [
        h if str(h).startswith("#") else f"#{str(h).lstrip('#')}"
        for h in data.get("hashtags", ["#shorts", "#reels", "#trending"])
        if str(h).strip()
    ]

    return VideoScript(
        topic_id=report.topic_id,
        title=str(data.get("title", report.topic_title)).strip()[:100],
        language=language,
        template_id=template_id,
        hook_options=hook_options,
        selected_hook_index=0,
        scenes=scenes,
        full_narration=full_narration,
        tts_narration=tts_text,
        user_take=user_take.strip(),
        engagement_question=engagement_q,
        description=str(data.get("description", report.summary)).strip(),
        hashtags=hashtags[:10],
        estimated_duration_sec=est_dur,
        word_count=word_count,
        citations=[c.url for c in report.citations],
        model_used=model_name,
    )
