"""Book2Slides adapter. This standalone file runs inside SlideStudio's Python."""
import contextlib
import importlib.util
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


_module=importlib.util.spec_from_file_location("b2s_director",Path(__file__).with_name("b2s_director.py"))
director=importlib.util.module_from_spec(_module)
_module.loader.exec_module(director)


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


FILES = ("lecture.mp4","lecture.srt","chapters.txt","transcript.txt","manifest.json","build.json","scripts.txt","director.json")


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


def cue_indices(labels, lines):
    """Locate successive spoken labels while leaving time for remaining cues."""
    if len(lines)<len(labels) or not labels:
        return []
    starts=[0]
    for i,label in enumerate(labels[1:],1):
        first=starts[-1]+1
        last=len(lines)-len(labels)+i
        target=re.compile(r"(?<!\w)"+re.escape(label.strip())+r"(?!\w)",re.I)
        match=next((j for j in range(first,last+1) if label.strip() and target.search(lines[j])),None)
        starts.append(match if match is not None else max(first,round(i*len(lines)/len(labels))))
    return starts+[len(lines)]


def story_motion(path, slides, enabled):
    """Animate only named PowerPoint landmarks, in SlideStudio's 1920×1080 space."""
    from pptx import Presentation
    from slidestudio.ink import annotation
    deck = Presentation(str(path))
    for page, slide in zip(deck.slides, slides, strict=True):
        slide["layers"] = [o for o in slide["layers"] if not o.get("story_cue")]
        for o in slide["layers"]:
            if o.pop("story_suppressed",False):
                o["hidden"]=False
        if not enabled:
            continue
        groups = {}
        rows = []
        for shape in page.shapes:
            x = 1920*shape.left/deck.slide_width
            y = 1080*shape.top/deck.slide_height
            w = 1920*shape.width/deck.slide_width
            h = 1080*shape.height/deck.slide_height
            if re.fullmatch(r"Story neuron [0-5]",shape.name):
                groups.setdefault(shape.name,[]).append((x+w/2,y+h/2))
            elif re.fullmatch(r"Story 0[0-5]|Node [1-4]|Gate [0-3]",shape.name):
                rows.append((shape.name,x,y+h+4,w,shape.text))
        if not rows and len(groups)<2:
            continue
        clip = next((o for o in slide["layers"] if o.get("narration")),None)
        if not clip:
            continue
        for o in slide["layers"]:
            if o.get("auto") and o.get("tool")=="Laser" and not o.get("hidden"):
                o.update(hidden=True,story_suppressed=True)
        times = clip.get("times") or []
        def boundary(i,n):
            if len(times)>=n:
                sample = times[i*len(times)//n][0] if i<n else times[-1][1]
                return clip["start"]+round(sample/800)
            return clip["start"]+clip["length"]*i//n

        def trace(tool,a,b,x,y,u,v):
            if b<=a:
                return
            o = annotation(tool,a,x,y)
            duration = min(b-a,48 if tool=="Laser" else 30)
            o.update(length=b-a,story_cue=True,auto=True,color="#FA9925",stroke=6,
                     fade_in=min(4,(b-a)//2),fade_out=min(5,(b-a)//2))
            o["points"] = [[j,round(x+(u-x)*j/duration),round(y+(v-y)*j/duration)]
                           for j in range(duration+1)]
            slide["layers"].append(o)

        if rows:
            from slidestudio.production import sentences
            rows.sort()
            lines = sentences(slide["notes"])
            indices = cue_indices([row[-1] for row in rows],lines) if len(lines)==len(times) else []
            def tick(i):
                return boundary(indices[i],len(times)) if indices else boundary(i,len(rows))
            for i,(_,x,y,w,_) in enumerate(rows):
                trace("Pen",tick(i),tick(i+1),x,y,x+w*.77,y)
        layers = [groups[k] for k in sorted(groups)]
        for i,(left,right) in enumerate(zip(layers,layers[1:])):
            a,b = boundary(i,len(layers)-1),boundary(i+1,len(layers)-1)
            for start in range(a,b,60):
                for j,(u,v) in enumerate(right):
                    x,y = left[(j+(start-a)//60)%len(left)]
                    trace("Laser",start,min(b,start+48),x,y,u,v)


def science_movies(path, data, dest, work, enabled):
    """Render bounded, validated recipes as local silent SlideStudio video tracks."""
    import importlib.util
    from pptx import Presentation
    from slidestudio import media, persistence as db
    # The isolated interpreter has no package search path for Book2Slides.
    ml=importlib.util.spec_from_file_location("b2s_ml",Path(__file__).with_name("b2s_ml.py"))
    module=importlib.util.module_from_spec(ml)
    ml.loader.exec_module(module)
    sys.modules["b2s_ml"]=module
    spec=importlib.util.spec_from_file_location("b2s_motion",Path(__file__).with_name("b2s_motion.py"))
    motion=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(motion)
    deck=Presentation(str(path))
    for number,(page,slide) in enumerate(zip(deck.slides,data["slides"],strict=True),1):
        previous=[o for o in slide["layers"] if o.get("science_movie")]
        slide["layers"]=[o for o in slide["layers"] if not o.get("science_movie")]
        if not enabled:
            continue
        shape=next((s for s in page.shapes if s.name.startswith(motion.PREFIX)),None)
        if shape is None:
            continue
        kind,values=motion.parse(shape.name)
        frames=slide["frames"]
        ticks=slide.get("lecture_ticks",[])
        recipe=[3,kind,values,frames,ticks]
        layer=next((o for o in previous if o["science_movie"]==recipe),None)
        if not layer:
            event("stage",name=f"Animating {motion.SCENES[kind][0]} · slide {number}")
            file=work/f"motion-{number}.mp4"
            args=["ffmpeg","-nostdin","-v","error","-f","rawvideo","-pix_fmt","rgb24",
                  "-s","1712x436","-r","30","-i","-","-an","-c:v","libx264","-preset","veryfast",
                  "-crf","16","-threads","3","-pix_fmt","yuv420p",str(file)]
            with subprocess.Popen(args,stdin=subprocess.PIPE) as proc:
                for j in range(frames):
                    t=j/max(1,frames-1)
                    progress=director.phase(j,ticks) if ticks else min(1,t/.94)
                    if ticks and j<ticks[0] and kind in ("matmul","backprop"):
                        frame=module.render(kind,values,0,question=True)
                    else:
                        frame=motion.frame(kind,values,progress)
                    proc.stdin.write(frame.tobytes())
                proc.stdin.close()
                if proc.wait():
                    raise ValueError("Animation encoding failed. Check FFmpeg and libx264.")
            meta=media.probe(file)
            key=db.ingest(dest,file,data,meta)
            layer=media.clip(meta,key,motion.SCENES[kind][0],0)
            layer.update(science_movie=recipe,auto=True,length=frames)
        layer.update(x=round(1920*shape.left/deck.slide_width),y=round(1080*shape.top/deck.slide_height),
                     w=round(1920*shape.width/deck.slide_width),h=round(1080*shape.height/deck.slide_height))
        for o in slide["layers"]:
            if o.get("auto") and o.get("tool")=="Laser" and not o.get("hidden"):
                o.update(hidden=True,story_suppressed=True)
        slide["layers"].append(layer)


def build(item, options, output):
    from slidestudio import course, tools, persistence as db
    path = Path(item["path"]).resolve(strict=True)
    titles,notes = describe(path)
    if not re.fullmatch(r"[a-z0-9-]+",item["id"]):
        raise ValueError("Invalid lecture identifier.")
    folder = output/item["id"]
    folder.mkdir(parents=True,exist_ok=True)
    deck_hash=digest(path)
    key = hashlib.sha256(json.dumps([9,options,item["title"],deck_hash],sort_keys=True).encode()).hexdigest()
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
            voice=options["voice"],speech_settings=dict(style="Storytelling" if options.get("director") and options.get("think",True) else "Professional",speed=options["speed"],frequency="Off",terms=options.get("terms","")),
            captions="script",focus=options["focus"],zoom=options["zoom"],redraft=False,
            height=options["height"],reuse=options["reuse"],movie=False)
        result = db.read(dest/"manifest.json")
        if [(s["title"],s["notes"]) for s in result["slides"]]!=list(zip(titles,notes)):
            raise ValueError("Production changed slide titles or speaker notes.")
        story_motion(path,result["slides"],options.get("story",True))
        plan=director.direct(path,result["slides"],options)
        (dest/"director.json").write_text(json.dumps(plan,indent=2,ensure_ascii=False),encoding="utf8")
        science_movies(path,result,dest,work,options.get("story",True))
        for slide in result["slides"]:
            slide["sealed"] = course.seal(slide)
        db.write(dest/"manifest.json",result)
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
        (dest/"handoff.json").write_text(json.dumps(dict(key=key,deck_sha256=deck_hash,files={f:digest(dest/f) for f in files})))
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
        if os.name != "nt" and os.getpid()!=os.getpgrp():
            os.setsid()
        with contextlib.redirect_stdout(Progress()):
            request = dict(action="open",project=sys.argv[1]) if len(sys.argv)==2 else json.load(sys.stdin)
            sys.exit(main(request))
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        event("error",message=str(exc)[:300] or type(exc).__name__)
        sys.exit(2)
