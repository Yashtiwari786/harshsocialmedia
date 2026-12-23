from pathlib import Path

from content_factory.analytics import AnalyticsStore, PostMetric
from content_factory.comfyui_client import ComfyUIClient
from content_factory.models import GPUInfo, HardwareProfile


def test_comfyui_skips_when_no_cuda_gpu():
    client = ComfyUIClient("http://127.0.0.1:8188")
    cpu_hw = HardwareProfile(
        os_name="Windows 11",
        cpu_cores=12,
        ram_total_gb=13.8,
        ram_available_gb=6.0,
        disk_free_gb=40.0,
        disk_total_gb=400.0,
        gpu=GPUInfo(vendor="cpu", name="CPU only", vram_gb=0.0, cuda_available=False),
    )
    assert client.is_available(hardware=cpu_hw) is False
    wf = client.build_txt2img_workflow("futuristic solar city at sunset")
    assert wf["6"]["inputs"]["text"] == "futuristic solar city at sunset"
    assert wf["5"]["inputs"]["width"] == 576
    assert wf["5"]["inputs"]["height"] == 1024


def test_analytics_learning_loop_summary(tmp_path: Path):
    store = AnalyticsStore(tmp_path / "metrics.json")
    store.record(
        PostMetric(
            job_id="j1",
            platform="youtube",
            post_id="p1",
            topic_category="science",
            hook_label="bold_fact",
            duration_sec=44.0,
            posting_hour=18,
            views=12000,
            retention_pct=78.5,
            likes=900,
            shares=140,
        )
    )
    store.record(
        PostMetric(
            job_id="j2",
            platform="youtube",
            post_id="p2",
            topic_category="news",
            hook_label="question",
            duration_sec=56.0,
            posting_hour=9,
            views=3500,
            retention_pct=52.0,
            likes=210,
            shares=25,
        )
    )
    # Updating same (platform, post_id) should overwrite, not duplicate
    store.record(
        PostMetric(
            job_id="j1",
            platform="youtube",
            post_id="p1",
            topic_category="science",
            hook_label="bold_fact",
            duration_sec=44.0,
            posting_hour=18,
            views=15000,
            retention_pct=80.0,
            likes=1100,
            shares=180,
        )
    )
    summary = store.summarize()
    assert summary["total_posts"] == 2
    assert summary["by_category"]["science"]["avg_views"] == 15000.0
    assert any("science" in s for s in summary["suggestions"])
    assert any("bold_fact" in s for s in summary["suggestions"])
    assert any("18:00" in s for s in summary["suggestions"])
