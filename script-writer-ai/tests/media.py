"""Helpers that make small real media files for the video tests (not a test file itself)."""
import os
import subprocess
from pathlib import Path


def ffmpeg() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def bundled_ffmpeg():
    """The ffmpeg program that ships inside the imageio-ffmpeg package (what free hosting will use)."""
    import imageio_ffmpeg
    folder = Path(imageio_ffmpeg.__file__).parent / "binaries"
    for path in folder.glob("ffmpeg-*"):
        if path.suffix not in (".py", ".md") and os.access(path, os.X_OK):
            return str(path)
    return None


def make_tone(path: Path, seconds: float = 2.0) -> Path:
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"sine=frequency=330:duration={seconds}", str(path)], check=True)
    return path


def make_clip(path: Path, seconds: float = 2.0) -> Path:
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size=540x960:rate=25:duration={seconds}", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


def make_picture(path: Path, size=(1600, 1000)) -> Path:
    from PIL import Image, ImageDraw
    image = Image.new("RGB", size, (235, 238, 242))
    ImageDraw.Draw(image).rectangle((size[0] * 0.4, size[1] * 0.1, size[0] * 0.6, size[1] * 0.9), fill=(30, 90, 160))
    image.save(path)
    return path


def info(path: Path) -> str:
    return subprocess.run([ffmpeg(), "-hide_banner", "-i", str(path)], capture_output=True, text=True).stderr


def frame(video: Path, at: float, out: Path) -> Path:
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-ss", str(at), "-i", str(video), "-frames:v", "1",
                    str(out)], check=True)
    return out
