"""Free outside services used to make a video: Pexels stock footage and Microsoft's Edge voices.

Everything here can fail (no internet, a limit reached, a service that changed), so every function
raises AssetError with a plain message and the video builder falls back to something simpler."""
from __future__ import annotations

import asyncio
import concurrent.futures
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import requests

PEXELS_VIDEO_URL = "https://api.pexels.com/v1/videos/search"
PEXELS_PHOTO_URL = "https://api.pexels.com/v1/search"
MAX_DOWNLOAD_BYTES = 40 * 1024 * 1024
CACHE_SECONDS = 3600
_search_cache: dict = {}          # (url, query) -> (time, results); keeps us far below Pexels' limits

VOICES = {
    "English": {"Female": "en-US-AriaNeural", "Male": "en-US-GuyNeural"},
    "Roman Urdu": {"Female": "ur-PK-UzmaNeural", "Male": "ur-PK-AsadNeural"},
    "Urdu (\u0627\u0631\u062f\u0648)": {"Female": "ur-PK-UzmaNeural", "Male": "ur-PK-AsadNeural"},
}


class AssetError(Exception):
    """A friendly message about why an outside service could not be used."""


@dataclass
class StockItem:
    path: Path
    credit: str
    page_url: str


# ---------------------------------------------------------------- Pexels
def _pexels_get(url: str, params: dict, api_key: str, session=None) -> dict:
    key = (url, tuple(sorted(params.items())))
    cached = _search_cache.get(key)
    if cached and time.time() - cached[0] < CACHE_SECONDS:
        return cached[1]
    http = session or requests
    try:
        response = http.get(url, params=params, headers={"Authorization": api_key}, timeout=20)
    except requests.RequestException:
        raise AssetError("Could not reach Pexels (stock footage). Check the internet connection.")
    if response.status_code in (401, 403):
        raise AssetError("Pexels rejected the API key. Check the PEXELS_API_KEY secret.")
    if response.status_code == 429:
        raise AssetError("The free Pexels limit has been reached for now. Try again later.")
    if response.status_code != 200:
        raise AssetError(f"Pexels returned an error ({response.status_code}).")
    try:
        data = response.json()
    except ValueError:
        raise AssetError("Pexels sent an answer that could not be read.")
    _search_cache[key] = (time.time(), data)
    return data


def pick_video_file(video: dict, target_width: int = 720):
    """The best mp4 for a 720-wide portrait video: the smallest file that is at least 720 wide."""
    files = [f for f in video.get("video_files", [])
             if f.get("link") and "mp4" in (f.get("file_type") or "video/mp4")
             and (f.get("width") or 0) > 0 and (f.get("height") or 0) > 0]
    if not files:
        return None
    portrait = [f for f in files if f["height"] >= f["width"]] or files
    wide_enough = sorted((f for f in portrait if f["width"] >= target_width), key=lambda f: f["width"])
    return wide_enough[0] if wide_enough else max(portrait, key=lambda f: f["width"])


def download(url: str, dest: Path, session=None, max_bytes: int = MAX_DOWNLOAD_BYTES) -> Path:
    """Save a file, refusing anything bigger than max_bytes."""
    http = session or requests
    try:
        response = http.get(url, stream=True, timeout=60)
        if response.status_code != 200:
            raise AssetError(f"A download failed ({response.status_code}).")
        size = 0
        with dest.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=65536):
                size += len(chunk)
                if size > max_bytes:
                    raise AssetError("A download was bigger than the allowed size and was skipped.")
                handle.write(chunk)
    except requests.RequestException:
        raise AssetError("A download failed. Check the internet connection.")
    except AssetError:
        dest.unlink(missing_ok=True)
        raise
    if size == 0:
        dest.unlink(missing_ok=True)
        raise AssetError("A download came back empty.")
    return dest


def fetch_stock_video(query: str, api_key: str, workdir: Path, used_ids: set, session=None):
    """A portrait stock clip for the search words, or None if nothing suitable was found."""
    data = _pexels_get(PEXELS_VIDEO_URL, {"query": query, "orientation": "portrait", "per_page": 10, "size": "medium"},
                       api_key, session)
    for video in data.get("videos", []):
        if video.get("id") in used_ids:
            continue
        file = pick_video_file(video)
        if not file:
            continue
        used_ids.add(video.get("id"))
        path = download(file["link"], workdir / f"stock_{video.get('id')}.mp4", session)
        author = (video.get("user") or {}).get("name") or "a Pexels creator"
        return StockItem(path, f"Video by {author} on Pexels", video.get("url", "https://www.pexels.com"))
    return None


def fetch_stock_photo(query: str, api_key: str, workdir: Path, used_ids: set, session=None):
    data = _pexels_get(PEXELS_PHOTO_URL, {"query": query, "orientation": "portrait", "per_page": 10}, api_key, session)
    for photo in data.get("photos", []):
        if photo.get("id") in used_ids:
            continue
        link = (photo.get("src") or {}).get("large") or (photo.get("src") or {}).get("original")
        if not link:
            continue
        used_ids.add(photo.get("id"))
        path = download(link, workdir / f"photo_{photo.get('id')}.jpg", session)
        return StockItem(path, f"Photo by {photo.get('photographer') or 'a Pexels creator'} on Pexels",
                         photo.get("url", "https://www.pexels.com"))
    return None


# ---------------------------------------------------------------- voiceover
def voice_for(language: str, gender: str = "Female") -> str:
    voices = VOICES.get(language) or VOICES["English"]
    return voices.get(gender) or voices["Female"]


async def _edge_save(text: str, voice: str, path: str, rate: str) -> None:
    import edge_tts
    await edge_tts.Communicate(text, voice, rate=rate).save(path)


def synthesize(text: str, voice: str, path: Path, rate: str = "+0%", tts_func=None, timeout: int = 60) -> Path:
    """Speak `text` into an audio file with a free Microsoft voice. tts_func replaces it in tests."""
    if not text.strip():
        raise AssetError("There is nothing to say in this part.")
    try:
        if tts_func:
            tts_func(text, voice, path)
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(asyncio.run, _edge_save(text, voice, str(path), rate)).result(timeout=timeout)
    except ImportError:
        raise AssetError("The voice library (edge-tts) is not installed.")
    except concurrent.futures.TimeoutError:
        raise AssetError("The voice service took too long to answer.")
    except AssetError:
        raise
    except Exception:                                   # the service is unofficial, so expect surprises
        raise AssetError("The free voice service could not be reached or has changed.")
    if not path.exists() or path.stat().st_size < 200:
        raise AssetError("The voice service returned no sound.")
    return path


def media_duration(path: Path, ffmpeg_exe: str) -> float:
    """Length in seconds of an audio or video file (read from ffmpeg's own report)."""
    result = subprocess.run([ffmpeg_exe, "-hide_banner", "-i", str(path)], capture_output=True, text=True, timeout=30)
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr)
    if not match:
        raise AssetError("Could not read the length of a sound file.")
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


# ---------------------------------------------------------------- Roman Urdu -> Urdu script
def urdu_script_prompt(lines: list) -> tuple:
    """(system, user) asking the AI to rewrite Roman Urdu lines in Urdu script, for the Urdu voice."""
    system = ("You convert Roman Urdu (Urdu written in English letters) into correct, natural Urdu script, "
              "the way it would be spoken aloud. Keep brand names, product names and English words that "
              "people say in English (like 'order', 'delivery', 'link') in English letters. Do not translate "
              "or change the meaning. Answer with exactly the same number of lines, each starting with its "
              "number and a full stop, and nothing else.")
    user = "\n".join(f"{i}. {line}" for i, line in enumerate(lines, start=1))
    return system, user


def parse_urdu_lines(text: str, expected: int):
    """The converted lines in order, or None if the answer does not match what was asked."""
    found = {}
    for line in text.splitlines():
        match = re.match(r"\s*(\d+)\s*[.)]\s*(.+)$", line)
        if match:
            found[int(match.group(1))] = match.group(2).strip()
    if sorted(found) != list(range(1, expected + 1)):
        return None
    return [found[i] for i in range(1, expected + 1)]
