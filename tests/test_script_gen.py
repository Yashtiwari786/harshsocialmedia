from pathlib import Path

from content_factory.models import Language, ResearchReport, SourceEvidence, VerifiedFact
from content_factory.ollama_client import extract_json_object
from content_factory.research import research_topic
from content_factory.script_gen import choose_template, generate_script, prepare_tts_text


class FakeOllama:
    def __init__(self, payload: dict):
        self.payload = payload

    def generate_json(self, prompt: str, system: str = "", model: str | None = None, temperature: float | None = None):
        return self.payload


def test_extract_json_object_with_fence():
    raw = 'Sure! Here is the JSON:\n```json\n{"a": 1, "b": "ok"}\n```'
    assert extract_json_object(raw) == {"a": 1, "b": "ok"}


def test_research_downgrades_uncited_claims():
    src = SourceEvidence(title="Space update", url="https://example.com/real", source_name="NASA")
    from content_factory.models import TopicCandidate

    topic = TopicCandidate(id="abc123", title="Space update", sources=[src])
    fake = FakeOllama(
        {
            "summary": "A concise summary.",
            "verified_facts": [
                {"claim": "Supported claim", "source_urls": ["https://example.com/real"]},
                {"claim": "Hallucinated claim", "source_urls": ["https://evil.invalid/fake"]},
            ],
            "unverified_claims": [],
            "interesting_angles": ["Angle 1"],
            "outline": ["Hook", "Body"],
        }
    )
    report = research_topic(topic, fake, model_name="qwen3:4b")  # type: ignore[arg-type]
    assert len(report.verified_facts) == 1
    assert report.verified_facts[0].claim == "Supported claim"
    assert any("Hallucinated claim" in c for c in report.unverified_claims)


def test_hinglish_to_devanagari_conversion():
    dict_path = Path("config/pronunciation.json")
    out = prepare_tts_text("Aaj AI aur duniya ki sabse badi khabar hai!", Language.HINGLISH, dict_path)
    assert "आज" in out
    assert "और" in out
    assert "दुनिया" in out
    assert "A. I." in out
    assert "है" in out


def test_generate_script_and_template_rotation():
    assert choose_template(0) != choose_template(1)
    report = ResearchReport(
        topic_id="t1",
        topic_title="Solar Record",
        summary="Solar capacity hit a new record.",
        verified_facts=[VerifiedFact(claim="Solar grew sharply.", status="confirmed", source_urls=["https://example.com/s1"])],
        citations=[SourceEvidence(title="Solar Record", url="https://example.com/s1", source_name="BBC")],
    )
    fake = FakeOllama(
        {
            "title": "Solar Power Just Broke a Record",
            "hook_options": ["Hook A", "Hook B", "Hook C"],
            "scenes": [
                {"index": 1, "label": "hook", "narration": "Solar power just shattered every record.", "visual_prompt": "sun", "on_screen_text": "NEW RECORD"},
                {"index": 2, "label": "fact", "narration": "Verified reports show capacity grew rapidly this year.", "visual_prompt": "panels", "on_screen_text": "RAPID GROWTH"},
            ],
            "engagement_question": "Do you think solar will lead next year?",
            "description": "Quick look at the new solar milestone.",
            "hashtags": ["shorts", "#solar"],
        }
    )
    script = generate_script(report, fake, model_name="qwen3:4b", language=Language.EN, user_take="Good news for bills.")  # type: ignore[arg-type]
    assert len(script.hook_options) == 3
    assert len(script.scenes) == 2
    assert "#shorts" in script.hashtags
    assert script.user_take == "Good news for bills."
    assert script.word_count > 10
