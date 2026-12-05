"""Draws and assembles the video with free tools only: Pillow for text and pictures, ffmpeg for video.

Vertical 720x1280 (Reels, Shorts, TikTok), H.264 + AAC, so it plays everywhere. Text is drawn with
Pillow (not ffmpeg) so Urdu letters are joined and ordered correctly on any computer."""
from __future__ import annotations

import io
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from video_assets import media_duration

W, H, FPS = 720, 1280, 30
FONT_DIR = Path(__file__).parent / "assets" / "fonts"
LATIN_FONT = FONT_DIR / "DejaVuSans-Bold.ttf"
URDU_FONT = FONT_DIR / "NotoNaskhArabic-Bold.ttf"
ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF]")
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_PIXELS = 40_000_000
CARD_COLORS = [((18, 52, 86), (40, 110, 160)), ((12, 70, 62), (36, 140, 120)),
               ((70, 30, 80), (140, 70, 150)), ((40, 40, 48), (96, 96, 110))]


class RenderError(Exception):
    """A plain-language reason the video could not be made."""


@dataclass
class RenderResult:
    path: Path
    seconds: float


# ---------------------------------------------------------------- text drawing
def has_arabic_script(text: str) -> bool:
    return bool(ARABIC_RE.search(text or ""))


def shape_text(line: str) -> str:
    """Join Urdu/Arabic letters and put them in reading order. English passes through untouched."""
    if not has_arabic_script(line):
        return line
    import arabic_reshaper
    from bidi.algorithm import get_display
    return get_display(arabic_reshaper.reshape(line))


def _font(text: str, size: int) -> ImageFont.FreeTypeFont:
    path = URDU_FONT if has_arabic_script(text) else LATIN_FONT
    return ImageFont.truetype(str(path), size, layout_engine=ImageFont.Layout.BASIC)


def wrap_lines(text: str, size: int, max_width: int) -> list:
    font = _font(text, size)
    lines, current = [], ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if font.getlength(shape_text(candidate)) <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    return lines + ([current] if current else [])


def _fit(text: str, sizes: tuple, max_width: int, max_lines: int) -> tuple:
    for size in sizes:
        lines = wrap_lines(text, size, max_width)
        if len(lines) <= max_lines:
            return size, lines
    return sizes[-1], wrap_lines(text, sizes[-1], max_width)[:max_lines]


def _draw_block(draw: ImageDraw.ImageDraw, lines: list, size: int, center_y: int, boxed: bool) -> None:
    font = _font(" ".join(lines), size)
    ascent, descent = font.getmetrics()
    line_height = int((ascent + descent) * 1.12)
    widths = [font.getlength(shape_text(line)) for line in lines]
    block_h = line_height * len(lines)
    top = center_y - block_h // 2
    if boxed:
        pad = 26
        left, right = W / 2 - max(widths) / 2 - pad, W / 2 + max(widths) / 2 + pad
        draw.rounded_rectangle((left, top - pad, right, top + block_h + pad), radius=28, fill=(0, 0, 0, 165))
    for i, line in enumerate(lines):
        draw.text((W / 2, top + i * line_height), shape_text(line), font=_font(line, size), fill="white",
                  anchor="ma", stroke_width=0 if boxed else 3, stroke_fill="black")


def text_overlay_png(on_screen: str, caption: str, path: Path):
    """A transparent picture holding the on-screen text (middle) and the captions (lower). None if empty."""
    on_screen, caption = (on_screen or "").strip(), (caption or "").strip()
    if not on_screen and not caption:
        return None
    image = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if on_screen:
        size, lines = _fit(on_screen, (66, 58, 50, 44), W - 120, 3)
        _draw_block(draw, lines, size, int(H * 0.50), boxed=True)
    if caption:
        size, lines = _fit(caption, (40, 36, 32), W - 100, 4)
        _draw_block(draw, lines, size, int(H * 0.73), boxed=False)
    image.save(path)
    return path


def card_png(title: str, index: int, path: Path) -> Path:
    """A plain coloured background (used when there is nothing better to show), with the product name."""
    top, bottom = CARD_COLORS[index % len(CARD_COLORS)]
    image = Image.new("RGB", (1080, 1920), top)
    gradient = ImageDraw.Draw(image)
    for y in range(1920):
        mix = y / 1919
        gradient.line([(0, y), (1080, y)], fill=tuple(int(top[c] + (bottom[c] - top[c]) * mix) for c in range(3)))
    if (title or "").strip():
        size, lines = _fit(title.strip(), (84, 72, 60), 900, 3)
        font = _font(" ".join(lines), size)
        line_height = int(sum(font.getmetrics()) * 1.12)
        for i, line in enumerate(lines):
            gradient.text((540, 330 + i * line_height), shape_text(line), font=_font(line, size),
                          fill=(255, 255, 255), anchor="ma")
    image.save(path, quality=92)
    return path


def prepare_image(data, dest: Path) -> Path:
    """Crop a customer's picture to fill a vertical frame. Refuses files that are not safe pictures."""
    raw = Path(data).read_bytes() if isinstance(data, (str, Path)) else bytes(data)
    if len(raw) > MAX_IMAGE_BYTES:
        raise RenderError("A picture is bigger than 10 MB. Please use a smaller one.")
    try:
        probe = Image.open(io.BytesIO(raw))
        if probe.width * probe.height > MAX_IMAGE_PIXELS:
            raise RenderError("A picture is too large in pixels. Please use a smaller one.")
        image = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
    except RenderError:
        raise
    except Exception:
        raise RenderError("One of the files is not a picture that can be read (use JPG, PNG or WebP).")
    ImageOps.fit(image, (1080, 1920), method=Image.Resampling.LANCZOS).save(dest, quality=90)
    return dest


# ---------------------------------------------------------------- ffmpeg
def default_ffmpeg() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise RenderError("The video tool (imageio-ffmpeg) is not installed.")


def _run(exe: str, args: list, timeout: int = 240) -> None:
    command = [exe, "-y", "-hide_banner", "-loglevel", "error", *map(str, args)]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RenderError("Making the video took too long. Try a shorter script or fewer segments.")
    except OSError:
        raise RenderError("The video tool could not be started on this computer.")
    if result.returncode != 0:
        raise RenderError("The video tool failed: " + (result.stderr or "unknown error").strip()[-300:])


def _segment(exe: str, item: dict, overlay, out: Path) -> None:
    duration = max(float(item["duration"]), 0.5)
    frames = max(int(round(duration * FPS)), 1)
    args, label = [], "[bg]"
    if item["bg"] == "video":
        args += ["-stream_loop", "-1", "-i", item["bg_path"]]
        chain = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                 f"fps={FPS},setsar=1,format=yuv420p[bg]")
    else:                                                    # a picture: slow zoom in, like a camera move
        args += ["-i", item["bg_path"]]
        step = 0.18 / frames
        chain = (f"[0:v]zoompan=z='1+{step:.7f}*on':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                 f":d={frames}:s={W}x{H}:fps={FPS},setsar=1,format=yuv420p[bg]")
    if overlay:
        args += ["-loop", "1", "-framerate", FPS, "-i", overlay]
        chain += f";[bg][1:v]overlay=0:0:format=auto,format=yuv420p[v]"
        label = "[v]"
    _run(exe, [*args, "-filter_complex", chain, "-map", label, "-frames:v", frames, "-t", f"{duration:.3f}",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p", "-r", FPS,
               "-an", out])


def _audio_segment(exe: str, voice, duration: float, out: Path) -> None:
    if voice:
        _run(exe, ["-i", voice, "-af", f"apad=whole_dur={duration:.3f}", "-t", f"{duration:.3f}",
                   "-ar", 44100, "-ac", 1, out])
    else:
        _run(exe, ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", f"{duration:.3f}", out])


def _concat(exe: str, parts: list, out: Path, workdir: Path, name: str) -> None:
    listing = workdir / f"{name}.txt"
    listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    _run(exe, ["-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", out])


def render_video(items: list, output: Path, workdir: Path, ffmpeg_exe=None, progress=None) -> RenderResult:
    """items: [{'duration', 'bg': 'image'|'video'|'card', 'bg_path', 'text', 'caption', 'voice', 'card_title'}]"""
    if not items:
        raise RenderError("There is nothing to put in the video.")
    exe = ffmpeg_exe or default_ffmpeg()
    workdir.mkdir(parents=True, exist_ok=True)
    video_parts, audio_parts = [], []
    for i, item in enumerate(items):
        if progress:
            progress(i / (len(items) + 1), f"Building part {i + 1} of {len(items)}")
        item = dict(item)
        if item["bg"] == "card":
            item["bg_path"] = card_png(item.get("card_title", ""), i, workdir / f"card_{i}.jpg")
        elif item["bg"] == "image":
            item["bg_path"] = prepare_image(item["bg_path"], workdir / f"image_{i}.jpg")
        overlay = text_overlay_png(item.get("text", ""), item.get("caption", ""), workdir / f"text_{i}.png")
        video_parts.append(workdir / f"seg_{i}.mp4")
        _segment(exe, item, overlay, video_parts[-1])
        audio_parts.append(workdir / f"audio_{i}.wav")
        _audio_segment(exe, item.get("voice"), float(item["duration"]), audio_parts[-1])
    if progress:
        progress(len(items) / (len(items) + 1), "Joining everything together")
    video_all, audio_all = workdir / "video_all.mp4", workdir / "audio_all.wav"
    _concat(exe, video_parts, video_all, workdir, "video_list")
    _concat(exe, audio_parts, audio_all, workdir, "audio_list")
    output.parent.mkdir(parents=True, exist_ok=True)
    _run(exe, ["-i", video_all, "-i", audio_all, "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-ar", 44100,
               "-shortest", "-movflags", "+faststart", output])
    if progress:
        progress(1.0, "Done")
    return RenderResult(output, media_duration(output, exe))
