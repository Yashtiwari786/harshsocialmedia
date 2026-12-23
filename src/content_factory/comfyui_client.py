"""Local ComfyUI API client with automatic CPU-only fallback (v1.1 Sections 7 & 19).

If no usable CUDA GPU is detected or local ComfyUI is not running at `127.0.0.1:8188`,
this module cleanly skips image generation and lets the pipeline fall back to local
motion-graphics cards and licensed stock assets.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx

from content_factory.models import HardwareProfile, VisualAsset


class ComfyUIUnavailableError(RuntimeError):
    """Raised when ComfyUI is unreachable or cannot generate an image."""


class ComfyUIClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8188", timeout_sec: float = 120.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_sec = timeout_sec

    def is_available(self, hardware: HardwareProfile | None = None) -> bool:
        if hardware is not None and not hardware.gpu.cuda_available:
            return False
        try:
            with httpx.Client(timeout=3.0) as client:
                res = client.get(f"{self.base_url}/system_stats")
                return res.status_code == 200
        except httpx.HTTPError:
            return False

    def build_txt2img_workflow(
        self,
        prompt: str,
        checkpoint: str = "v1-5-pruned-emaonly.safetensors",
        width: int = 576,
        height: int = 1024,
        steps: int = 20,
        seed: int = 42,
    ) -> dict[str, Any]:
        return {
            "3": {
                "class_type": "KSampler",
                "inputs": {
                    "seed": seed,
                    "steps": steps,
                    "cfg": 7.0,
                    "sampler_name": "euler",
                    "scheduler": "normal",
                    "denoise": 1.0,
                    "model": ["4", 0],
                    "positive": ["6", 0],
                    "negative": ["7", 0],
                    "latent_image": ["5", 0],
                },
            },
            "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}},
            "5": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
            "6": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["4", 1]}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "blurry, watermark, text, low quality", "clip": ["4", 1]}},
            "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
            "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "cf_scene", "images": ["8", 0]}},
        }

    def generate_scene_image(
        self,
        prompt: str,
        out_path: str | Path,
        scene_index: int = 1,
        checkpoint: str = "v1-5-pruned-emaonly.safetensors",
        seed: int = 42,
    ) -> VisualAsset:
        workflow = self.build_txt2img_workflow(prompt=prompt, checkpoint=checkpoint, seed=seed)
        dest = Path(out_path)
        dest.parent.mkdir(parents=True, exist_ok=True)

        try:
            with httpx.Client(timeout=self.timeout_sec) as client:
                queue_res = client.post(f"{self.base_url}/prompt", json={"prompt": workflow})
                if queue_res.status_code != 200:
                    raise ComfyUIUnavailableError(f"ComfyUI /prompt HTTP {queue_res.status_code}: {queue_res.text[:200]}")
                prompt_id = queue_res.json().get("prompt_id")
                if not prompt_id:
                    raise ComfyUIUnavailableError("ComfyUI response missing prompt_id.")

                deadline = time.time() + self.timeout_sec
                image_info: dict[str, Any] | None = None
                while time.time() < deadline:
                    hist_res = client.get(f"{self.base_url}/history/{prompt_id}")
                    if hist_res.status_code == 200:
                        hist = hist_res.json()
                        outputs = hist.get(prompt_id, {}).get("outputs", {})
                        for node_out in outputs.values():
                            imgs = node_out.get("images", [])
                            if imgs:
                                image_info = imgs[0]
                                break
                    if image_info:
                        break
                    time.sleep(1.5)

                if not image_info:
                    raise ComfyUIUnavailableError(f"ComfyUI timed out waiting for prompt_id={prompt_id}.")

                img_res = client.get(
                    f"{self.base_url}/view",
                    params={
                        "filename": image_info["filename"],
                        "subfolder": image_info.get("subfolder", ""),
                        "type": image_info.get("type", "output"),
                    },
                )
                if img_res.status_code != 200:
                    raise ComfyUIUnavailableError(f"ComfyUI /view failed (HTTP {img_res.status_code}).")
                dest.write_bytes(img_res.content)
        except httpx.HTTPError as exc:
            raise ComfyUIUnavailableError(f"ComfyUI request failed: {exc}") from exc

        return VisualAsset(
            scene_index=scene_index,
            image_path=str(dest),
            source="comfyui-local",
            license="Generated locally via ComfyUI (verify base model license before commercial use)",
            width=576,
            height=1024,
            prompt=prompt,
        )
