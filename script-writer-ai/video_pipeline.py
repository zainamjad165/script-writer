"""From a finished script to a finished video, using only free tools.

Every outside step (voice, stock footage, Urdu conversion) can fail. When one does, the video is still
made without it and the reason goes into `notes` so the person is told, never left with an error."""
from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from prompt import Brief
from video_assets import (AssetError, fetch_stock_photo, fetch_stock_video, media_duration, parse_urdu_lines,
                          synthesize, urdu_script_prompt, voice_for)
from video_plan import assign_sources, final_durations, plan_segments
from video_render import RenderError, default_ffmpeg, render_video

MAX_IMAGES = 6


@dataclass
class VideoRequest:
    text: str
    brief: Brief
    images: list = field(default_factory=list)          # raw bytes of the customer's pictures
    voice: bool = True
    voice_gender: str = "Female"
    captions: bool = True
    stock_key: str = ""
    allow_similar_photo: bool = False
    overrides: dict = field(default_factory=dict)       # segment index -> "My product image" etc.


@dataclass
class VideoResult:
    path: Path
    seconds: float
    credits: list
    notes: list
    plan: list


def describe_source(source: dict) -> str:
    kind = source["type"]
    if kind == "image":
        return f"Your product image {source['image_index'] + 1}"
    if kind == "stock_video":
        return f"Stock video: \u201c{source['query']}\u201d"
    if kind == "stock_photo":
        return f"Stock photo of a similar product: \u201c{source['query']}\u201d (not your product)"
    return "Text card"


def build_plan(request: VideoRequest) -> list:
    """What the video will contain, without making anything. Used to show the plan first."""
    segments = plan_segments(request.text, request.brief)
    sources = assign_sources(segments, request.brief.product, len(request.images[:MAX_IMAGES]),
                             bool(request.stock_key), request.allow_similar_photo, request.overrides)
    return [{"index": i, "time": f"{s.start:g}-{s.end:g}s", "visual": s.visual, "voiceover": s.voiceover,
             "on_screen": s.on_screen, "kind": s.kind, "source": describe_source(src)}
            for i, (s, src) in enumerate(zip(segments, sources))]


def urdu_converter(ai_call):
    """Wrap an AI call (system, user) -> text into a Roman Urdu -> Urdu script converter."""
    def convert(lines: list):
        system, user = urdu_script_prompt(lines)
        try:
            return parse_urdu_lines(ai_call(system, user), len(lines))
        except Exception:
            return None
    return convert


def _texts(segment, captions: bool) -> tuple:
    """(big on-screen text, caption). Plain voiceover scripts only have captions."""
    if segment.on_screen and segment.on_screen != segment.voiceover:
        return segment.on_screen, (segment.voiceover if captions else "")
    return "", (segment.voiceover if captions else "")


def make_video(request: VideoRequest, workdir: Path | None = None, *, session=None, tts=None,
               ffmpeg_exe=None, transliterate=None, progress=None) -> VideoResult:
    owns_workdir = workdir is None
    workdir = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="video_"))
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        return _make_video(request, workdir, session, tts, ffmpeg_exe, transliterate, progress)
    except Exception:
        if owns_workdir:                      # nothing is left behind when it fails
            shutil.rmtree(workdir, ignore_errors=True)
        raise


def _make_video(request, workdir, session, tts, ffmpeg_exe, transliterate, progress) -> VideoResult:
    exe = ffmpeg_exe or default_ffmpeg()
    brief, images = request.brief, request.images[:MAX_IMAGES]
    segments = plan_segments(request.text, brief)
    if not segments:
        raise RenderError("The script has nothing to turn into a video.")
    sources = assign_sources(segments, brief.product, len(images), bool(request.stock_key),
                             request.allow_similar_photo, request.overrides)
    notes, credits = [], []
    say = progress or (lambda fraction, message: None)

    # ---- 1. voiceover (all or nothing, so the sound is never half there)
    voices, lengths = [None] * len(segments), None
    if request.voice:
        say(0.02, "Recording the voiceover")
        speech = [s.voiceover for s in segments]
        if brief.language == "Roman Urdu":
            converted = transliterate(speech) if transliterate else None
            if converted:
                speech = converted
            else:
                speech = None
                notes.append("No voiceover: the Roman Urdu could not be converted to Urdu script for the Urdu "
                             "voice. The video has captions only.")
        if speech:
            try:
                voice_name = voice_for(brief.language, request.voice_gender)
                for i, line in enumerate(speech):
                    if line.strip():
                        voices[i] = synthesize(line, voice_name, workdir / f"voice_{i}.mp3", tts_func=tts)
                lengths = [media_duration(v, exe) if v else 0 for v in voices]
            except AssetError as error:
                voices, lengths = [None] * len(segments), None
                notes.append(f"No voiceover: {error} The video has captions only.")
    durations = final_durations(segments, lengths)

    # ---- 2. pictures and footage (each one falls back to something simpler)
    say(0.2, "Collecting pictures and footage")
    paths = []
    for i, data in enumerate(images):
        paths.append(workdir / f"upload_{i}.bin")
        paths[-1].write_bytes(data)
    used_ids, stock_down = set(), False
    items = []
    for i, (segment, source) in enumerate(zip(segments, sources)):
        bg, bg_path = "card", None
        kind = source["type"]
        if kind == "image":
            bg, bg_path = "image", paths[source["image_index"]]
        elif kind in ("stock_video", "stock_photo") and not stock_down:
            try:
                fetch = fetch_stock_video if kind == "stock_video" else fetch_stock_photo
                found = fetch(source["query"], request.stock_key, workdir, used_ids, session)
                if found:
                    bg, bg_path = ("video" if kind == "stock_video" else "image"), found.path
                    credits.append(found.credit)
                else:
                    notes.append(f"No stock footage found for \u201c{source['query']}\u201d (part {i + 1}).")
            except AssetError as error:
                stock_down = True
                notes.append(f"Stock footage stopped: {error}")
        if bg == "card" and kind in ("stock_video", "stock_photo") and paths:
            bg, bg_path = "image", paths[i % len(paths)]       # fall back to the customer's own pictures
        text, caption = _texts(segment, request.captions)
        items.append({"duration": durations[i], "bg": bg, "bg_path": bg_path, "text": text, "caption": caption,
                      "voice": voices[i], "card_title": brief.product})

    # ---- 3. build it
    result = render_video(items, workdir / "video.mp4", workdir / "parts", ffmpeg_exe=exe,
                          progress=lambda f, m: say(0.35 + 0.65 * f, m))
    plan = [{"time": f"{s.start:g}-{s.end:g}s", "source": describe_source(src), "seconds": durations[i]}
            for i, (s, src) in enumerate(zip(segments, sources))]
    return VideoResult(result.path, result.seconds, sorted(set(credits)), notes, plan)
