"""Book2Slides' local PowerPoint-to-video worker."""
import argparse
from hashlib import sha256
import importlib.util
import json
from math import ceil
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from urllib.request import urlopen
import wave

from b2s_progress import emit

VERSION_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
ASSETS = {
    "kokoro-v1.0.onnx": "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
FPS = 30


def models_dir():
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share")
    return data/"book2slides"/"kokoro-v1.0"


def checksum(path):
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024**2), b""):
            digest.update(block)
    return digest.hexdigest()


def install_models():
    target = models_dir()
    target.mkdir(parents=True, exist_ok=True)
    for name, expected in ASSETS.items():
        path = target/name
        if path.is_file() and checksum(path) == expected:
            continue
        with tempfile.TemporaryDirectory(dir=target) as temporary:
            staged = Path(temporary)/name
            print(f"Downloading {name}", flush=True)
            with urlopen(VERSION_URL+name, timeout=90) as source, staged.open("wb") as dest:
                shutil.copyfileobj(source, dest)
            if checksum(staged) != expected:
                raise ValueError(f"Checksum mismatch for {name}.")
            staged.replace(path)


def setup_voice():
    if importlib.util.find_spec("kokoro_onnx") is None:
        raise ValueError("Standalone narration requires Kokoro. Run ./install.sh --with-video.")
    paths = [models_dir()/name for name in ASSETS]
    if any(not path.is_file() for path in paths):
        raise ValueError("Kokoro models are missing. Run ./install.sh --with-video.")
    import onnxruntime
    onnxruntime.disable_telemetry_events()
    from kokoro_onnx import Kokoro
    return Kokoro(*(str(path) for path in paths))


def stamp(sample, rate):
    milliseconds = round(sample*1000/rate)
    seconds, ms = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def chunks(text):
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text.strip()):
        words = sentence.split()
        for i in range(0, len(words), 24):
            yield " ".join(words[i:i+24])


def command(args, timeout=300, env=None):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout, env=env)
    if result.returncode:
        details = result.stderr.strip() or result.stdout.strip() or f"exit {result.returncode}"
        raise ValueError(f"{Path(args[0]).name} failed: {details[-600:]}")


def export_deck(deck, output, narrator, *, height=720, voice="af_heart", speed=1.0, previews=None):
    """Render one existing PPTX. Publish the take only after all files are ready."""
    import numpy as np
    from pptx import Presentation

    office = shutil.which("soffice") or shutil.which("libreoffice")
    if not shutil.which("ffmpeg"):
        raise ValueError("Install FFmpeg for standalone video.")
    if height not in (720, 1080) or not 0.75 <= speed <= 1.25:
        raise ValueError("Choose 720p or 1080p and a speed between 0.75 and 1.25.")
    scripts = [slide.notes_slide.notes_text_frame.text.strip() for slide in Presentation(deck).slides]
    if not scripts or any(not text for text in scripts):
        raise ValueError("Every slide needs PowerPoint speaker notes before video export.")
    if output.exists():
        raise ValueError("Choose a new video output folder.")
    output.parent.mkdir(parents=True, exist_ok=True)
    width = height*16//9
    ffmpeg = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        work = Path(temporary)
        ready = work/"take"
        ready.mkdir()
        frames = [previews/f"{i:03}.png" for i in range(1, len(scripts)+1)] if previews and height == 720 else []
        if not frames or not all(frame.is_file() for frame in frames):
            if not office or not shutil.which("pdftoppm"):
                raise ValueError("Install LibreOffice Impress and poppler-utils to render PowerPoints.")
            command([office, "-env:UserInstallation="+(work/"office").as_uri(), "--headless",
                     "--convert-to", "pdf", "--outdir", str(work), str(deck.resolve())],
                    env=dict(os.environ, GSETTINGS_BACKEND="memory", SAL_USE_VCLPLUGIN="svp"))
            command(["pdftoppm", "-scale-to", str(width), "-png",
                     str(work/(deck.stem+".pdf")), str(work/"slide")])
            frames = sorted(work.glob("slide-*.png"), key=lambda path: int(path.stem.rsplit("-", 1)[1]))
        if len(frames) != len(scripts):
            raise ValueError("Rendered slide count differs from the speaker notes.")
        srt = []
        segments = []
        elapsed = rate = 0
        with wave.open(str(work/"speech.wav"), "wb") as audio:
            for index, (image, script) in enumerate(zip(frames, scripts), 1):
                slide_start = elapsed
                for words in chunks(script):
                    samples, sample_rate = narrator.create(words, voice=voice, speed=speed, lang="en-us")
                    if rate == 0:
                        rate = sample_rate
                        audio.setparams((1, 2, rate, 0, "NONE", "PCM"))
                    if sample_rate != rate or rate % FPS or not len(samples):
                        raise ValueError("Kokoro returned invalid narration audio.")
                    pcm = (np.clip(samples, -1, 1)*32767).astype("<i2")
                    audio.writeframesraw(pcm.tobytes())
                    srt.extend([str(len(srt)//4+1), f"{stamp(elapsed, rate)} --> {stamp(elapsed+len(pcm), rate)}", words, ""])
                    elapsed += len(pcm)
                if elapsed == slide_start:
                    raise ValueError(f"Slide {index} has no speakable notes.")
                frame_samples = rate//FPS
                padding = (-(elapsed-slide_start)) % frame_samples
                audio.writeframesraw(b"\0"*(2*padding))
                elapsed += padding
                segment = work/f"segment-{index:05}.mp4"
                command([*ffmpeg, "-loop", "1", "-framerate", str(FPS), "-i", str(image),
                         "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:white",
                         "-frames:v", str((elapsed-slide_start)//frame_samples), "-c:v", "libx264",
                         "-preset", "fast", "-pix_fmt", "yuv420p", str(segment)])
                segments.append(f"file '{segment.name}'")
                emit("Exporting", index, len(scripts))
        (work/"concat.txt").write_text("\n".join(segments)+"\n", encoding="utf8")
        (ready/"captions.srt").write_text("\n".join(srt)+"\n", encoding="utf8")
        (ready/"transcript.txt").write_text("\n\n".join(scripts)+"\n", encoding="utf8")
        command([*ffmpeg, "-f", "concat", "-safe", "1", "-i", str(work/"concat.txt"),
                 "-i", str(work/"speech.wav"), "-i", str(ready/"captions.srt"),
                 "-map", "0:v", "-map", "1:a", "-map", "2:s", "-c:v", "copy",
                 "-c:a", "aac", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng",
                 "-movflags", "+faststart", str(ready/"lecture.mp4")])
        ready.rename(output)
    return output/"lecture.mp4"


def run(args):
    parser = argparse.ArgumentParser(prog="book2slides video")
    parser.add_argument("deck", type=Path, nargs="?")
    parser.add_argument("output", type=Path, nargs="?")
    parser.add_argument("--install-models", action="store_true")
    parser.add_argument("--height", type=int, choices=(720, 1080), default=720)
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--voice", choices=("af_heart", "am_adam"), default="af_heart")
    parser.add_argument("--previews", type=Path, help="Trusted published 720p slide previews")
    a = parser.parse_args(args)
    try:
        if a.install_models:
            install_models()
        elif a.deck and a.output:
            print(export_deck(a.deck, a.output, setup_voice(), height=a.height, voice=a.voice,
                              speed=a.speed, previews=a.previews))
        else:
            parser.error("Provide a PowerPoint and an output folder, or use --install-models.")
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))
