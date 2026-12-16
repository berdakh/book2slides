"""Book2Slides adapter. This standalone file runs inside SlideStudio's Python."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid


def event(kind, **data):
    print("B2S_VIDEO "+json.dumps(dict(event=kind, **data)), file=sys.__stdout__, flush=True)


class Progress:
    """Forward progress, never free-form worker output or textbook content."""
    pending = ""

    def write(self, text):
        self.pending += text
        while "\n" in self.pending:
            line,self.pending = self.pending.split("\n",1)
            match = re.fullmatch(r"(Importing|Producing) slide (\d+) of (\d+)",line)
            if match:
                event("stage",name=match[1],current=int(match[2]),total=int(match[3]))
            elif line.startswith("Rendering "):
                event("stage",name="Rendering MP4")
            elif " reused • " in line:
                event("stage",name=line if re.fullmatch(r"\d+ reused • \d+ to narrate",line) else "Narrating")
        return len(text)

    def flush(self):
        pass


def describe(path):
    from pptx import Presentation
    from slidestudio.ppt_style import notes_text
    slides = Presentation(str(path)).slides
    titles,notes = [],[]
    for n,slide in enumerate(slides,1):
        frame = slide.notes_slide.notes_text_frame if slide.has_notes_slide else None
        script = notes_text(frame) if frame is not None else ""
        if not script.strip():
            raise ValueError(f"Slide {n} has no speaker notes. Add narration before producing video.")
        notes.append(script)
        shape = slide.shapes.title
        if shape is None:
            shape = next((s for s in slide.shapes if s.name=="Title" and s.has_text_frame),None)
        title = " ".join(shape.text.split()) if shape is not None else ""
        titles.append(title or f"Slide {n}")
    if not notes:
        raise ValueError("Empty slide deck.")
    return titles,notes


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


FILES = ("lecture.mp4","lecture.srt","chapters.txt","transcript.txt","manifest.json","build.json","scripts.txt")


def previous(folder, key):
    builds = sorted(folder.glob("take-*/handoff.json"),key=lambda p:p.stat().st_mtime_ns,reverse=True)
    for index in builds:
        try:
            info = json.loads(index.read_text())
            if info["key"]==key and all(digest(index.parent/name)==info["files"][name] for name in FILES):
                from slidestudio import persistence as db
                db.check_assets(index.parent,db.read(index.parent/"manifest.json"))
                return index.parent,True
        except (OSError,KeyError,TypeError,ValueError):
            continue
    return (builds[0].parent if builds else None),False


def verify_movie(path):
    result = subprocess.run(["ffprobe","-v","error","-show_entries","stream=codec_type:format=duration",
                             "-of","json",str(path)],capture_output=True,check=True,timeout=60)
    data = json.loads(result.stdout)
    if not {"audio","video","subtitle"} <= {s["codec_type"] for s in data["streams"]} or float(data["format"]["duration"])<=0:
        raise ValueError("The rendered movie is missing audio, video or captions.")


def build(item, options, output):
    from slidestudio import course, tools, persistence as db
    path = Path(item["path"]).resolve(strict=True)
    titles,notes = describe(path)
    if not re.fullmatch(r"[a-z0-9-]+",item["id"]):
        raise ValueError("Invalid lecture identifier.")
    folder = output/item["id"]
    folder.mkdir(parents=True,exist_ok=True)
    key = hashlib.sha256(json.dumps([2,options,item["title"],digest(path)],sort_keys=True).encode()).hexdigest()
    prior,done = previous(folder,key) if options["reuse"] else (None,False)
    if done:
        return dict(path=str(prior),reused=len(notes),slides=len(notes),cached=True)
    with tempfile.TemporaryDirectory(dir=folder,prefix=".build-") as temp:
        work = Path(temp)
        source = work/"source"
        source.mkdir()
        tools.deck(source,path,options["editable"])
        manifest = source/"manifest.json"
        data = db.read(manifest)
        data["title"] = item["title"]
        if [s["notes"] for s in data["slides"]]!=notes:
            raise ValueError("SlideStudio import changed the approved narration.")
        for slide,title in zip(data["slides"],titles):
            slide["title"] = title
        dest = work/"project"
        db.prepare(dest)
        report = course.build(dict(path=str(manifest),data=data),work,dest,prior,
            voice=options["voice"],speech_settings=dict(speed=options["speed"],frequency="Off",terms=options.get("terms","")),
            captions="script",focus=options["focus"],zoom=options["zoom"],redraft=False,
            height=options["height"],reuse=options["reuse"],movie=False)
        result = db.read(dest/"manifest.json")
        if [(s["title"],s["notes"]) for s in result["slides"]]!=list(zip(titles,notes)):
            raise ValueError("Production changed slide titles or speaker notes.")
        db.check_assets(dest,result)
        from slidestudio.export import export
        frames = sum(s["frames"] for s in result["slides"])
        last = -1
        def progress(count):
            nonlocal last
            percent = min(100,100*count//frames)
            if percent!=last:
                event("frames",percent=percent)
                last = percent
        event("stage",name="Rendering MP4")
        # Keep editable caption layers in the project. Give the player a selectable
        # subtitle track so the scientific figures remain unobstructed by default.
        for slide in result["slides"]:
            slide["layers"]=[o for o in slide["layers"] if not o.get("caption")]
        raw=work/"video.mp4"
        export(result,dest,raw,height=options["height"],mode=options.get("mode","auto"),
               progress=progress,status=lambda name:event("encoder",name=name))
        event("stage",name="Adding captions and verifying output")
        subprocess.run(["ffmpeg","-nostdin","-loglevel","error","-i",str(raw),"-i",str(dest/"lecture.srt"),
                        "-map","0:v:0","-map","0:a:0","-map","1:0","-map_chapters","0",
                        "-c","copy","-c:s","mov_text","-disposition:s:0","0","-movflags","+faststart",
                        str(dest/"lecture.mp4")],check=True)
        verify_movie(dest/"lecture.mp4")
        (dest/"transcript.txt").write_text("\n\n".join(t+"\n"+n for t,n in zip(titles,notes))+"\n",encoding="utf8")
        files = FILES
        if not all((dest/f).stat().st_size for f in files):
            raise ValueError("Empty production output. Check captions and narration.")
        (dest/"handoff.json").write_text(json.dumps(dict(key=key,files={f:digest(dest/f) for f in files})))
        target = folder/("take-"+uuid.uuid4().hex[:10])
        dest.rename(target)
        return dict(path=str(target),slides=len(notes),reused=len(report["reused"]),cached=False)


def main(job):
    if job["action"]=="open":
        from slidestudio.x11 import configure
        configure(sys.argv)
        from PySide6.QtWidgets import QApplication
        from slidestudio.studio import Studio
        app = QApplication(["slidestudio-professional"])
        app.setApplicationName("SlideStudio Professional")
        app.setDesktopFileName("slidestudio-professional")
        win = Studio()
        win.show()
        win.open_path(Path(job["project"]))
        return app.exec()
    from slidestudio.offline import offline
    offline()
    from slidestudio import models, ai, lecture, course, export, director
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    voices = [v.split()[-1] for v in lecture.voices]
    missing = [v for v in ("ffmpeg","ffprobe") if not shutil.which(v)]
    if not (shutil.which("soffice") or shutil.which("libreoffice")):
        missing.append("LibreOffice")
    if not models.available("Kokoro"):
        missing.append("Kokoro")
    if job["action"]=="check":
        focus=False
        if models.available("MiniLM"):
            try:
                from tokenizers import Tokenizer
                focus=hasattr(Tokenizer,"enable_padding")
            except ImportError:
                pass
        event("ready",missing=missing,focus=focus,voices=voices)
        return
    options = job["options"]
    if options["voice"] not in voices:
        raise ValueError("Select a supported SlideStudio voice.")
    if missing:
        raise ValueError("Missing components • "+", ".join(missing))
    output = Path(job["output"]).resolve()
    output.mkdir(parents=True,exist_ok=True)
    if job["action"]=="preview":
        _,notes = describe(Path(job["items"][0]["path"]))
        target = output/("preview-"+uuid.uuid4().hex[:8]+".wav")
        ai.narrate(" ".join(notes[0].split()[:38]),options["voice"],target,
                   speed=options["speed"],frequency="Off",terms=options.get("terms",""))
        event("preview",path=str(target))
        return
    if options["focus"] and not models.available("MiniLM"):
        raise ValueError("Install MiniLM in SlideStudio or disable pointer tracking.")
    failures = 0
    for i,item in enumerate(job["items"]):
        event("start",index=i)
        try:
            result = build(item,options,output)
            event("complete",index=i,**result)
        except Exception as exc:
            failures += 1
            event("failed",index=i,message=str(exc)[:300] or type(exc).__name__)
    return int(bool(failures))


if __name__=="__main__":
    try:
        if os.getpid()!=os.getpgrp():
            os.setsid()
        with contextlib.redirect_stdout(Progress()):
            request = dict(action="open",project=sys.argv[1]) if len(sys.argv)==2 else json.load(sys.stdin)
            sys.exit(main(request))
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        event("error",message=str(exc)[:300] or type(exc).__name__)
        sys.exit(2)
