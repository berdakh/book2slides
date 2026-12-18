"""Small, content-free progress events and local run diagnostics."""
from datetime import datetime
from importlib.metadata import version,PackageNotFoundError
from pathlib import Path
import json
import b2s_price
import b2s_claude as claude
import os
import platform
import re
import sys
import time

PREFIX = "B2S_PROGRESS "
PHASES = {"batch":"Planning","read":"Reading source","prepare":"Preparing request","model":"Checking Ollama",
          "wait":"Waiting for first output","write":"Generating text","check":"Checking response",
          "Drafting":"Drafting","Rendering reviews":"Rendering reviews","Exporting":"Exporting",
          "Review":"Review","Published":"Published"}


def emit(phase,count=0,total=0):
    if os.getenv("B2S_PROGRESS")=="1":
        print(PREFIX+json.dumps([phase,count,total]),file=sys.stderr,flush=True)


def duration(seconds):
    seconds = int(max(0,seconds))
    return f"{seconds//60:02}:{seconds%60:02}"


def safe_error(error):
    # Only known messages or error categories are copied. Raw server errors,
    # paths, CLI arguments and generated content can all contain private text.
    match = re.search(r"HTTP (\d{3})\b",error)
    if match:
        return "HTTP "+match[1]
    narration = re.search(r"(?:Lecture \d+: )?(?:Duplicate|Non-spoken) narration on slide \d+(?: \(matches slide \d+\))?", error)
    if narration:
        return narration[0]
    lecture = re.search(r"\bLecture (\d+):", error)
    prefix = f"Lecture {lecture[1]}: " if lecture else ""
    for phrase in ("Choose a local Ollama model tag","Invalid Ollama model list","Ollama response too large",
                   "Select a text generation model","Incomplete local slide draft","Invalid local slide fields",
                   "Worker could not start","Worker terminated","Cannot reach Ollama","Ollama timed out","Model is not installed locally",
                   "Remote models are disabled","Invalid response from the local Ollama service",
                   "The model returned invalid JSON","Incomplete Ollama output","Local request exceeds 18,000 bytes",
                   "Expected a lessons array","Unknown or duplicate source ID in lesson","Malformed lesson",
                   "Unsupported number in lesson","Missing source","Outline does not cover all selected blocks","No selectable text",
                   "Malformed slide response","Unsupported numeric literal","Duplicate or non-spoken notes",
                   "Unexpected or missing fields on slide","Invalid slide metadata",
                   "Invalid sources or review flags","Unknown or uncited visual",
                   "Missing or invalid title, body or notes","Expected an opening and a closing slide",
                   "Slides must cover all lesson source IDs",
                   "Shorten the title or body","Invalid slide schema","Source changed","Markdown parsing failed",
                   "Invalid cloud response","Claude reached the output token limit","Claude returned incomplete or invalid JSON","Cloud request failed",
                   "Set ANTHROPIC_API_KEY","Set OPENAI_API_KEY","Course settings changed",
                   "Permission denied","No space left on device","No such file or directory",
                   "Standalone narration requires Kokoro. Run ./install.sh --with-video.",
                   "Kokoro models are missing. Run ./install.sh --with-video.",
                   "Install FFmpeg for standalone video.",
                   "Install LibreOffice Impress and poppler-utils to render PowerPoints.",
                   "Every slide needs PowerPoint speaker notes before video export.",
                   "timed out","Connection refused","ModuleNotFoundError","ImportError"):
        if phrase in error:
            return prefix + phrase
    name = re.search(r"(?m)^([A-Za-z]{1,32}(?:Error|Exception)):",error)
    return name[1] if name else "Unclassified error (details omitted for privacy)"


class Run:
    def __init__(self,args):
        self.start = time.monotonic()
        self.action = str(args[0])
        self.export = "--approve" in args
        self.phase = "Starting"
        self.percent = 0
        self.eta = None
        self.first = None
        self.last = self.start
        self.course = None
        self.lines = []
        self.path = None
        self.previous_bucket = -1
        self.decoding = False
        try:
            folder = Path(os.environ.get("XDG_STATE_HOME") or Path.home()/".local/state")/"book2slides"/"logs"
            folder.mkdir(mode=0o700,parents=True,exist_ok=True)
            path = folder/datetime.now().strftime("run-%Y%m%d-%H%M%S-%f.log")
            path.touch(mode=0o600,exist_ok=False)
            self.path = path
            for old in sorted(folder.glob("run-????????-??????-??????.log"))[:-30]:
                if old.is_file():
                    old.unlink()
        except OSError:
            pass
        try:
            release = version("book2slides")
        except PackageNotFoundError:
            release = "source"
        self.log(f"Book2Slides {release} | {platform.system()} {platform.machine()} | Python {platform.python_version()}")
        provider = next((p for p in ("--ollama","--claude","--model") if p in args),None)
        backend = {"--ollama":"Ollama","--claude":"Claude","--model":"OpenAI",None:"offline"}[provider]
        self.model = ""
        if provider in ("--model","--claude"):
            self.model = (claude.PREFIX if provider=="--claude" else "")+str(args[args.index(provider)+1])
        self.log(f"Task={self.action} provider={backend}")
        if provider=="--ollama":
            tag = str(args[args.index(provider)+1])
            if re.fullmatch(r"[A-Za-z0-9._:/-]{1,100}",tag) and "sk-" not in tag.lower():
                self.log("Local model="+tag)
        if "--section" in args:
            scope = str(args[args.index("--section")+1])
            if re.fullmatch(r"pages:[0-9,-]+",scope):
                self.log(scope)

    def log(self,message):
        line = datetime.now().isoformat(timespec="seconds")+"  "+message
        self.lines.append(line)
        if self.path:
            try:
                with self.path.open("a",encoding="utf8") as file:
                    file.write(line+"\n")
            except OSError:
                self.path = None

    def advance(self,phase,count=0,total=0):
        if any(type(v)!=int or not 0<=v<=1_000_000_000 for v in (count,total)):
            return
        if phase=="fit":
            action = "Shortened generated text · see Review → Sources" if total else "Rewrapped generated text"
            self.log(f"Slide {count} · {action}")
            return
        if phase=="restored":
            self.log(f"Assigned {count} omitted passages locally · {total}/{total} covered · review in Plan")
            return
        if phase=="usage":
            price = b2s_price.dollars(b2s_price.cost(self.model,count,total))
            self.log(f"Reported tokens: {count} input, {total} output | approximate list cost {price} USD")
            return
        if phase not in PHASES:
            return
        now = time.monotonic()
        self.last = now
        self.phase = PHASES[phase]
        if phase=="write" and not self.decoding:
            self.log("First output after "+duration(now-self.start))
        self.decoding = phase=="write"
        estimate = None
        if phase in ("Drafting","Rendering reviews","Exporting","Review","Published") and total:
            stages = ["Drafting","Rendering reviews"]+(["Exporting"] if self.export else [])
            index = stages.index(phase) if phase in stages else len(stages)
            self.course = (index,count,total,len(stages))
            self.phase += f" · {count}/{total} lectures"
            fraction = (index+count/total)/len(stages)
            if count and 0<fraction<1:
                estimate = (now-self.start)*(1-fraction)/fraction
            self.first = None
        else:
            fraction = {"read":.01,"prepare":.05,"model":.07,"wait":.10,"check":.95}.get(phase,0)
            if phase=="batch" and total:
                self.phase += f" · batch {count+1}/{total}"
                fraction=.05+.89*count/total
                if count:
                    estimate=(now-self.start)*(total-count)/count
            if phase=="prepare":
                self.phase += f" · {count} passages"
            if phase=="wait":
                self.first = None
            if phase=="write" and total:
                if self.first is None:
                    self.first = now
                elapsed = now-self.first
                # Output length varies. Use observed characters and a soft target.
                fraction = .10+.82*count/(count+.35*total)
                if count>=32 and elapsed>=1 and count<total:
                    estimate = elapsed*(total-count)/count
                self.phase += f" · {count} characters"
            if self.course:
                index,done,n,stages = self.course
                self.phase = f"Lecture {min(done+1,n)}/{n} · "+self.phase
                fraction = (index+(done+fraction)/n)/stages
                estimate = (now-self.start)*(1-fraction)/fraction if done and 0<fraction<1 else None
        self.percent = max(self.percent,min(99,int(100*fraction)))
        self.eta = now+estimate if estimate is not None else None
        bucket = self.percent//10
        if phase!="write" or bucket!=self.previous_bucket:
            self.log(f"~{self.percent}% {self.phase}")
            self.previous_bucket = bucket

    def display(self):
        now = time.monotonic()
        eta = "estimating…"
        if self.eta and self.eta>now and now-self.last<10:
            eta = "~"+duration(max(1,self.eta-now))
        extra = f" · No update for {int(now-self.last)}s" if now-self.last>=20 else ""
        return f"{self.phase}   ·   ~{self.percent}%   ·   Elapsed {duration(now-self.start)}   ·   Time left {eta}"+extra

    def finish(self,result):
        if result=="Completed":
            self.percent = 100
        self.log(f"{result} | elapsed {duration(time.monotonic()-self.start)} | {self.percent}%")
