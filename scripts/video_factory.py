"""Tracker FinTech Suite — Dynamic 9:16 Vertical Video Factory v2 (1080x1920 @ 30fps).

Upgrades over v1:
- Single continuous Spanish neural voiceover (WordBoundary timestamps) -> zero awkward pauses.
- Dynamic TikTok/Shorts-style word-highlighted captions synchronized to the millisecond.
- Smooth animated progress bar, subtle Ken Burns zoom & fast 3-5s visual scene changes.
- Exact Tracker FinTech Suite Dark FinTech identity (#0B1120 + #10B981).

Usage:
    python scripts/video_factory.py scripts/episodes/ep01_dos_pagadores.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import subprocess
import tempfile
import textwrap
from pathlib import Path
from typing import Any

import edge_tts
import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT = 1080, 1920
FPS = 30
BG_COLOR = (11, 17, 32)
EMERALD = (16, 185, 129)
EMERALD_BRIGHT = (52, 211, 153)
TEXT = (248, 250, 252)
MUTED = (148, 163, 184)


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


def _render_base_card(
    *,
    slide: dict[str, Any],
    brand_tag: str,
    cta_footer: str,
    repo_root: Path,
) -> Image.Image:
    """Render the static background + card layout for a slide (reused across frames)."""
    img = Image.new("RGB", (WIDTH, HEIGHT), BG_COLOR)
    draw = ImageDraw.Draw(img, "RGBA")

    # Ambient radial glows
    draw.ellipse((-260, -180, 620, 620), fill=(16, 185, 129, 32))
    draw.ellipse((480, 1220, 1340, 2080), fill=(59, 130, 246, 28))

    # Brand pill
    f_pill = _load_font(28, bold=True)
    pill_text = brand_tag.upper()
    bbox = draw.textbbox((0, 0), pill_text, font=f_pill)
    pw = (bbox[2] - bbox[0]) + 60
    px = (WIDTH - pw) // 2
    draw.rounded_rectangle(
        (px, 122, px + pw, 186),
        radius=32,
        fill=(16, 185, 129, 34),
        outline=(52, 211, 153, 145),
        width=2,
    )
    draw.text((px + 30, 137), pill_text, font=f_pill, fill=EMERALD_BRIGHT)

    # Main card (leaves clean breathing room at bottom for live captions)
    card_top = 235
    card_bottom = 1320
    draw.rounded_rectangle(
        (68, card_top, WIDTH - 68, card_bottom),
        radius=36,
        fill=(17, 24, 39, 236),
        outline=(16, 185, 129, 120) if slide.get("accent") else (148, 163, 184, 62),
        width=3,
    )

    y = card_top + 56
    kicker = str(slide.get("kicker", "")).strip()
    if kicker:
        f_kicker = _load_font(32, bold=True)
        draw.text((118, y), kicker.upper(), font=f_kicker, fill=EMERALD_BRIGHT)
        y += 58

    # Headline
    f_title = _load_font(64, bold=True)
    for line in textwrap.wrap(str(slide.get("headline", "")), width=22):
        draw.text((118, y), line, font=f_title, fill=TEXT)
        y += 78

    # Metric callout
    metric = str(slide.get("metric", "")).strip()
    if metric:
        y += 22
        draw.rounded_rectangle(
            (118, y, WIDTH - 118, y + 142),
            radius=24,
            fill=(16, 185, 129, 28),
            outline=(52, 211, 153, 140),
            width=2,
        )
        f_metric = _load_font(64, bold=True)
        mb = draw.textbbox((0, 0), metric, font=f_metric)
        mx = (WIDTH - (mb[2] - mb[0])) // 2
        draw.text((mx, y + 32), metric, font=f_metric, fill=EMERALD_BRIGHT)
        y += 174

    # Body text
    body = str(slide.get("body", "")).strip()
    if body:
        y += 16
        f_body = _load_font(39, bold=False)
        for line in textwrap.wrap(body, width=35):
            draw.text((118, y), line, font=f_body, fill=MUTED)
            y += 52

    # Optional screenshot preview
    image_rel = str(slide.get("image", "")).strip()
    if image_rel:
        shot_path = repo_root / image_rel
        if shot_path.exists():
            shot = Image.open(shot_path).convert("RGB")
            max_w = WIDTH - 240
            max_h = max(220, card_bottom - y - 42)
            shot.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
            sx = (WIDTH - shot.width) // 2
            sy = y + 18
            draw.rounded_rectangle(
                (sx - 6, sy - 6, sx + shot.width + 6, sy + shot.height + 6),
                radius=22,
                outline=(52, 211, 153, 160),
                width=3,
            )
            img.paste(shot, (sx, sy))

    # Bottom CTA pill
    f_cta = _load_font(34, bold=True)
    cb = draw.textbbox((0, 0), cta_footer, font=f_cta)
    cw = (cb[2] - cb[0]) + 80
    cx = (WIDTH - cw) // 2
    draw.rounded_rectangle((cx, 1665, cx + cw, 1748), radius=42, fill=EMERALD)
    draw.text((cx + 40, 1684), cta_footer, font=f_cta, fill=(3, 21, 14))

    return img


async def _synthesize_full_tts_with_timings(
    full_text: str, out_mp3: Path, *, voice: str, rate: str
) -> list[dict[str, Any]]:
    """Synthesize continuous speech and capture exact WordBoundary timestamps."""
    comm = edge_tts.Communicate(text=full_text, voice=voice, rate=rate, boundary="WordBoundary")
    timings: list[dict[str, Any]] = []
    with out_mp3.open("wb") as audio_file:
        async for chunk in comm.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                audio_file.write(chunk["data"])
            elif ctype == "WordBoundary":
                start_s = float(chunk["offset"]) / 10_000_000.0
                dur_s = float(chunk["duration"]) / 10_000_000.0
                timings.append(
                    {
                        "text": str(chunk["text"]),
                        "start": start_s,
                        "end": start_s + max(0.08, dur_s),
                    }
                )
    return timings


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
    return 10.0


def _group_captions(
    timings: list[dict[str, Any]], words_per_chunk: int = 4
) -> list[dict[str, Any]]:
    """Group word timestamps into punchy 3-4 word dynamic caption phrases."""
    chunks: list[dict[str, Any]] = []
    for i in range(0, len(timings), words_per_chunk):
        group = timings[i : i + words_per_chunk]
        if not group:
            continue
        chunks.append(
            {
                "start": group[0]["start"],
                "end": group[-1]["end"],
                "words": group,
            }
        )
    return chunks


def _draw_dynamic_overlays(
    frame: Image.Image,
    *,
    t: float,
    total_dur: float,
    caption_chunks: list[dict[str, Any]],
    f_cap: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> Image.Image:
    """Draw smooth animated progress bar + word-highlighted live captions."""
    out = frame.copy()
    draw = ImageDraw.Draw(out, "RGBA")

    # Continuous top progress bar
    margin = 64
    bar_w = WIDTH - margin * 2
    draw.rounded_rectangle((margin, 68, margin + bar_w, 80), radius=6, fill=(148, 163, 184, 55))
    frac = min(1.0, max(0.02, t / max(0.1, total_dur)))
    draw.rounded_rectangle(
        (margin, 68, margin + int(bar_w * frac), 80), radius=6, fill=EMERALD_BRIGHT
    )

    # Find active caption chunk
    active_chunk: dict[str, Any] | None = None
    for ch in caption_chunks:
        if ch["start"] - 0.05 <= t <= ch["end"] + 0.25:
            active_chunk = ch
            break

    if active_chunk is not None:
        words = active_chunk["words"]
        full_phrase = " ".join(w["text"] for w in words)
        pb = draw.textbbox((0, 0), full_phrase, font=f_cap)
        pw = pb[2] - pb[0]
        ph = pb[3] - pb[1]
        box_w = min(WIDTH - 96, pw + 72)
        box_x = (WIDTH - box_w) // 2
        box_y = 1435
        draw.rounded_rectangle(
            (box_x, box_y, box_x + box_w, box_y + ph + 54),
            radius=26,
            fill=(15, 23, 42, 235),
            outline=(52, 211, 153, 125),
            width=2,
        )

        # Render each word, highlighting the currently spoken word in emerald bright
        cur_x = (WIDTH - pw) // 2
        text_y = box_y + 22
        space_w = draw.textbbox((0, 0), " ", font=f_cap)[2]
        for w in words:
            wt = w["text"]
            is_active = w["start"] - 0.03 <= t <= w["end"] + 0.08
            color = EMERALD_BRIGHT if is_active else TEXT
            draw.text((cur_x, text_y), wt, font=f_cap, fill=color)
            wb = draw.textbbox((0, 0), wt, font=f_cap)
            cur_x += (wb[2] - wb[0]) + space_w

    return out


def build_video(script_path: Path, output_dir: Path) -> tuple[Path, Path]:
    repo_root = Path(__file__).resolve().parent.parent
    spec = json.loads(script_path.read_text(encoding="utf-8"))
    slug = str(spec["slug"])
    voice = str(spec.get("voice", "es-ES-AlvaroNeural"))
    rate = str(spec.get("rate", "+14%"))
    brand_tag = str(spec.get("brand_tag", "TRACKER SUITE · FISCALTRACKER"))
    cta_footer = str(spec.get("cta_footer", "fiscaltracker.es · 100 % Gratis"))
    slides: list[dict[str, Any]] = list(spec["slides"])

    ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
    output_dir.mkdir(parents=True, exist_ok=True)
    final_mp4 = output_dir / f"{slug}.mp4"
    caption_txt = output_dir / f"{slug}_caption.txt"

    # Build one continuous narration string for fluid, natural pacing
    slide_word_counts: list[int] = []
    narration_parts: list[str] = []
    for sl in slides:
        txt = str(sl["voiceover"]).strip()
        narration_parts.append(txt)
        slide_word_counts.append(max(1, len(txt.split())))
    full_narration = " ".join(narration_parts)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        full_mp3 = tmp_dir / "voice_full.mp3"
        timings = asyncio.run(
            _synthesize_full_tts_with_timings(full_narration, full_mp3, voice=voice, rate=rate)
        )
        total_dur = _probe_duration(ffmpeg_bin, full_mp3) + 0.35

        # Map each slide's start/end time from real word boundaries
        slide_ranges: list[tuple[float, float]] = []
        cursor = 0
        total_words = sum(slide_word_counts)
        for idx, wc in enumerate(slide_word_counts):
            if timings and cursor < len(timings):
                start_t = 0.0 if idx == 0 else timings[cursor]["start"]
                end_idx = min(len(timings) - 1, cursor + wc - 1)
                end_t = total_dur if idx == len(slides) - 1 else timings[end_idx]["end"]
            else:
                start_t = total_dur * (cursor / total_words)
                end_t = total_dur * ((cursor + wc) / total_words)
            slide_ranges.append((start_t, max(start_t + 0.5, end_t)))
            cursor += wc

        base_slides = [
            _render_base_card(
                slide=sl,
                brand_tag=brand_tag,
                cta_footer=cta_footer,
                repo_root=repo_root,
            )
            for sl in slides
        ]
        caption_chunks = _group_captions(timings, words_per_chunk=4)
        f_cap = _load_font(46, bold=True)

        # Stream raw RGB24 frames directly to ffmpeg stdin (fast, zero temp PNG bloat)
        total_frames = math.ceil(total_dur * FPS)
        cmd = [
            ffmpeg_bin,
            "-y",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{WIDTH}x{HEIGHT}",
            "-r",
            str(FPS),
            "-i",
            "-",
            "-i",
            str(full_mp3),
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(final_mp4),
        ]
        proc = subprocess.Popen(  # noqa: S603
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None
        try:
            for f_idx in range(total_frames):
                t = f_idx / FPS
                # Determine active slide
                s_idx = len(slides) - 1
                for i, (_st, en) in enumerate(slide_ranges):
                    if t <= en:
                        s_idx = i
                        break
                st, en = slide_ranges[s_idx]
                local_frac = min(1.0, max(0.0, (t - st) / max(0.2, en - st)))

                # Subtle smooth Ken Burns zoom (1.00 -> 1.035) for dynamic feel
                base = base_slides[s_idx]
                zoom = 1.0 + 0.035 * local_frac
                zw, zh = int(WIDTH * zoom), int(HEIGHT * zoom)
                zoomed = base.resize((zw, zh), Image.Resampling.BILINEAR)
                left = (zw - WIDTH) // 2
                top = (zh - HEIGHT) // 2
                cropped = zoomed.crop((left, top, left + WIDTH, top + HEIGHT))

                frame = _draw_dynamic_overlays(
                    cropped,
                    t=t,
                    total_dur=total_dur,
                    caption_chunks=caption_chunks,
                    f_cap=f_cap,
                )
                proc.stdin.write(frame.tobytes())
        finally:
            proc.stdin.close()

        stderr_out = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"ffmpeg failed ({ret}): {stderr_out[-400:]}")

    caption_content = (
        f"TITLE: {spec['title']}\n\n"
        f"DESCRIPTION:\n{spec['description']}\n\n"
        f"HASHTAGS: {' '.join(spec.get('hashtags', []))}\n"
    )
    caption_txt.write_text(caption_content, encoding="utf-8")
    return final_mp4, caption_txt


def main() -> int:
    parser = argparse.ArgumentParser(description="Build dynamic 9:16 Tracker Suite Short/Reel v2.")
    parser.add_argument("script", type=Path, help="Path to episode JSON script.")
    parser.add_argument("--out", type=Path, default=Path("output"), help="Output directory.")
    args = parser.parse_args()
    mp4, cap = build_video(args.script, args.out)
    print(f"Video v2 generated: {mp4} ({mp4.stat().st_size // 1024} KB)")
    print(f"Caption saved:      {cap}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
