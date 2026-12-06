import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import video_assets as va
from media import make_tone
from video_assets import (AssetError, download, fetch_stock_photo, fetch_stock_video, media_duration,
                          parse_urdu_lines, pick_video_file, synthesize, urdu_script_prompt, voice_for)


@pytest.fixture(autouse=True)
def fresh_cache():
    va._search_cache.clear()
    yield
    va._search_cache.clear()


class Resp:
    def __init__(self, status=200, payload=None, body=b""):
        self.status_code, self._payload, self._body = status, payload, body

    def json(self):
        if self._payload is None:
            raise ValueError("not json")
        return self._payload

    def iter_content(self, chunk_size=65536):
        for i in range(0, len(self._body), chunk_size):
            yield self._body[i:i + chunk_size]


class Session:
    """Answers Pexels searches and file downloads without any network."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, params=None, headers=None, timeout=None, stream=False):
        self.calls.append((url, params, headers))
        answer = self.routes[url]
        if isinstance(answer, Exception):
            raise answer
        return answer


def video(vid, name="Jane", files=None):
    files = files if files is not None else [
        {"link": f"https://v/{vid}_hd.mp4", "file_type": "video/mp4", "width": 1080, "height": 1920},
        {"link": f"https://v/{vid}_sd.mp4", "file_type": "video/mp4", "width": 540, "height": 960}]
    return {"id": vid, "url": f"https://www.pexels.com/video/{vid}", "user": {"name": name}, "video_files": files}


def test_the_search_asks_for_portrait_videos_with_the_key(tmp_path):
    s = Session({va.PEXELS_VIDEO_URL: Resp(payload={"videos": [video(1)]}), "https://v/1_hd.mp4": Resp(body=b"x" * 500)})
    fetch_stock_video("runner stream", "MY-KEY", tmp_path, set(), s)
    url, params, headers = s.calls[0]
    assert url == va.PEXELS_VIDEO_URL and params["query"] == "runner stream" and params["orientation"] == "portrait"
    assert headers == {"Authorization": "MY-KEY"}


def test_the_best_file_is_the_smallest_one_wide_enough():
    assert pick_video_file(video(1))["link"].endswith("1_hd.mp4")
    only_small = video(2, files=[{"link": "a.mp4", "file_type": "video/mp4", "width": 400, "height": 700},
                                 {"link": "b.mp4", "file_type": "video/mp4", "width": 540, "height": 960}])
    assert pick_video_file(only_small)["link"] == "b.mp4"                       # none wide enough: the largest
    landscape = video(3, files=[{"link": "l.mp4", "file_type": "video/mp4", "width": 1920, "height": 1080}])
    assert pick_video_file(landscape)["link"] == "l.mp4"                        # better than nothing
    assert pick_video_file(video(4, files=[])) is None
    assert pick_video_file(video(5, files=[{"link": "x.webm", "file_type": "video/webm", "width": 800, "height": 900}])) is None


def test_a_stock_video_is_downloaded_credited_and_not_reused(tmp_path):
    s = Session({va.PEXELS_VIDEO_URL: Resp(payload={"videos": [video(1, "Jane"), video(2, "Sam")]}),
                 "https://v/1_hd.mp4": Resp(body=b"a" * 900), "https://v/2_hd.mp4": Resp(body=b"b" * 900)})
    used = set()
    first = fetch_stock_video("runner", "K", tmp_path, used, s)
    second = fetch_stock_video("runner", "K", tmp_path, used, s)
    assert first.credit == "Video by Jane on Pexels" and first.path.read_bytes() == b"a" * 900
    assert second.credit == "Video by Sam on Pexels" and used == {1, 2}
    assert fetch_stock_video("runner", "K", tmp_path, used, s) is None            # nothing unused is left


def test_searches_are_cached_so_the_free_limit_lasts(tmp_path):
    s = Session({va.PEXELS_VIDEO_URL: Resp(payload={"videos": [video(1), video(2)]}),
                 "https://v/1_hd.mp4": Resp(body=b"x" * 500), "https://v/2_hd.mp4": Resp(body=b"x" * 500)})
    fetch_stock_video("runner", "K", tmp_path, set(), s)
    fetch_stock_video("runner", "K", tmp_path, set(), s)
    assert sum(1 for c in s.calls if c[0] == va.PEXELS_VIDEO_URL) == 1


def test_a_stock_photo_is_credited_to_the_photographer(tmp_path):
    photos = {"photos": [{"id": 9, "url": "https://www.pexels.com/photo/9", "photographer": "Ali",
                          "src": {"large": "https://p/9.jpg"}}]}
    s = Session({va.PEXELS_PHOTO_URL: Resp(payload=photos), "https://p/9.jpg": Resp(body=b"j" * 700)})
    item = fetch_stock_photo("steel bottle", "K", tmp_path, set(), s)
    assert item.credit == "Photo by Ali on Pexels" and item.path.name == "photo_9.jpg"


@pytest.mark.parametrize("status,needle", [(401, "rejected the API key"), (403, "rejected the API key"),
                                           (429, "limit has been reached"), (500, "returned an error")])
def test_pexels_problems_give_plain_messages(status, needle, tmp_path):
    with pytest.raises(AssetError, match=needle):
        fetch_stock_video("x", "K", tmp_path, set(), Session({va.PEXELS_VIDEO_URL: Resp(status)}))


def test_unreadable_answers_and_a_missing_connection_are_handled(tmp_path):
    with pytest.raises(AssetError, match="could not be read"):
        fetch_stock_video("x", "K", tmp_path, set(), Session({va.PEXELS_VIDEO_URL: Resp(200, payload=None)}))
    with pytest.raises(AssetError, match="Could not reach Pexels"):
        fetch_stock_video("y", "K", tmp_path, set(), Session({va.PEXELS_VIDEO_URL: requests.ConnectionError()}))


def test_no_results_means_none_not_an_error(tmp_path):
    assert fetch_stock_video("zzz", "K", tmp_path, set(), Session({va.PEXELS_VIDEO_URL: Resp(payload={"videos": []})})) is None


def test_downloads_are_size_limited_and_cleaned_up(tmp_path):
    s = Session({"https://v/big": Resp(body=b"x" * 5000), "https://v/empty": Resp(body=b""),
                 "https://v/bad": Resp(404), "https://v/down": requests.ConnectionError()})
    with pytest.raises(AssetError, match="bigger than the allowed size"):
        download("https://v/big", tmp_path / "big.mp4", s, max_bytes=1000)
    assert not (tmp_path / "big.mp4").exists()                                   # the partial file is removed
    with pytest.raises(AssetError, match="came back empty"):
        download("https://v/empty", tmp_path / "e.mp4", s)
    with pytest.raises(AssetError, match="failed \\(404\\)"):
        download("https://v/bad", tmp_path / "b.mp4", s)
    with pytest.raises(AssetError, match="Check the internet"):
        download("https://v/down", tmp_path / "d.mp4", s)


def test_each_language_has_a_voice_and_unknown_ones_fall_back_to_english():
    assert voice_for("English", "Female") == "en-US-AriaNeural" and voice_for("English", "Male") == "en-US-GuyNeural"
    assert voice_for("Roman Urdu", "Male") == "ur-PK-AsadNeural" and voice_for("Urdu (\u0627\u0631\u062f\u0648)") == "ur-PK-UzmaNeural"
    assert voice_for("Klingon", "Female") == "en-US-AriaNeural" and voice_for("English", "Robot") == "en-US-AriaNeural"


def test_a_voiceover_is_written_to_a_file(tmp_path):
    def speak(text, voice, path):
        path.write_bytes(b"audio" * 100)
        speak.heard = (text, voice)
    out = synthesize("Hello there", "en-US-AriaNeural", tmp_path / "v.mp3", tts_func=speak)
    assert out.exists() and speak.heard == ("Hello there", "en-US-AriaNeural")


def test_voice_problems_become_plain_messages(tmp_path):
    def run(func, text="Hi"):
        return synthesize(text, "v", tmp_path / "x.mp3", tts_func=func)

    with pytest.raises(AssetError, match="nothing to say"):
        run(lambda *a: None, text="   ")
    with pytest.raises(AssetError, match="not installed"):
        run(lambda *a: (_ for _ in ()).throw(ImportError()))
    with pytest.raises(AssetError, match="could not be reached or has changed"):
        run(lambda *a: (_ for _ in ()).throw(RuntimeError("403")))
    with pytest.raises(AssetError, match="returned no sound"):
        run(lambda text, voice, path: path.write_bytes(b"x"))
    with pytest.raises(AssetError, match="custom message"):
        run(lambda *a: (_ for _ in ()).throw(AssetError("custom message")))


def test_the_real_voice_code_runs_in_its_own_thread_and_writes_the_file(tmp_path, monkeypatch):
    seen = {}

    async def fake_service(text, voice, path, rate):          # stands in for Microsoft's service only
        seen["call"] = (text, voice, rate)
        Path(path).write_bytes(b"audio" * 100)

    monkeypatch.setattr(va, "_edge_save", fake_service)
    out = synthesize("Hello", "en-US-AriaNeural", tmp_path / "real.mp3", rate="+10%")
    assert out.exists() and seen["call"] == ("Hello", "en-US-AriaNeural", "+10%")


def test_a_voice_service_that_cannot_be_reached_gives_a_plain_message(tmp_path, monkeypatch):
    async def offline(text, voice, path, rate):
        raise OSError("no internet")

    monkeypatch.setattr(va, "_edge_save", offline)
    with pytest.raises(AssetError, match="could not be reached or has changed"):
        synthesize("Hello", "en-US-AriaNeural", tmp_path / "real.mp3")


def test_the_real_voice_service_is_never_contacted_by_the_tests(tmp_path):
    # Even if the voice library itself is used, the test guards stop it before anything leaves the computer.
    with pytest.raises(AssetError, match="could not be reached or has changed"):
        synthesize("Hello", "en-US-AriaNeural", tmp_path / "blocked.mp3")


def test_the_length_of_a_sound_is_read_from_the_file(tmp_path):
    from media import ffmpeg
    tone = make_tone(tmp_path / "t.mp3", 2.4)
    assert media_duration(tone, ffmpeg()) == pytest.approx(2.4, abs=0.15)
    junk = tmp_path / "junk.mp3"
    junk.write_text("not audio")
    with pytest.raises(AssetError, match="Could not read the length"):
        media_duration(junk, ffmpeg())


def test_the_urdu_conversion_prompt_numbers_the_lines_and_protects_english_words():
    system, user = urdu_script_prompt(["Kya aap thak gaye?", "Abhi order karein."])
    assert user == "1. Kya aap thak gaye?\n2. Abhi order karein."
    assert "Urdu script" in system and "exactly the same number of lines" in system and "brand names" in system


def test_the_converted_lines_are_read_back_in_order_or_rejected():
    good = "1. کیا آپ تھک گئے؟\n2) ابھی order کریں۔"
    assert parse_urdu_lines(good, 2) == ["کیا آپ تھک گئے؟", "ابھی order کریں۔"]
    assert parse_urdu_lines("2. دو\n1. ایک", 2) == ["ایک", "دو"]                  # order is restored
    assert parse_urdu_lines("1. ایک", 2) is None                                  # a line is missing
    assert parse_urdu_lines("here are your lines: none", 1) is None
    assert parse_urdu_lines("1. ایک\n3. تین", 2) is None
