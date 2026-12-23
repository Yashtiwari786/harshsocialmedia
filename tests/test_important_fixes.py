from pathlib import Path

from content_factory.discovery import detect_sensitivity_flags
from content_factory.models import Language, SourceEvidence, StageName, TopicCandidate
from content_factory.quality_gate import _independent_publishers
from content_factory.state import JobStore


def test_sensitivity_whole_words_only():
    assert detect_sensitivity_flags("India secures new deadline for space launch") == []
    assert "death_or_tragedy" in detect_sensitivity_flags("Five dead after bridge collapse")
    assert "medical_advice" in detect_sensitivity_flags("Miracle cures promised online")


def test_reset_stages_removes_artifacts_and_resets_state(tmp_path: Path):
    store = JobStore(tmp_path / "runs")
    state = store.create("j_reset", Language.EN, "india", "dark-kinetic-a")
    topic = TopicCandidate(
        id="t1",
        title="Test",
        sources=[SourceEvidence(title="T", url="https://example.com/1", source_name="BBC")],
    )
    store.mark_completed(state, StageName.DISCOVER, topic)
    assert store.is_completed(state, StageName.DISCOVER)

    store.reset_stages(state, (StageName.DISCOVER,))
    reloaded = store.load_state("j_reset")
    assert not store.is_completed(reloaded, StageName.DISCOVER)
    assert not store.artifact_path("j_reset", StageName.DISCOVER).exists()


def test_independent_publishers_uses_source_name_for_google_news():
    sources = [
        SourceEvidence(title="A", url="https://news.google.com/rss/articles/111", source_name="BBC"),
        SourceEvidence(title="B", url="https://news.google.com/rss/articles/222", source_name="The Hindu"),
    ]
    pubs = _independent_publishers(sources)
    assert pubs == {"bbc", "the hindu"}
