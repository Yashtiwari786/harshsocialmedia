"""Local 1080x1920 vertical visual & cover-image generator (CPU-friendly, zero paid APIs).

In Phase 1 (and whenever no CUDA GPU is available for ComfyUI), this creates crisp
original motion-graphics scene cards with rotated dark/editorial templates, geometric accents,
headline typography, scene badges, and a dedicated cover thumbnail.
"""

from __future__ import annotations

import hashlib
import math
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from content_factory.models import VideoScript, VisualAsset, VisualBundle

TEMPLATE_PALETTES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]] = {
    "dark-kinetic-a": ((11, 15, 25), (30, 41, 79), (0, 229, 255)),
    "breaking-grid-b": ((18, 12, 18), (64, 18, 38), (255, 77, 109)),
    "split-fact-c": ((10, 20, 18), (20, 62, 54), (56, 239, 125)),
    "minimal-editorial-d": ((17, 17, 20), (45, 42, 58), (255, 196, 61)),
}


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/NirmalaB.ttf" if bold else "C:/Windows/Fonts/Nirmala.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _gradient_canvas(
    width: int,
    height: int,
    top_rgb: tuple[int, int, int],
    bottom_rgb: tuple[int, int, int],
) -> Image.Image:
    img = Image.new("RGB", (width, height), top_rgb)
    draw = ImageDraw.Draw(img)
    steps = 120
    for i in range(steps):
        t = i / (steps - 1)
        color = (
            int(top_rgb[0] + (bottom_rgb[0] - top_rgb[0]) * t),
            int(top_rgb[1] + (bottom_rgb[1] - top_rgb[1]) * t),
            int(top_rgb[2] + (bottom_rgb[2] - top_rgb[2]) * t),
        )
        y0 = int(i * height / steps)
        y1 = int((i + 1) * height / steps) + 1
        draw.rectangle([0, y0, width, y1], fill=color)
    return img


def _draw_geometric_pattern(draw: ImageDraw.ImageDraw, width: int, height: int, accent: tuple[int, int, int], seed: int) -> None:
    soft = (accent[0] // 3, accent[1] // 3, accent[2] // 3)
    # Subtle grid lines
    for x in range(0, width, 120):
        draw.line([(x, 0), (x, height)], fill=(255, 255, 255), width=1)
    for y in range(0, height, 120):
        draw.line([(0, y), (width, y)], fill=soft, width=1)

    # Deterministic kinetic circles based on scene seed so scenes never look identical
    for k in range(3):
        phase = seed * 1.7 + k * 2.1
        cx = int(width * (0.2 + 0.6 * ((math.sin(phase) + 1) / 2)))
        cy = int(height * (0.18 + 0.55 * ((math.cos(phase * 0.8) + 1) / 2)))
        radius = 120 + (k * 75)
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], outline=accent, width=4)


def _render_card(
    width: int,
    height: int,
    template_id: str,
    badge: str,
    headline: str,
    subtext: str,
    footer: str,
    scene_seed: int,
    out_path: Path,
) -> Path:
    bg_dark, bg_mid, accent = TEMPLATE_PALETTES.get(template_id, TEMPLATE_PALETTES["dark-kinetic-a"])
    canvas = _gradient_canvas(width, height, bg_dark, bg_mid)
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)

    # Subtle diagonal glow shapes (alpha-blended)
    for k in range(3):
        phase = scene_seed * 1.3 + k * 1.9
        cx = int(width * (0.15 + 0.7 * ((math.sin(phase) + 1) / 2)))
        cy = int(height * (0.15 + 0.55 * ((math.cos(phase * 0.9) + 1) / 2)))
        r = 170 + k * 90
        od.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(accent[0], accent[1], accent[2], 24), outline=(accent[0], accent[1], accent[2], 80), width=3)

    # Subtle grid
    for y in range(180, height - 180, 140):
        od.line([(70, y), (width - 70, y)], fill=(255, 255, 255, 16), width=2)

    canvas = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(canvas)

    # Top accent bar & badge
    draw.rectangle([72, 120, width - 72, 130], fill=accent)
    badge_font = _load_font(34, bold=True)
    badge_text = badge.upper()[:28]
    draw.rounded_rectangle([72, 168, 72 + max(240, len(badge_text) * 23 + 48), 236], radius=16, fill=accent)
    draw.text((98, 182), badge_text, fill=(10, 12, 18), font=badge_font)

    # Main headline card in upper-middle safe zone (leaves lower area clear for animated subtitles)
    card_top, card_bottom = 420, 1180
    draw.rounded_rectangle([72, card_top, width - 72, card_bottom], radius=36, fill=(14, 18, 28), outline=accent, width=3)

    headline_font = _load_font(74, bold=True)
    wrapped_headline = textwrap.wrap(headline.strip(), width=20)[:5]
    y_cursor = card_top + 95
    for line in wrapped_headline:
        draw.text((120, y_cursor), line, fill=(248, 250, 252), font=headline_font)
        y_cursor += 96

    if subtext.strip():
        sub_font = _load_font(40, bold=False)
        wrapped_sub = textwrap.wrap(subtext.strip(), width=34)[:4]
        y_cursor = max(y_cursor + 34, card_bottom - 245)
        for line in wrapped_sub:
            draw.text((120, y_cursor), line, fill=(203, 213, 225), font=sub_font)
            y_cursor += 56

    # Footer / channel watermark
    footer_font = _load_font(32, bold=False)
    draw.text((72, height - 120), footer, fill=(148, 163, 184), font=footer_font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG", optimize=True)
    return out_path


def generate_visual_bundle(
    script: VideoScript,
    output_dir: str | Path,
    channel_handle: str = "@allnichepulse",
    width: int = 1080,
    height: int = 1920,
) -> VisualBundle:
    """Generate unique vertical scene images and a cover thumbnail for a script."""
    out_dir = Path(output_dir) / "visuals"
    out_dir.mkdir(parents=True, exist_ok=True)

    topic_seed = int(hashlib.sha1(f"{script.topic_id}:{script.title}".encode("utf-8")).hexdigest()[:8], 16)
    cover_path = _render_card(
        width=width,
        height=height,
        template_id=script.template_id,
        badge=f"{script.language.value} • TRENDING",
        headline=script.title,
        subtext=script.hook_options[script.selected_hook_index] if script.hook_options else "",
        footer=channel_handle,
        scene_seed=topic_seed,
        out_path=out_dir / "cover.png",
    )

    scene_assets: list[VisualAsset] = []
    for scene in script.scenes:
        img_path = out_dir / f"scene_{scene.index:02d}.png"
        headline = scene.on_screen_text or script.title
        _render_card(
            width=width,
            height=height,
            template_id=script.template_id,
            badge=f"SCENE {scene.index} • {scene.label}",
            headline=headline,
            subtext=scene.narration[:150],
            footer=f"{channel_handle}  |  Original motion graphics",
            scene_seed=topic_seed + scene.index * 17,
            out_path=img_path,
        )
        scene_assets.append(
            VisualAsset(
                scene_index=scene.index,
                image_path=str(img_path),
                source="generated-motion-graphics",
                license="Original work (generated locally)",
                width=width,
                height=height,
                prompt=scene.visual_prompt,
            )
        )

    return VisualBundle(
        template_id=script.template_id,
        cover_path=str(cover_path),
        scenes=scene_assets,
    )
