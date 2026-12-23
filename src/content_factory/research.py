"""Local AI Research Engine backed by Ollama + multi-source RSS citations.

Strictly separates confirmed source-backed facts from unverified claims.
An LLM's own opinion never counts as fact verification.
"""

from __future__ import annotations

from content_factory.models import ResearchReport, SourceEvidence, TopicCandidate, VerifiedFact
from content_factory.ollama_client import OllamaClient

RESEARCH_SYSTEM_PROMPT = """You are a careful, factual news and knowledge researcher.
You must ONLY rely on the provided source evidence.
NEVER invent facts, numbers, dates, or quotes that are not in the provided sources.
Clearly separate confirmed facts (each with source_urls copied exactly from input) from unverified claims.
Respond ONLY with valid JSON."""


def _format_sources(sources: list[SourceEvidence]) -> str:
    lines: list[str] = []
    for idx, src in enumerate(sources, start=1):
        lines.append(
            f"[Source {idx}] {src.source_name}\n"
            f"Title: {src.title}\n"
            f"URL: {src.url}\n"
            f"Published: {src.published_at or 'unknown'}\n"
            f"Snippet: {src.snippet or '(no snippet)'}"
        )
    return "\n\n".join(lines)


def research_topic(
    topic: TopicCandidate,
    client: OllamaClient,
    model_name: str,
) -> ResearchReport:
    """Produce a citation-backed ResearchReport using local Ollama."""
    if not topic.sources:
        raise ValueError(f"Topic '{topic.title}' has no source URLs; refusing to research without evidence.")

    valid_urls = {s.url for s in topic.sources}
    sources_block = _format_sources(topic.sources)
    prompt = f"""Research this topic using ONLY the provided sources:

Topic: {topic.title}
Category: {topic.category}

Sources:
{sources_block}

Return JSON with this exact schema:
{{
  "summary": "2-3 concise factual sentences based strictly on the sources",
  "verified_facts": [
    {{
      "claim": "Specific factual statement supported by the source text",
      "source_urls": ["https://exact-url-from-above"]
    }}
  ],
  "unverified_claims": ["Any speculation or detail not directly confirmed by the snippets"],
  "interesting_angles": ["Angle 1 for a 45s short video", "Angle 2"],
  "outline": ["Hook", "Main story", "Key fact", "Conclusion & question"]
}}"""

    data = client.generate_json(prompt=prompt, system=RESEARCH_SYSTEM_PROMPT, model=model_name, temperature=0.25)

    verified_facts: list[VerifiedFact] = []
    unverified_claims = [str(x).strip() for x in data.get("unverified_claims", []) if str(x).strip()]

    for item in data.get("verified_facts", []):
        if not isinstance(item, dict):
            continue
        claim = str(item.get("claim", "")).strip()
        if not claim:
            continue
        # Only accept source URLs that actually existed in the input evidence.
        cited = [u for u in item.get("source_urls", []) if isinstance(u, str) and u in valid_urls]
        if cited:
            verified_facts.append(VerifiedFact(claim=claim, status="confirmed", source_urls=cited))
        else:
            # Downgrade LLM claims with no real source link to unverified!
            unverified_claims.append(f"{claim} (no matching source URL)")

    return ResearchReport(
        topic_id=topic.id,
        topic_title=topic.title,
        summary=str(data.get("summary", topic.summary or topic.title)).strip(),
        verified_facts=verified_facts,
        unverified_claims=unverified_claims,
        interesting_angles=[str(x).strip() for x in data.get("interesting_angles", []) if str(x).strip()],
        outline=[str(x).strip() for x in data.get("outline", []) if str(x).strip()],
        citations=topic.sources,
        model_used=model_name,
    )
