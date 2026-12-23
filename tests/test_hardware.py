from content_factory.hardware import detect_hardware, recommend_models
from content_factory.models import GPUInfo


def test_recommend_high_vram():
    ollama, whisper, dev, ctype, low, notes = recommend_models(
        32.0, GPUInfo(vendor="nvidia", name="RTX 4070", vram_gb=12.0, cuda_available=True), 50.0
    )
    assert ollama == "qwen3:14b"
    assert whisper == "medium"
    assert dev == "cuda"
    assert ctype == "float16"
    assert low is False
    assert notes


def test_recommend_cpu_mid_ram():
    ollama, whisper, dev, ctype, low, notes = recommend_models(
        16.0, GPUInfo(vendor="cpu", name="None", vram_gb=0.0, cuda_available=False), 40.0
    )
    assert ollama == "qwen3:4b"
    assert whisper == "base"
    assert dev == "cpu"
    assert ctype == "int8"
    assert low is True
    assert any("ComfyUI" in n for n in notes)


def test_recommend_low_resource():
    ollama, whisper, dev, _ctype, low, notes = recommend_models(
        8.0, GPUInfo(vendor="cpu", name="None", vram_gb=0.0, cuda_available=False), 5.0
    )
    assert ollama == "qwen3:1.7b"
    assert whisper == "tiny"
    assert dev == "cpu"
    assert low is True
    assert any("Low disk" in n for n in notes)


def test_detect_hardware_smoke():
    hw = detect_hardware()
    assert hw.cpu_cores >= 1
    assert hw.disk_total_gb > 0
    assert hw.recommended_ollama_model.startswith("qwen3:")
