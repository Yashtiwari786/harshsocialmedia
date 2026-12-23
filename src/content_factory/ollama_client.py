"""Local Ollama HTTP client (zero paid cloud AI calls).

Uses Python stdlib urllib so it works cleanly with minimal dependencies.
Supports listing installed models, generating structured JSON, and unloading models
between pipeline stages (`keep_alive: 0`) to respect RAM/VRAM limits.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any

from content_factory.config import OllamaConfig


class OllamaUnavailableError(RuntimeError):
    """Raised when the local Ollama server or requested model cannot be reached."""


class OllamaClient:
    def __init__(self, cfg: OllamaConfig, model_override: str | None = None) -> None:
        self.base_url = cfg.base_url.rstrip("/")
        self.model = model_override or cfg.model
        self.timeout_sec = cfg.timeout_sec
        self.temperature = cfg.temperature
        self.num_ctx = cfg.num_ctx
        self.unload_after_stage = cfg.unload_after_stage

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None, timeout: int | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout_sec) as resp:
                body = resp.read().decode("utf-8")
                return json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")
            raise OllamaUnavailableError(f"Ollama HTTP {exc.code} at {url}: {detail}") from exc
        except TimeoutError as exc:
            raise OllamaUnavailableError(
                f"Local Ollama timed out after {timeout or self.timeout_sec}s at {url}. "
                "On CPU-only machines, close heavy apps to free RAM or use a smaller model (e.g. `qwen3:1.7b`)."
            ) from exc
        except (urllib.error.URLError, OSError) as exc:
            if "timed out" in str(exc).lower():
                raise OllamaUnavailableError(
                    f"Local Ollama timed out after {timeout or self.timeout_sec}s at {url}. "
                    "On CPU-only machines, close heavy apps to free RAM or use a smaller model (e.g. `qwen3:1.7b`)."
                ) from exc
            raise OllamaUnavailableError(
                f"Cannot reach local Ollama at {self.base_url}. "
                "Install Ollama from https://ollama.com/download and run `ollama serve`."
            ) from exc

    def list_models(self) -> list[str]:
        resp = self._request("GET", "/api/tags", timeout=10)
        models = resp.get("models", [])
        return [m.get("name", "") for m in models if m.get("name")]

    def resolve_model(self, recommended_model: str) -> str:
        """Pick configured model, or auto-select an installed Qwen3/local model matching hardware."""
        if self.model and self.model != "auto":
            return self.model
        installed = self.list_models()
        if not installed:
            raise OllamaUnavailableError(
                f"Ollama is running, but no models are installed. Run: `ollama pull {recommended_model}`"
            )
        # Prefer exact match with hardware-recommended Qwen3 model
        for m in installed:
            if m == recommended_model or m.startswith(recommended_model):
                return m
        # Next prefer any qwen3 model
        for m in installed:
            if "qwen3" in m.lower():
                return m
        # Fallback to first installed local model
        return installed[0]

    def generate(
        self,
        prompt: str,
        system: str = "",
        model: str | None = None,
        json_mode: bool = False,
        temperature: float | None = None,
    ) -> str:
        chosen = model or self.model
        payload: dict[str, Any] = {
            "model": chosen,
            "prompt": prompt,
            "stream": False,
            "think": False,  # Disable Qwen3 slow chain-of-thought on CPU for 5-10x faster JSON output
            "options": {
                "temperature": self.temperature if temperature is None else temperature,
                "num_ctx": self.num_ctx,
            },
            "keep_alive": 0 if self.unload_after_stage else "5m",
        }
        if system:
            payload["system"] = system
        if json_mode:
            payload["format"] = "json"
        resp = self._request("POST", "/api/generate", payload)
        text = resp.get("response", "")
        # Strip Qwen3 <think>...</think> blocks if present
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
        return text

    def generate_json(
        self,
        prompt: str,
        system: str = "",
        model: str | None = None,
        temperature: float | None = None,
    ) -> dict[str, Any]:
        raw = self.generate(prompt=prompt, system=system, model=model, json_mode=True, temperature=temperature)
        return extract_json_object(raw)

    def unload_model(self, model: str | None = None) -> None:
        chosen = model or self.model
        if not chosen or chosen == "auto":
            return
        try:
            self._request("POST", "/api/generate", {"model": chosen, "prompt": "", "keep_alive": 0, "stream": False}, timeout=10)
        except Exception:
            pass


def extract_json_object(raw: str) -> dict[str, Any]:
    """Parse JSON object from LLM output, tolerating markdown code fences."""
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1)
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError(f"Model did not return valid JSON: {raw[:300]}")
        obj = json.loads(text[start : end + 1])
    if not isinstance(obj, dict):
        raise ValueError("Expected a JSON object from model.")
    return obj
