from pathlib import Path

from content_factory.models import SubtitleSegment
from content_factory.subtitles import _chunk_words_to_segments, write_ass, write_srt


def test_chunk_words_and_export_srt_ass(tmp_path: Path):
    words = [
        (0.0, 0.3, "This"),
        (0.3, 0.6, "is"),
        (0.6, 0.9, "a"),
        (0.9, 1.2, "test."),
        (1.3, 1.7, "Second"),
        (1.7, 2.0, "line"),
    ]
    segs = _chunk_words_to_segments(words, max_words=4)
    assert len(segs) == 2
    assert segs[0].text == "This is a test."

    srt = write_srt(segs, tmp_path / "test.srt")
    ass = write_ass(segs, tmp_path / "test.ass", width=1080, height=1920, style_name="bold-highlight")

    srt_text = srt.read_text(encoding="utf-8")
    assert "00:00:00,000 --> 00:00:01,200" in srt_text
    assert "This is a test." in srt_text

    ass_text = ass.read_text(encoding="utf-8")
    assert "PlayResX: 1080" in ass_text
    assert "PlayResY: 1920" in ass_text
    assert "Dialogue: 0,0:00:00.00,0:00:01.20" in ass_text
