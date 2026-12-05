import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import video_assets as va
import video_pipeline
from media import info, make_clip, make_picture, make_tone
from prompt import Brief
from video_assets import AssetError
from video_pipeline import MAX_IMAGES, VideoRequest, build_plan, make_video, urdu_converter
from video_render import RenderError, RenderResult

# a short reel (6 seconds) so the real renders stay quick
SHORT = """0-2s
VISUAL: Runner jogs across an open field at sunrise.
VOICEOVER: This field ends most runs.
ON-SCREEN TEXT: FIELD TEST

2-4s
VISUAL: Runner jogs along a busy town street.
VOICEOVER: Not these shoes.
ON-SCREEN TEXT: STAYS GRIPPED

4-6s
VISUAL: A product shot of the trail running shoes with the launch badge.
VOICEOVER: Tap the link in bio.
ON-SCREEN TEXT: 20% OFF"""

PLAIN = "Would your desk survive a workday? Mine never did. Tap the link."


def brief(**kw):
    base = dict(product="Trail running shoes", audience="Runners", qualities=["Grips"], length="15 seconds",
                copy_type="script", format="Shot-by-shot (timestamps)", language="English")
    base.update(kw)
    return Brief(**base)


@pytest.fixture(autouse=True)
def fresh_cache():
    va._search_cache.clear()
    yield
    va._search_cache.clear()


class Resp:
    def __init__(self, status=200, payload=None, body=b""):
        self.status_code, self._payload, self._body = status, payload, body

    def json(self):
        return self._payload

    def iter_content(self, chunk_size=65536):
        yield self._body


class PexelsSession:
    """A pretend Pexels: two portrait videos, one photo, and the files behind them."""

    def __init__(self, clip: bytes, picture: bytes, video_status=200):
        videos = [{"id": i, "url": f"https://www.pexels.com/video/{i}", "user": {"name": name},
                   "video_files": [{"link": f"https://v/{i}.mp4", "file_type": "video/mp4", "width": 720, "height": 1280}]}
                  for i, name in ((11, "Jane"), (12, "Sam"))]
        photos = [{"id": 21, "url": "https://www.pexels.com/photo/21", "photographer": "Ali", "src": {"large": "https://p/21.jpg"}}]
        self.video_status, self.calls = video_status, []
        self.routes = {va.PEXELS_VIDEO_URL: lambda: Resp(video_status, {"videos": videos}),
                       va.PEXELS_PHOTO_URL: lambda: Resp(200, {"photos": photos}),
                       "https://v/11.mp4": lambda: Resp(body=clip), "https://v/12.mp4": lambda: Resp(body=clip),
                       "https://p/21.jpg": lambda: Resp(body=picture)}

    def get(self, url, params=None, headers=None, timeout=None, stream=False):
        self.calls.append(url)
        return self.routes[url]()

    def count(self, url):
        return self.calls.count(url)


@pytest.fixture
def media(tmp_path_factory):
    folder = tmp_path_factory.mktemp("media")
    return {"clip": make_clip(folder / "clip.mp4").read_bytes(), "picture": make_picture(folder / "p.jpg").read_bytes()}


def fake_voice(calls=None):
    def speak(text, voice, path):
        if calls is not None:
            calls.append((text, voice))
        make_tone(path, 1.0)
    return speak


def stub_render(monkeypatch):
    """Skip the slow video building and just record what would have been drawn."""
    captured = {}

    def fake(items, output, workdir, ffmpeg_exe=None, progress=None):
        captured["items"] = items
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"fake video")
        if progress:
            progress(1.0, "Done")
        return RenderResult(output, sum(i["duration"] for i in items))

    monkeypatch.setattr(video_pipeline, "render_video", fake)
    return captured


def test_the_plan_shows_time_words_and_where_each_picture_comes_from():
    request = VideoRequest(SHORT, brief(), images=[b"x"], stock_key="K")
    plan = build_plan(request)
    assert [p["time"] for p in plan] == ["0-2s", "2-4s", "4-6s"]
    assert plan[0]["source"].startswith("Stock video") and plan[2]["source"] == "Your product image 1"
    assert plan[2]["kind"] == "cta" and plan[0]["on_screen"] == "FIELD TEST"
    assert build_plan(VideoRequest("", brief())) == []


def test_at_most_six_pictures_are_used_and_overrides_are_respected(monkeypatch, tmp_path):
    captured = stub_render(monkeypatch)
    request = VideoRequest(SHORT, brief(), images=[b"x"] * 9, voice=False, overrides={0: "My product image", 1: "Text card"})
    make_video(request, tmp_path)
    assert [i["bg"] for i in captured["items"]] == ["image", "card", "image"]
    assert len(list(tmp_path.glob("upload_*.bin"))) == MAX_IMAGES


def test_a_complete_video_is_made_with_pictures_stock_footage_and_a_voice(tmp_path, media):
    session, spoken = PexelsSession(media["clip"], media["picture"]), []
    request = VideoRequest(SHORT, brief(), images=[media["picture"]], voice=True, stock_key="K", captions=True)
    seen = []
    result = make_video(request, tmp_path, session=session, tts=fake_voice(spoken),
                        progress=lambda fraction, message: seen.append(fraction))
    assert result.notes == [] and result.credits == ["Video by Jane on Pexels", "Video by Sam on Pexels"]
    assert result.seconds == pytest.approx(6.0, abs=0.6)
    assert "Audio: aac" in info(result.path) and "720x1280" in info(result.path)
    assert [text for text, voice in spoken] == ["This field ends most runs.", "Not these shoes.", "Tap the link in bio."]
    assert {voice for _, voice in spoken} == {"en-US-AriaNeural"}
    assert [p["source"][:5] for p in result.plan] == ["Stock", "Stock", "Your "]
    assert seen == sorted(seen) and seen[-1] == 1.0


def test_if_the_voice_service_fails_the_video_is_still_made_with_captions(tmp_path, media):
    def broken(text, voice, path):
        raise AssetError("The free voice service could not be reached or has changed.")
    result = make_video(VideoRequest(SHORT, brief(), images=[media["picture"]], voice=True), tmp_path, tts=broken)
    assert result.path.exists() and len(result.notes) == 1
    assert result.notes[0].startswith("No voiceover: The free voice service") and "captions only" in result.notes[0]


def test_one_failed_voice_line_removes_the_voice_everywhere_so_it_is_never_half_there(tmp_path, monkeypatch):
    captured = stub_render(monkeypatch)
    count = {"n": 0}

    def flaky(text, voice, path):
        count["n"] += 1
        if count["n"] == 2:
            raise AssetError("It stopped.")
        make_tone(path, 1.0)
    result = make_video(VideoRequest(SHORT, brief(), voice=True), tmp_path, tts=flaky)
    assert [i["voice"] for i in captured["items"]] == [None, None, None] and "No voiceover" in result.notes[0]


def test_roman_urdu_is_converted_and_read_with_the_urdu_voice(tmp_path, monkeypatch):
    captured, spoken = stub_render(monkeypatch), []
    text = "0-3s\nVISUAL: A street.\nVOICEOVER: Kya aap thak gaye hain?\nON-SCREEN TEXT: THAK GAYE?"
    converter = lambda lines: ["کیا آپ تھک گئے ہیں؟"] * len(lines)
    request = VideoRequest(text, brief(language="Roman Urdu"), voice=True, voice_gender="Male", captions=True)
    make_video(request, tmp_path, tts=fake_voice(spoken), transliterate=converter)
    assert spoken == [("کیا آپ تھک گئے ہیں؟", "ur-PK-AsadNeural")]
    assert captured["items"][0]["caption"] == "Kya aap thak gaye hain?"        # captions stay readable Roman Urdu


def test_roman_urdu_without_a_working_conversion_has_captions_but_no_voice(tmp_path, monkeypatch):
    stub_render(monkeypatch)
    spoken = []
    text = "0-3s\nVISUAL: A street.\nVOICEOVER: Kya aap thak gaye hain?\nON-SCREEN TEXT: X"
    for converter in (None, lambda lines: None):
        result = make_video(VideoRequest(text, brief(language="Roman Urdu"), voice=True), tmp_path,
                            tts=fake_voice(spoken), transliterate=converter)
        assert "could not be converted to Urdu script" in result.notes[0]
    assert spoken == []                                                        # Latin text is never sent to an Urdu voice


def test_urdu_script_is_spoken_directly(tmp_path, monkeypatch):
    stub_render(monkeypatch)
    spoken = []
    text = "0-3s\nVISUAL: Street.\nVOICEOVER: کیا آپ تھک گئے ہیں؟\nON-SCREEN TEXT: کیا؟"
    make_video(VideoRequest(text, brief(language="Urdu (\u0627\u0631\u062f\u0648)"), voice=True), tmp_path, tts=fake_voice(spoken))
    assert spoken[0][1] == "ur-PK-UzmaNeural"


def test_a_stock_footage_problem_is_reported_once_and_falls_back_to_the_customers_pictures(tmp_path, media, monkeypatch):
    captured = stub_render(monkeypatch)
    session = PexelsSession(media["clip"], media["picture"], video_status=429)
    result = make_video(VideoRequest(SHORT, brief(), images=[b"img"], voice=False, stock_key="K"), tmp_path, session=session)
    assert session.count(va.PEXELS_VIDEO_URL) == 1                           # it stopped asking after the first failure
    assert [n for n in result.notes if "Stock footage stopped" in n] and len(result.notes) == 1
    assert [i["bg"] for i in captured["items"]] == ["image", "image", "image"] and result.credits == []


def test_with_nothing_to_show_every_part_is_a_text_card(tmp_path, monkeypatch):
    captured = stub_render(monkeypatch)
    make_video(VideoRequest(SHORT, brief(), voice=False), tmp_path)
    assert [i["bg"] for i in captured["items"]] == ["card"] * 3
    assert captured["items"][0]["card_title"] == "Trail running shoes"


def test_a_similar_stock_photo_is_only_fetched_when_the_person_asks_for_it(tmp_path, media, monkeypatch):
    captured = stub_render(monkeypatch)
    session = PexelsSession(media["clip"], media["picture"])
    make_video(VideoRequest(SHORT, brief(), voice=False, stock_key="K", allow_similar_photo=False), tmp_path, session=session)
    assert session.count(va.PEXELS_PHOTO_URL) == 0 and captured["items"][2]["bg"] == "card"
    result = make_video(VideoRequest(SHORT, brief(), voice=False, stock_key="K", allow_similar_photo=True),
                        tmp_path / "again", session=session)
    assert session.count(va.PEXELS_PHOTO_URL) >= 1 and captured["items"][2]["bg"] == "image"
    assert "Photo by Ali on Pexels" in result.credits


def test_on_screen_text_and_captions_follow_simple_rules(tmp_path, monkeypatch):
    captured = stub_render(monkeypatch)
    make_video(VideoRequest(SHORT, brief(), voice=False, captions=False), tmp_path)
    first = captured["items"][0]
    assert first["text"] == "FIELD TEST" and first["caption"] == ""
    make_video(VideoRequest(SHORT, brief(), voice=False, captions=True), tmp_path / "b")
    assert captured["items"][0]["caption"] == "This field ends most runs."
    make_video(VideoRequest(PLAIN, brief(format="Voiceover only"), voice=False, captions=True), tmp_path / "c")
    assert [(i["text"], i["caption"]) for i in captured["items"]][0] == ("", "Would your desk survive a workday?")
    make_video(VideoRequest(PLAIN, brief(format="Voiceover only"), voice=False, captions=False), tmp_path / "d")
    assert all(i["text"] == "" and i["caption"] == "" for i in captured["items"])


def test_the_voice_makes_a_part_longer_but_never_shorter(tmp_path, monkeypatch):
    captured = stub_render(monkeypatch)
    text = "0-1s\nVISUAL: Street.\nVOICEOVER: A line that the tone will outlast.\nON-SCREEN TEXT: X\n\n1-4s\nVISUAL: Park.\nVOICEOVER: Short.\nON-SCREEN TEXT: Y"
    make_video(VideoRequest(text, brief(), voice=True), tmp_path, tts=lambda t, v, p: make_tone(p, 2.0))
    first, second = [i["duration"] for i in captured["items"]]
    assert first == pytest.approx(2.25, abs=0.1) and first > 2.0              # stretched to fit the voice plus a pause
    assert second == 3.0                                                       # a short line never shrinks its part


def test_an_empty_script_is_refused_politely(tmp_path):
    with pytest.raises(RenderError, match="nothing to turn into a video"):
        make_video(VideoRequest("   ", brief()), tmp_path)


def test_the_work_folder_is_created_when_none_is_given(monkeypatch):
    stub_render(monkeypatch)
    result = make_video(VideoRequest(SHORT, brief(), voice=False))
    assert result.path.exists()


def test_the_urdu_converter_never_raises():
    good = urdu_converter(lambda system, user: "1. ایک\n2. دو")
    assert good(["Aik", "Do"]) == ["ایک", "دو"]
    assert urdu_converter(lambda s, u: "1. ایک")(["Aik", "Do"]) is None            # a line is missing
    assert urdu_converter(lambda s, u: (_ for _ in ()).throw(RuntimeError("limit")))(["Aik"]) is None
