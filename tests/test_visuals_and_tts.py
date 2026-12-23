import wave
from pathlib import Path

import numpy as np
from PIL import Image

from content_factory.models import Language, ScriptScene, VideoScript
from content_factory.renderer import compute_scene_durations
from content_factory.tts import get_wav_info, normalize_wav_peak
from content_factory.visuals import generate_visual_bundle


def test_visual_bundle_generates_1080x1920_pngs(tmp_path: Path):
    script = VideoScript(
        topic_id="t99",
        title="How Rockets Reach Orbit",
        language=Language.EN,
        template_id="dark-kinetic-a",
        hook_options=["Ever wonder how rockets stay up?"],
        scenes=[
            ScriptScene(index=1, label="hook", narration="Rockets fall sideways around Earth.", visual_prompt="rocket", on_screen_text="FALL SIDEWAYS"),
            ScriptScene(index=2, label="fact", narration="Gravity pulls them in a continuous curve.", visual_prompt="orbit", on_screen_text="ORBIT PHYSICS"),
        ],
    )
    bundle = generate_visual_bundle(script, tmp_path, channel_handle="@test")
    assert Path(bundle.cover_path).exists()
    assert len(bundle.scenes) == 2

    with Image.open(bundle.cover_path) as im:
        assert im.size == (1080, 1920)
    with Image.open(bundle.scenes[0].image_path) as im:
        assert im.size == (1080, 1920)

    durs = compute_scene_durations(script, 10.0)
    assert round(sum(durs), 3) == 10.0


def test_wav_peak_normalization(tmp_path: Path):
    raw_wav = tmp_path / "quiet.wav"
    norm_wav = tmp_path / "norm.wav"
    sr = 22050
    t = np.linspace(0, 0.5, int(sr * 0.5), endpoint=False)
    quiet_samples = (np.sin(2 * np.pi * 440 * t) * 2000).astype(np.int16)

    with wave.open(str(raw_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(quiet_samples.tobytes())

    normalize_wav_peak(raw_wav, norm_wav, target_dbfs=-1.5)
    dur, rate = get_wav_info(norm_wav)
    assert rate == sr
    assert 0.49 <= dur <= 0.51

    with wave.open(str(norm_wav), "rb") as wf:
        after = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
    assert np.max(np.abs(after)) > np.max(np.abs(quiet_samples))
