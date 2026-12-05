import re
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageStat

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import video_render as vr
from media import bundled_ffmpeg, ffmpeg, frame, info, make_clip, make_picture, make_tone
from video_render import (RenderError, card_png, has_arabic_script, prepare_image, render_video, shape_text,
                          text_overlay_png, wrap_lines)

URDU = "کیا آپ کی بوتل ٹھنڈی رہتی ہے؟"


def test_urdu_is_recognised_and_reshaped_but_english_is_left_alone():
    assert has_arabic_script(URDU) and not has_arabic_script("Hello 123")
    assert shape_text("Hello") == "Hello"
    shaped = shape_text(URDU)
    assert shaped != URDU and len(shaped) >= len(URDU) - 3       # letters joined into connected forms


def test_long_text_wraps_within_the_width_in_both_scripts():
    lines = wrap_lines("This is a fairly long line of on screen text for a reel", 60, 400)
    assert len(lines) >= 2 and " ".join(lines) == "This is a fairly long line of on screen text for a reel"
    urdu_lines = wrap_lines(URDU * 2, 60, 400)
    assert len(urdu_lines) >= 2 and all(has_arabic_script(line) for line in urdu_lines)
    assert wrap_lines("", 60, 400) == []


def alpha_rows(png: Path):
    """Which vertical bands (top, middle, lower) contain drawn pixels."""
    alpha = Image.open(png).getchannel("A")
    h = alpha.height
    return [alpha.crop((0, int(h * a), alpha.width, int(h * b))).getbbox() is not None
            for a, b in ((0, 0.35), (0.35, 0.62), (0.62, 1))]


def test_the_text_picture_is_transparent_with_text_in_the_right_places(tmp_path):
    assert text_overlay_png("", "  ", tmp_path / "none.png") is None
    both = text_overlay_png("WET ROCK TEST", "This rock ends most trail runs.", tmp_path / "both.png")
    assert Image.open(both).size == (720, 1280) and Image.open(both).mode == "RGBA"
    assert alpha_rows(both) == [False, True, True]                  # big text in the middle, caption lower
    only_caption = text_overlay_png("", "A caption only", tmp_path / "cap.png")
    assert alpha_rows(only_caption) == [False, False, True]
    urdu = text_overlay_png(URDU, "", tmp_path / "urdu.png")
    assert alpha_rows(urdu) == [False, True, False]


def test_very_long_text_still_fits_inside_the_frame(tmp_path):
    png = text_overlay_png("word " * 80, "caption " * 80, tmp_path / "long.png")
    bbox = Image.open(png).getchannel("A").getbbox()
    assert bbox[0] >= 0 and bbox[2] <= 720 and bbox[3] <= 1280


def test_text_cards_are_vertical_coloured_and_vary(tmp_path):
    a, b = card_png("Trail running shoes", 0, tmp_path / "a.jpg"), card_png("", 1, tmp_path / "b.jpg")
    assert Image.open(a).size == (1080, 1920)
    assert ImageStat.Stat(Image.open(a)).mean != ImageStat.Stat(Image.open(b)).mean


def test_a_customers_picture_is_cropped_to_fill_a_vertical_frame(tmp_path):
    source = make_picture(tmp_path / "wide.jpg")
    out = prepare_image(source, tmp_path / "ready.jpg")
    assert Image.open(out).size == (1080, 1920)
    assert prepare_image(source.read_bytes(), tmp_path / "from_bytes.jpg").exists()


def test_pictures_that_are_unsafe_or_unreadable_are_refused(tmp_path, monkeypatch):
    with pytest.raises(RenderError, match="not a picture"):
        prepare_image(b"definitely not an image", tmp_path / "x.jpg")
    with pytest.raises(RenderError, match="bigger than 10 MB"):
        prepare_image(b"0" * (10 * 1024 * 1024 + 1), tmp_path / "x.jpg")
    monkeypatch.setattr(vr, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(RenderError, match="too large in pixels"):
        prepare_image(make_picture(tmp_path / "big.png", (50, 50)), tmp_path / "x.jpg")


def exes():
    found = [("system", ffmpeg())]
    if bundled_ffmpeg():
        found.append(("bundled", bundled_ffmpeg()))
    return found


@pytest.mark.parametrize("label,exe", exes())
def test_a_real_vertical_video_with_sound_is_made(tmp_path, label, exe):
    picture, clip, voice = make_picture(tmp_path / "p.jpg"), make_clip(tmp_path / "c.mp4"), make_tone(tmp_path / "v.mp3", 2.4)
    items = [
        {"duration": 3.0, "bg": "image", "bg_path": picture, "text": "WET ROCK TEST", "caption": "This rock ends most runs.", "voice": voice},
        {"duration": 3.0, "bg": "video", "bg_path": clip, "text": URDU, "caption": "", "voice": None},
        {"duration": 2.0, "bg": "card", "bg_path": None, "text": "20% OFF", "caption": "Tap the link", "card_title": "Trail shoes", "voice": None},
    ]
    seen = []
    result = render_video(items, tmp_path / "out.mp4", tmp_path / "work", ffmpeg_exe=exe,
                          progress=lambda fraction, message: seen.append(fraction))
    report = info(result.path)
    assert result.seconds == pytest.approx(8.0, abs=0.4)
    assert re.search(r"Video: h264.*, 720x1280", report) and "Audio: aac" in report
    assert result.path.stat().st_size > 20_000
    assert seen == sorted(seen) and seen[-1] == 1.0
    # pictures really appear: the picture part is not flat, the card part is not black
    assert ImageStat.Stat(Image.open(frame(result.path, 1.5, tmp_path / "f1.png")).convert("L")).stddev[0] > 8
    assert ImageStat.Stat(Image.open(frame(result.path, 7.0, tmp_path / "f3.png")).convert("L")).mean[0] > 25


def test_a_voiceover_longer_than_its_part_is_cut_not_overflowing(tmp_path):
    clip, voice = make_clip(tmp_path / "c.mp4"), make_tone(tmp_path / "v.mp3", 5.0)
    result = render_video([{"duration": 2.0, "bg": "video", "bg_path": clip, "text": "", "caption": "", "voice": voice}],
                          tmp_path / "o.mp4", tmp_path / "w")
    assert result.seconds == pytest.approx(2.0, abs=0.4)


def test_bad_input_gives_a_plain_error_not_a_crash(tmp_path):
    with pytest.raises(RenderError, match="nothing to put"):
        render_video([], tmp_path / "o.mp4", tmp_path / "w")
    (tmp_path / "broken.jpg").write_bytes(b"junk")
    with pytest.raises(RenderError, match="not a picture"):
        render_video([{"duration": 2, "bg": "image", "bg_path": tmp_path / "broken.jpg"}], tmp_path / "o.mp4", tmp_path / "w")
    with pytest.raises(RenderError, match="could not be started"):
        render_video([{"duration": 2, "bg": "card", "bg_path": None}], tmp_path / "o.mp4", tmp_path / "w2",
                     ffmpeg_exe=str(tmp_path / "no-such-ffmpeg"))


def test_a_slow_or_failing_video_tool_is_reported(tmp_path, monkeypatch):
    def too_slow(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 1)
    monkeypatch.setattr(vr.subprocess, "run", too_slow)
    with pytest.raises(RenderError, match="took too long"):
        render_video([{"duration": 2, "bg": "card", "bg_path": None}], tmp_path / "o.mp4", tmp_path / "w")

    class Failed:
        returncode, stderr = 1, "Invalid argument " * 50

    monkeypatch.setattr(vr.subprocess, "run", lambda *a, **k: Failed())
    with pytest.raises(RenderError, match="The video tool failed"):
        render_video([{"duration": 2, "bg": "card", "bg_path": None}], tmp_path / "o2.mp4", tmp_path / "w2")
