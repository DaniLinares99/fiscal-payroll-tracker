"""Tracker FinTech Suite — Consistent 9:16 Vertical Video Factory (1080x1920).

Generates YouTube Shorts, Instagram Reels & TikTok videos with the exact
Dark FinTech visual identity of FiscalTracker & HomeTracker (#0B1120 + #10B981),
Spanish neural voiceover (edge-tts), and synchronized slide cards via ffmpeg.

Usage:
    python scripts/video_factory.py scripts/episodes/ep01_dos_pagadores.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import tempfile
import textwrap
from pathlib import Path
from typing import Any

import edge_tts
import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1080, 1920
BG_COLOR = (11, 17, 32)
CARD_BG = (17, 24, 39)
BORDER = (51, 65, 85)
EMERALD = (16, 185, 129)
EMERALD_BRIGHT = (52, 211, 153)
TEXT = (248, 250, 252)
MUTED = (148, 163, 184)
AMBER = (245, 158, 11)


def _load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def _render_slide(
    *,
    slide: dict[str, Any],
    brand_tag: str,
    cta_footer: str,
    step_index: int,
    total_steps: int,
    repo_root: Path,
) -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), BG_COLOR)
    draw = ImageDraw.Draw(img, "RGBA")

    # Subtle ambient radial accents matching Tracker FinTech Suite
    draw.ellipse((-260, -180, 620, 620), fill=(16, 185, 129, 28))
    draw.ellipse((480, 1220, 1340, 2080), fill=(59, 130, 246, 26))

    # Top progress bar
    bar_margin = 64
    bar_w = WIDTH - (bar_margin * 2)
    draw.rounded_rectangle(
        (bar_margin, 72, bar_margin + bar_w, 84), radius=6, fill=(148, 163, 184, 55)
    )
    prog_w = int(bar_w * ((step_index + 1) / max(1, total_steps)))
    draw.rounded_rectangle(
        (bar_margin, 72, bar_margin + prog_w, 84), radius=6, fill=EMERALD
    )

    # Top brand pill
    f_pill = _load_font(30, bold=True)
    pill_text = brand_tag.upper()
    bbox = draw.textbbox((0, 0), pill_text, font=f_pill)
    pw = (bbox[2] - bbox[0]) + 64
    px = (WIDTH - pw) // 2
    draw.rounded_rectangle(
        (px, 135, px + pw, 205),
        radius=35,
        fill=(16, 185, 129, 34),
        outline=(16, 185, 129, 140),
        width=2,
    )
    draw.text((px + 32, 152), pill_text, font=f_pill, fill=EMERALD_BRIGHT)

    # Main content card
    card_top = 270
    card_bottom = 1580
    draw.rounded_rectangle(
        (68, card_top, WIDTH - 68, card_bottom),
        radius=36,
        fill=(17, 24, 39, 232),
        outline=(16, 185, 129, 110) if slide.get("accent") else (148, 163, 184, 58),
        width=3,
    )

    y = card_top + 68
    kicker = str(slide.get("kicker", "")).strip()
    if kicker:
        f_kicker = _load_font(34, bold=True)
        draw.text((120, y), kicker.upper(), font=f_kicker, fill=EMERALD_BRIGHT)
        y += 66

    # Headline
    f_title = _load_font(66, bold=True)
    for line in textwrap.wrap(str(slide.get("headline", "")), width=22):
        draw.text((120, y), line, font=f_title, fill=TEXT)
        y += 82

    # Highlight metric callout
    metric = str(slide.get("metric", "")).strip()
    if metric:
        y += 26
        draw.rounded_rectangle(
            (120, y, WIDTH - 120, y + 150),
            radius=24,
            fill=(16, 185, 129, 26),
            outline=(16, 185, 129, 130),
            width=2,
        )
        f_metric = _load_font(68, bold=True)
        mb = draw.textbbox((0, 0), metric, font=f_metric)
        mx = (WIDTH - (mb[2] - mb[0])) // 2
        draw.text((mx, y + 34), metric, font=f_metric, fill=EMERALD_BRIGHT)
        y += 186

    # Body bullets / subtitle
    body = str(slide.get("body", "")).strip()
    if body:
        y += 20
        f_body = _load_font(42, bold=False)
        for line in textwrap.wrap(body, width=34):
            draw.text((120, y), line, font=f_body, fill=MUTED)
            y += 58

    # Optional real app screenshot preview inside card
    image_rel = str(slide.get("image", "")).strip()
    if image_rel:
        shot_path = repo_root / image_rel
        if shot_path.exists():
            shot = Image.open(shot_path).convert("RGB")
            max_w = WIDTH - 240
            max_h = max(240, card_bottom - y - 56)
            shot.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
            sx = (WIDTH - shot.width) // 2
            sy = y + 24
            draw.rounded_rectangle(
                (sx - 6, sy - 6, sx + shot.width + 6, sy + shot.height + 6),
                radius=22,
                outline=(52, 211, 153, 150),
                width=3,
            )
            img.paste(shot, (sx, sy))

    # Footer CTA bar
    f_cta = _load_font(36, bold=True)
    cb = draw.textbbox((0, 0), cta_footer, font=f_cta)
    cw = (cb[2] - cb[0]) + 84
    cx = (WIDTH - cw) // 2
    draw.rounded_rectangle(
        (cx, 1650, cx + cw, 1742),
        radius=46,
        fill=EMERALD,
    )
    draw.text((cx + 42, 1672), cta_footer, font=f_cta, fill=(3, 21, 14))

    return img


async def _synthesize_tts(text: str, out_mp3: Path, *, voice: str, rate: str) -> None:
    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await comm.save(str(out_mp3))


def _probe_duration(ffmpeg_bin: str, media_path: Path) -> float:
    proc = subprocess.run(  # noqa: S603
        [ffmpeg_bin, "-i", str(media_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    for line in proc.stderr.splitlines():
        if "Duration:" in line:
            raw = line.split("Duration:")[1].split(",")[0].strip()
            h, m, s = raw.split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
    return 4.0


def build_video(script_path: Path, output_dir: Path) -> tuple[Path, Path]:
    repo_root = Path(__file__).resolve().parent.parent
    spec = json.loads(script_path.read_text(encoding="utf-8"))
    slug = str(spec["slug"])
    voice = str(spec.get("voice", "es-ES-AlvaroNeural"))
    rate = str(spec.get("rate", "+6%"))
    brand_tag = str(spec.get("brand_tag", "TRACKER SUITE · FISCALTRACKER"))
    cta_footer = str(spec.get("cta_footer", "fiscaltracker.es · 100 % Gratis"))
    slides: list[dict[str, Any]] = list(spec["slides"])

    ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
    output_dir.mkdir(parents=True, exist_ok=True)
    final_mp4 = output_dir / f"{slug}.mp4"
    caption_txt = output_dir / f"{slug}_caption.txt"

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        segment_files: list[Path] = []

        for idx, slide in enumerate(slides):
            img_path = tmp_dir / f"slide_{idx:02d}.png"
            mp3_path = tmp_dir / f"voice_{idx:02d}.mp3"
            seg_path = tmp_dir / f"seg_{idx:02d}.mp4"

            img = _render_slide(
                slide=slide,
                brand_tag=brand_tag,
                cta_footer=cta_footer,
                step_index=idx,
                total_steps=len(slides),
                repo_root=repo_root,
            )
            img.save(img_path, format="PNG")
            asyncio.run(_synthesize_tts(str(slide["voiceover"]), mp3_path, voice=voice, rate=rate))
            duration = _probe_duration(ffmpeg_bin, mp3_path) + 0.25

            subprocess.run(  # noqa: S603
                [
                    ffmpeg_bin,
                    "-y",
                    "-loop",
                    "1",
                    "-i",
                    str(img_path),
                    "-i",
                    str(mp3_path),
                    "-c:v",
                    "libx264",
                    "-tune",
                    "stillimage",
                    "-pix_fmt",
                    "yuv420p",
                    "-r",
                    "30",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "128k",
                    "-t",
                    f"{duration:.2f}",
                    "-shortest",
                    str(seg_path),
                ],
                check=True,
                capture_output=True,
            )
            segment_files.append(seg_path)

        concat_list = tmp_dir / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.as_posix()}'" for p in segment_files),
            encoding="utf-8",
        )
        subprocess.run(  # noqa: S603
            [
                ffmpeg_bin,
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(final_mp4),
            ],
            check=True,
            capture_output=True,
        )

    caption_content = (
        f"TITLE: {spec['title']}\n\n"
        f"DESCRIPTION:\n{spec['description']}\n\n"
        f"HASHTAGS: {' '.join(spec.get('hashtags', []))}\n"
    )
    caption_txt.write_text(caption_content, encoding="utf-8")
    return final_mp4, caption_txt


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 9:16 Tracker Suite Short/Reel.")
    parser.add_argument("script", type=Path, help="Path to episode JSON script.")
    parser.add_argument("--out", type=Path, default=Path("output"), help="Output directory.")
    args = parser.parse_args()
    mp4, cap = build_video(args.script, args.out)
    print(f"Video generated: {mp4} ({mp4.stat().st_size // 1024} KB)")
    print(f"Caption saved:   {cap}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
