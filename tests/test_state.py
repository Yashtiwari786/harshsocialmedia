from pathlib import Path

from content_factory.models import Language, SourceEvidence, StageName, StageStatus, TopicCandidate
from content_factory.state import JobStore


def test_job_store_save_and_resume(tmp_path: Path):
    store = JobStore(tmp_path / "runs")
    state = store.create("job_001", language=Language.EN, niche="tech", template_id="dark-kinetic-a")
    assert not store.is_completed(state, StageName.DISCOVER)

    topic = TopicCandidate(
        id="topic_1",
        title="Test Topic",
        sources=[SourceEvidence(title="Test", url="https://example.com/1", source_name="BBC")],
    )
    store.mark_running(state, StageName.DISCOVER)
    store.mark_completed(state, StageName.DISCOVER, topic)

    reloaded = store.load_state("job_001")
    assert store.is_completed(reloaded, StageName.DISCOVER)
    assert reloaded.stages[StageName.DISCOVER.value].status == StageStatus.COMPLETED
    loaded_topic = store.load_artifact("job_001", StageName.DISCOVER, TopicCandidate)
    assert loaded_topic.title == "Test Topic"

    store.mark_failed(reloaded, StageName.RESEARCH, "Ollama offline")
    assert reloaded.stages[StageName.RESEARCH.value].status == StageStatus.FAILED
    assert reloaded.stages[StageName.RESEARCH.value].error == "Ollama offline"
