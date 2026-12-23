"""Tracker FinTech Suite — Dynamic 9:16 Vertical Video Factory v3 (Mascot + Slide Transitions).

Features:
- Continuous fluid Spanish neural voiceover (edge-tts WordBoundary timestamps).
- Reusable animated Tracker Suite Mascot (alert / explain / happy) with gentle float motion.
- Snappy 0.22s ease-out slide transitions between fast 3-4s scenes + subtle Ken Burns zoom.
- Word-highlighted live captions synchronized to the millisecond + continuous progress bar.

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


def _load_mascot_badge(repo_root: Path, mood: str, size: int = 330) -> Image.Image | None:
    """Load a circular/rounded glowing emerald mascot badge for reuse across videos."""
    path = repo_root / "scripts" / "assets" / f"mascot_{mood}.jpg"
    if not path.exists():
        return None
    raw = Image.open(path).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle((0, 0, size - 1, size - 1), radius=54, fill=255)

    badge = Image.new("RGBA", (size + 16, size + 16), (0, 0, 0, 0))
    bdraw = ImageDraw.Draw(badge)
    bdraw.rounded_rectangle(
        (2, 2, size + 13, size + 13),
        radius=58,
        fill=(11, 17, 32, 255),
        outline=(52, 211, 153, 210),
        width=4,
    )
    badge.paste(raw, (8, 8), mask)
    return badge


def _render_base_card(
    *,
    slide: dict[str, Any],
    brand_tag: str,
    cta_footer: str,
    repo_root: Path,
) -> Image.Image:
    """Render the static Dark FinTech card layout for a scene."""
    img = Image.new("RGB", (WIDTH, HEIGHT), BG_COLOR)
    draw = ImageDraw.Draw(img, "RGBA")

    draw.ellipse((-260, -180, 620, 620), fill=(16, 185, 129, 34))
    draw.ellipse((480, 1220, 1340, 2080), fill=(59, 130, 246, 30))

    # Top brand pill
    f_pill = _load_font(28, bold=True)
    pill_text = brand_tag.upper()
    bbox = draw.textbbox((0, 0), pill_text, font=f_pill)
    pw = (bbox[2] - bbox[0]) + 60
    px = (WIDTH - pw) // 2
    draw.rounded_rectangle(
        (px, 118, px + pw, 180),
        radius=31,
        fill=(16, 185, 129, 34),
        outline=(52, 211, 153, 150),
        width=2,
    )
    draw.text((px + 30, 132), pill_text, font=f_pill, fill=EMERALD_BRIGHT)

    # Card area
    has_mascot = bool(str(slide.get("mascot", "")).strip())
    card_top = 220
    card_bottom = 1015 if has_mascot else 1330
    draw.rounded_rectangle(
        (68, card_top, WIDTH - 68, card_bottom),
        radius=36,
        fill=(17, 24, 39, 238),
        outline=(16, 185, 129, 135) if slide.get("accent") else (148, 163, 184, 64),
        width=3,
    )

    y = card_top + 52
    kicker = str(slide.get("kicker", "")).strip()
    if kicker:
        f_kicker = _load_font(32, bold=True)
        kt = kicker.upper()
        kw = draw.textbbox((0, 0), kt, font=f_kicker)[2]
        draw.text(((WIDTH - kw) // 2, y), kt, font=f_kicker, fill=EMERALD_BRIGHT)
        y += 56

    f_title = _load_font(60, bold=True)
    for line in textwrap.wrap(str(slide.get("headline", "")), width=23):
        lw = draw.textbbox((0, 0), line, font=f_title)[2]
        draw.text(((WIDTH - lw) // 2, y), line, font=f_title, fill=TEXT)
        y += 74

    metric = str(slide.get("metric", "")).strip()
    if metric:
        y += 18
        draw.rounded_rectangle(
            (116, y, WIDTH - 116, y + 132),
            radius=24,
            fill=(16, 185, 129, 30),
            outline=(52, 211, 153, 150),
            width=2,
        )
        f_metric = _load_font(60, bold=True)
        mb = draw.textbbox((0, 0), metric, font=f_metric)
        mx = (WIDTH - (mb[2] - mb[0])) // 2
        draw.text((mx, y + 30), metric, font=f_metric, fill=EMERALD_BRIGHT)
        y += 160

    body = str(slide.get("body", "")).strip()
    if body:
        y += 16
        f_body = _load_font(38, bold=False)
        paragraphs = [p.strip() for p in body.split("\n") if p.strip()]
        for p_idx, para in enumerate(paragraphs):
            if p_idx > 0:
                y += 20
            for line in textwrap.wrap(para, width=34):
                lw = draw.textbbox((0, 0), line, font=f_body)[2]
                draw.text(((WIDTH - lw) // 2, y), line, font=f_body, fill=MUTED)
                y += 50

    image_rel = str(slide.get("image", "")).strip()
    if image_rel:
        shot_path = repo_root / image_rel
        if shot_path.exists():
            shot = Image.open(shot_path).convert("RGB")
            max_w = WIDTH - 240
            max_h = max(200, card_bottom - y - 36)
            shot.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
            sx = (WIDTH - shot.width) // 2
            sy = y + 16
            draw.rounded_rectangle(
                (sx - 6, sy - 6, sx + shot.width + 6, sy + shot.height + 6),
                radius=22,
                outline=(52, 211, 153, 165),
                width=3,
            )
            img.paste(shot, (sx, sy))

    # Bottom CTA pill
    f_cta = _load_font(34, bold=True)
    cb = draw.textbbox((0, 0), cta_footer, font=f_cta)
    cw = (cb[2] - cb[0]) + 80
    cx = (WIDTH - cw) // 2
    draw.rounded_rectangle((cx, 1675, cx + cw, 1756), radius=41, fill=EMERALD)
    draw.text((cx + 40, 1693), cta_footer, font=f_cta, fill=(3, 21, 14))

    return img


async def _synthesize_full_tts_with_timings(
    full_text: str, out_mp3: Path, *, voice: str, rate: str
) -> list[dict[str, Any]]:
    """Synthesize continuous fluid narration and capture exact WordBoundary timestamps."""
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


def _attach_original_punctuation(
    timings: list[dict[str, Any]], full_narration: str
) -> list[dict[str, Any]]:
    """Restore Spanish punctuation (¿ ? ¡ ! , .) stripped by edge-tts WordBoundary."""
    orig_tokens = full_narration.split()
    if not timings or not orig_tokens:
        return timings
    strip_chars = "¿?¡!,.:;\"'()[]"
    aligned: list[dict[str, Any]] = []
    oi = 0
    for item in timings:
        raw_w = str(item["text"])
        norm_w = raw_w.strip(strip_chars).lower()
        chosen = raw_w
        # Look ahead up to 3 original tokens for a match so punctuation is preserved cleanly
        for look in range(3):
            if oi + look < len(orig_tokens):
                cand = orig_tokens[oi + look]
                if cand.strip(strip_chars).lower() == norm_w:
                    chosen = cand
                    oi = oi + look + 1
                    break
        aligned.append({**item, "text": chosen})
    return aligned


def _group_captions(
    timings: list[dict[str, Any]], max_chars: int = 58
) -> list[dict[str, Any]]:
    """Group word timestamps into natural full sentences/phrases preserving punctuation."""
    chunks: list[dict[str, Any]] = []
    current: list[dict[str, Any]] = []
    cur_len = 0
    for w in timings:
        wt = w["text"]
        if current and cur_len + len(wt) + 1 > max_chars:
            chunks.append(
                {"start": current[0]["start"], "end": current[-1]["end"], "words": current}
            )
            current = []
            cur_len = 0
        current.append(w)
        cur_len += len(wt) + 1
        if wt.endswith((".", "?", "!")) or (wt.endswith((",", ":", ";")) and cur_len >= 24):
            chunks.append(
                {"start": current[0]["start"], "end": current[-1]["end"], "words": current}
            )
            current = []
            cur_len = 0
    if current:
        chunks.append({"start": current[0]["start"], "end": current[-1]["end"], "words": current})
    return chunks


def _ease_out_cubic(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1.0 - (1.0 - x) ** 3


def _draw_dynamic_overlays(
    frame: Image.Image,
    *,
    t: float,
    local_t: float,
    total_dur: float,
    mascot: Image.Image | None,
    caption_chunks: list[dict[str, Any]],
    f_cap: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> Image.Image:
    """Draw continuous progress bar, floating animated mascot, and word-synced captions."""
    out = frame.copy()
    draw = ImageDraw.Draw(out, "RGBA")

    # Continuous emerald progress bar
    margin = 64
    bar_w = WIDTH - margin * 2
    draw.rounded_rectangle((margin, 64, margin + bar_w, 76), radius=6, fill=(148, 163, 184, 55))
    frac = min(1.0, max(0.02, t / max(0.1, total_dur)))
    draw.rounded_rectangle(
        (margin, 64, margin + int(bar_w * frac), 76), radius=6, fill=EMERALD_BRIGHT
    )

    # Floating animated Tracker Suite mascot (gentle vertical bob + pop-in on scene start)
    if mascot is not None:
        pop = _ease_out_cubic(local_t / 0.22)
        scale = 0.88 + 0.12 * pop
        mw = max(1, int(mascot.width * scale))
        mh = max(1, int(mascot.height * scale))
        m_img = mascot.resize((mw, mh), Image.Resampling.BILINEAR) if scale < 0.999 else mascot
        bob = int(math.sin(t * 4.5) * 9)
        mx = (WIDTH - mw) // 2
        my = 1048 + bob + int((1.0 - pop) * 28)
        out.paste(m_img, (mx, my), m_img)

    # Live word-highlighted captions
    active_chunk: dict[str, Any] | None = None
    for ch in caption_chunks:
        if ch["start"] - 0.05 <= t <= ch["end"] + 0.25:
            active_chunk = ch
            break

    if active_chunk is not None:
        words = active_chunk["words"]
        max_line_w = WIDTH - 170
        space_w = draw.textbbox((0, 0), " ", font=f_cap)[2]
        lines: list[list[dict[str, Any]]] = []
        cur_line: list[dict[str, Any]] = []
        cur_w = 0
        for w in words:
            ww = draw.textbbox((0, 0), w["text"], font=f_cap)[2]
            if cur_line and cur_w + space_w + ww > max_line_w:
                lines.append(cur_line)
                cur_line = [w]
                cur_w = ww
            else:
                cur_w = ww if not cur_line else cur_w + space_w + ww
                cur_line.append(w)
        if cur_line:
            lines.append(cur_line)

        line_h = 54
        total_text_h = len(lines) * line_h
        box_w = WIDTH - 104
        box_x = 52
        box_y = 1438 if len(lines) <= 2 else 1412
        draw.rounded_rectangle(
            (box_x, box_y, box_x + box_w, box_y + total_text_h + 40),
            radius=26,
            fill=(15, 23, 42, 238),
            outline=(52, 211, 153, 135),
            width=2,
        )
        for li, line_words in enumerate(lines):
            phrase = " ".join(w["text"] for w in line_words)
            lw = draw.textbbox((0, 0), phrase, font=f_cap)[2]
            cur_x = (WIDTH - lw) // 2
            text_y = box_y + 18 + li * line_h
            for w in line_words:
                wt = w["text"]
                is_active = w["start"] - 0.03 <= t <= w["end"] + 0.08
                draw.text(
                    (cur_x, text_y), wt, font=f_cap, fill=EMERALD_BRIGHT if is_active else TEXT
                )
                cur_x += draw.textbbox((0, 0), wt, font=f_cap)[2] + space_w

    return out


def build_video(script_path: Path, output_dir: Path) -> tuple[Path, Path]:
    repo_root = Path(__file__).resolve().parent.parent
    spec = json.loads(script_path.read_text(encoding="utf-8"))
    slug = str(spec["slug"])
    voice = str(spec.get("voice", "es-ES-AlvaroNeural"))
    rate = str(spec.get("rate", "+16%"))
    brand_tag = str(spec.get("brand_tag", "TRACKER SUITE · FISCALTRACKER"))
    cta_footer = str(spec.get("cta_footer", "fiscaltracker.es · 100 % Gratis"))
    slides: list[dict[str, Any]] = list(spec["slides"])

    ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
    output_dir.mkdir(parents=True, exist_ok=True)
    final_mp4 = output_dir / f"{slug}.mp4"
    caption_txt = output_dir / f"{slug}_caption.txt"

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
        timings = _attach_original_punctuation(
            asyncio.run(
                _synthesize_full_tts_with_timings(full_narration, full_mp3, voice=voice, rate=rate)
            ),
            full_narration,
        )
        total_dur = _probe_duration(ffmpeg_bin, full_mp3) + 0.30

        # Map each slide's start/end from real word boundaries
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
            slide_ranges.append((start_t, max(start_t + 0.4, end_t)))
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
        mascot_cache: dict[str, Image.Image | None] = {}
        slide_mascots: list[Image.Image | None] = []
        for sl in slides:
            mood = str(sl.get("mascot", "")).strip().lower()
            if not mood:
                slide_mascots.append(None)
                continue
            if mood not in mascot_cache:
                mascot_cache[mood] = _load_mascot_badge(repo_root, mood)
            slide_mascots.append(mascot_cache[mood])

        caption_chunks = _group_captions(timings, max_chars=56)
        f_cap = _load_font(42, bold=True)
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
                s_idx = len(slides) - 1
                for i, (_st, en) in enumerate(slide_ranges):
                    if t <= en:
                        s_idx = i
                        break
                st, en = slide_ranges[s_idx]
                local_t = max(0.0, t - st)
                local_frac = min(1.0, local_t / max(0.2, en - st))

                # Subtle zoom on current slide
                base = base_slides[s_idx]
                zoom = 1.0 + 0.03 * local_frac
                zw, zh = int(WIDTH * zoom), int(HEIGHT * zoom)
                zoomed = base.resize((zw, zh), Image.Resampling.BILINEAR)
                cur_img = zoomed.crop(
                    ((zw - WIDTH) // 2, (zh - HEIGHT) // 2, (zw + WIDTH) // 2, (zh + HEIGHT) // 2)
                )

                # Snappy 0.22s horizontal slide-in transition from previous scene
                if s_idx > 0 and local_t < 0.22:
                    p = _ease_out_cubic(local_t / 0.22)
                    shift = int((1.0 - p) * WIDTH)
                    comp = base_slides[s_idx - 1].copy()
                    comp.paste(cur_img, (shift, 0))
                    cur_img = comp

                frame = _draw_dynamic_overlays(
                    cur_img,
                    t=t,
                    local_t=local_t,
                    total_dur=total_dur,
                    mascot=slide_mascots[s_idx],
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
    parser = argparse.ArgumentParser(description="Build dynamic 9:16 Tracker Suite Short/Reel v3.")
    parser.add_argument("script", type=Path, help="Path to episode JSON script.")
    parser.add_argument("--out", type=Path, default=Path("output"), help="Output directory.")
    args = parser.parse_args()
    mp4, cap = build_video(args.script, args.out)
    print(f"Video v3 generated: {mp4} ({mp4.stat().st_size // 1024} KB)")
    print(f"Caption saved:      {cap}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
