"""Course-wide coordination over the same revision-bound Agent Studio checkpoints."""
from base64 import b64decode
from collections import defaultdict
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED
import json
import re
import shutil
import sys
import uuid
import xml.etree.ElementTree as ET

import b2s_agents as agents
import b2s_price as price
import b2s_book as book
from b2s_budget import Ledger
from b2s_course import atomic,checksum,inventory
from b2s_plan import digest,encode
from b2s_theme import Design

STOP=set("a an the to for in of this those by from with on be can and or is it are how what why explain describe understand use using lecture".split())


def words(text):
    return set(re.findall(r"\w+",text.casefold()))-STOP


def audit(teams):
    """Surface likely overlaps and prerequisite gaps. Let the instructor decide."""
    findings=defaultdict(list)
    prior=set()
    index=defaultdict(list)
    for team in teams:
        n=team.number
        lesson=team.lesson
        for requirement in lesson["prerequisites"]:
            keys=words(requirement)
            if n>1 and keys and len(keys & prior)<.6*len(keys):
                findings[n].append("Check prior coverage or assumed knowledge · "+requirement)
        entries=[("Objective",x) for x in lesson["objectives"]]
        entries.extend(("Explanation",s) for s in team.results.get("notes",{}).get("notes",[]))
        if "edited" in team.state:
            entries=[e for e in entries if e[0]!="Explanation"]+[("Explanation",r["notes"]) for r in team.state["edited"]]
        for category,text in entries:
            keys=words(text)
            if len(keys)<(2 if category=="Objective" else 6):
                continue
            candidates=set()
            for k in keys:
                candidates.update(index[(category,k)])
            for other,terms in sorted(candidates,key=lambda item:item[0]):
                if other!=n and len(keys & terms)/len(keys | terms)>=.72:
                    findings[n].append(f"{category} resembles lecture {other} · "+text[:95])
                    break
            for k in keys:
                index[category,k].append((n,frozenset(keys)))
        for issue in team.results.get("review",{}).get("issues",[]):
            findings[n].append(agents.NAMES[issue["agent"]]+" · "+issue["problem"]+" → "+issue["fix"])
        prior.update(words(" ".join([lesson["title"],*lesson["objectives"],*team.source.values()])))
    return dict(findings)


class Course:
    def __init__(self,root,plan,model=None):
        self.root=Path(root)
        self.plan=plan
        self.teams=[agents.Team(root,plan,n+1) for n in range(len(plan["lessons"]))]
        self.model=model
        if model:
            agents.provider(model)
        self.base=self.root/"production"/plan["revision"]
        self.base.mkdir(exist_ok=True,parents=True)
        self.ledger=Ledger(self.root)
        self.smart=False
        self.receipts=self.base/"responses"
        self.receipts.mkdir(exist_ok=True)
        self.recover()
        self.repaired_on_open=[(t.number,role) for t in self.teams for role in t.repair_saved()]

    @property
    def spent(self):
        return self.ledger.summary()["spent"]

    def pending(self, scope=None):
        """Scope is an optional collection of one-based lecture numbers."""
        if scope is not None:
            scope = set(scope)
            if not scope or not scope <= set(range(1,len(self.teams)+1)):
                raise ValueError("Choose a valid lecture or chapter scope.")
        return [(team,role) for team in self.teams if scope is None or team.number in scope
                for role in agents.ROLES if role not in team.results]

    def snapshot(self):
        return digest([t.state for t in self.teams])

    def job(self,team,role,preview=False):
        from copy import deepcopy
        routes=team.state["routes"]
        saved=deepcopy(routes)
        if self.model:
            model=self.model
            if self.smart and role in ("practice","curriculum"):
                model=("anthropic/claude-haiku-4-5" if agents.claude.active(model) else "gpt-4o-mini")
            routes[role]=dict(team.route(role),model=model)
        try:
            job=team.job(role,preview)
        finally:
            team.state["routes"]=saved
        i=team.number-1
        context=[]
        for other in self.teams[max(0,i-2):i+2]:
            if other is team:
                continue
            context.append(dict(number=other.number,title=other.lesson["title"],
                                objectives=other.lesson["objectives"][:4],
                                taught=[row["title"] for row in other.state.get("edited",
                                     other.results.get("slides",{}).get("slides",[]))] if other.number<team.number else []))
        job["payload"]["course_sequence"]=dict(current=team.number,total=len(self.teams),neighbors=context,prior_knowledge=book.knowledge(self.teams,team))
        job["prompt"]+="\nUse course_sequence and prior_knowledge for continuity only. Teach this lecture's cited material. Avoid reteaching prior examples, connect to the preceding lesson, and leave future objectives for later. Flag unsupported prerequisites during review."
        _,job["consent"]=agents.plan.Cloud(job["model"]).request(job["prompt"],job["payload"])
        return job

    def forecast(self,scope=None):
        return [(team.number,role,agents.estimate(self.job(team,role,True))) for team,role in self.pending(scope)]

    def next_call(self,limit=0,scope=None):
        queue=self.pending(scope)
        if not queue:
            return None
        team,role=queue[0]
        return self.prepare_call(team,role,limit)

    def prepare_call(self,team,role,limit=0):
        """Validate one explicitly selected stage with the same production guards."""
        if team not in self.teams or role not in agents.ROLES:
            raise ValueError("Choose a stage in the active course.")
        if self.plan.get("model")=="offline-book":
            text=" ".join(team.source.values())
            if len(text.encode("utf8"))>book.MAX_BYTES*2:
                raise ValueError("A lecture contains an oversized indivisible passage. Split the source before paid generation.")
            if any(w.startswith("No text detected") for b in team.blocks.values() for w in b["warnings"]):
                raise ValueError("OCR is needed for this lecture. Correct the source before paid generation.")
        job=self.job(team,role)
        amount=agents.estimate(job).amount
        self.ledger.check(self.ledger.summary(),amount,limit or self.ledger.limit)
        if team.file.exists() and agents.draft.load(team.file)!=team.state:
            raise ValueError("Agent Studio changed this lecture. Reopen course production.")
        return team,job

    def recover(self):
        """Replay completed worker replies after an interrupted UI session."""
        for file in sorted(self.receipts.glob("*.json")):
            try:
                saved=agents.draft.load(file)
                job=saved["job"]
                if file.stem!=job.get("reservation"):
                    continue
                team=self.teams[saved["lecture"]-1]
                if digest(team.state)==saved["state"] and (job["role"] not in team.results or job.get("retry")):
                    self.record(team,job,saved["reply"])
                else:
                    self.ledger.finish(job["reservation"],job["model"],saved["reply"].get("tokens"))
            except (ValueError,KeyError,OSError,TypeError,IndexError):
                # Preserve the worker reply for instructor diagnosis.
                continue
            file.unlink(missing_ok=True)

    def reserve(self,team,job,limit=0):
        job["reservation"]=self.ledger.reserve(self.plan["revision"],team.number,job,agents.estimate(job).amount,limit or self.ledger.limit)
        job["recovery"]=dict(path=str(self.receipts/(job["reservation"]+".json")),lecture=team.number,state=digest(team.state))
        return job["reservation"]

    def abandon(self,job):
        if job.get("reservation"):
            self.ledger.finish(job["reservation"],job["model"],None)

    def record(self,team,job,reply):
        role=job["role"]
        if not job.get("reservation"):
            self.reserve(team,job)
        self.ledger.finish(job["reservation"],job["model"],reply.get("tokens") if isinstance(reply,dict) else None)
        if team.file.exists() and agents.draft.load(team.file)!=team.state:
            raise ValueError("Another session edited the lecture. Reopen course production.")
        agents.require(isinstance(reply,dict),"Invalid provider response.")
        tokens=reply.get("tokens")
        if tokens is not None:
            team.state["history"].append(dict(role=role,model=job["model"],tokens=tokens))
        team.state["routes"][role]=dict(team.route(role),model=job["model"])
        try:
            if "error" in reply:
                error_type=agents.OutputValidationError if reply.get("invalid_output") else ValueError
                raise error_type(reply["error"])
            team.store(role,reply["result"])
            if job.get("recovery"):
                Path(job["recovery"]["path"]).unlink(missing_ok=True)
        except (KeyError,IndexError,TypeError,ValueError) as exc:
            team.state["failed_"+role]=dict(reason=str(exc)[:240],result=reply.get("result"),
                                            retryable=isinstance(exc,agents.OutputValidationError) and not job.get("repair_retry"))
            team.save()
            if job.get("recovery"):
                Path(job["recovery"]["path"]).unlink(missing_ok=True)
            raise

    def corrective_call(self,team,job,limit,*,approved=False):
        """One extra same-provider request, explicitly authorized during run preview."""
        agents.require(approved and limit>0,"Automatic corrective calls require approval and a positive budget.")
        agents.require(team in self.teams and job["role"] not in team.results
                       and not job.get("repair_retry") and team.state.get("failed_"+job["role"],{}).get("retryable"),
                       "Only one corrective call is allowed for an unfinished stage.")
        role=job["role"]
        # Check current source, checkpoint and scope guards without changing routes.
        self.prepare_call(team,role,limit)
        retry={k:job[k] for k in ("role","model","payload","prompt","future")}
        retry["prompt"]+="\nCorrective attempt: The previous response did not pass validation. Return one complete JSON object in the required schema. Check all required fields, nonempty text values, citations, counts, and source grounding before returning. Do not invent missing evidence."
        _,retry["consent"]=agents.plan.Cloud(retry["model"]).request(retry["prompt"],retry["payload"])
        # Reserve using the exact corrective request, not the original estimate.
        self.ledger.check(self.ledger.summary(),agents.estimate(retry).amount,limit)
        retry["repair_retry"]=True
        atomic(team.folder/("failed-attempt-"+digest(team.state)+".json"),encode(team.state))
        # Consume the one-shot permission before dispatch so reopening cannot repeat it.
        team.state["failed_"+role]["retryable"]=False
        team.save()
        self.reserve(team,retry,limit)
        return retry

    def available(self, scope=None):
        """Saved slide checkpoints, in approved order, regardless of later agent stages."""
        members = self.teams
        if scope is not None:
            scope=tuple(scope)
            # Share the scope validation used by generation.
            self.pending(scope)
            members = [t for t in members if t.number in scope]
        return [t for t in members if t.results.get("slides", {}).get("slides")]

    def release_intermediate(self, chapter, design, scope=None, progress=lambda n:None):
        """Export an immutable, explicitly unfinished snapshot, never a final course."""
        scope=None if scope is None else tuple(scope)
        teams = self.available(scope)
        agents.require(bool(teams), "No saved slides in this scope yet.")
        verified = agents.draft.approved(chapter, self.root/"approved.json")
        agents.require(verified == self.plan, "Outline changed.")
        snapshot = self.snapshot()
        selected = list(range(1, len(self.teams)+1)) if scope is None else sorted(set(scope))
        included = [t.number for t in teams]
        entries, chapters, boards = [], [], {}
        with TemporaryDirectory(dir=self.base) as tmp:
            bundle = Path(tmp)/"intermediate"
            bundle.mkdir()
            for n, t in enumerate(teams, 1):
                board = t.board(intermediate=True)
                boards[t.number] = board
                missing = [role for role in agents.ROLES if role not in t.results]
                warnings = ["INTERMEDIATE SNAPSHOT — not a final reviewed course."]
                if missing:
                    warnings.append("Pending stages: " + ", ".join(agents.NAMES[r] for r in missing))
                if "notes" in missing:
                    warnings.append("Speaker notes marked Pending narration are placeholders, not a finished script.")
                lesson = dict(t.lesson, warnings=list(t.lesson["warnings"])+warnings)
                key = f"lecture-{t.number:03}"
                agents.draft.render(chapter, board, dict(self.plan, wpm=t.brief["wpm"]),
                                    lesson, t.blocks, t.visuals, bundle/key, True,
                                    quiet=True, design=design, intermediate=True)
                agents.verify(bundle/key/"lecture.pptx", [r["notes"] for r in board["slides"]])
                entries.append(dict(number=t.number,title=t.lesson["title"],folder=key,
                                    deck=key+"/lecture.pptx",slides=len(board["slides"]),
                                    missing=missing,complete=not missing))
                progress(n)
            if self.plan.get("model") == "offline-book":
                for i, group in enumerate(book.hierarchy(self.plan), 1):
                    units = [t for t in teams if t.number in group["lectures"]]
                    if not units:
                        continue
                    rows, blocks, visuals, target = [], {}, {}, 0
                    for t in units:
                        board = boards[t.number]
                        target += board["target_words"]
                        blocks.update(t.blocks)
                        visuals.update(t.visuals)
                        for row in board["slides"]:
                            rows.append(dict(row,id=f"s{len(rows)+1}"))
                    combined = dict(status="draft",slides=rows,glossary={},target_words=target)
                    key = f"chapter-{i:03}"
                    lesson = dict(title=group["title"],objectives=[],review=[],
                                  warnings=["INTERMEDIATE CHAPTER SNAPSHOT — not a final reviewed chapter."])
                    agents.draft.render(chapter,combined,self.plan,lesson,blocks,visuals,
                                        bundle/key,True,quiet=True,design=design,intermediate=True)
                    agents.verify(bundle/key/"lecture.pptx",[r["notes"] for r in rows])
                    chapters.append(dict(title=group["title"],lectures=[t.number for t in units],
                                         total_lectures=group["lectures"],deck=key+"/lecture.pptx",
                                         slides=len(rows)))
            agents.require(agents.draft.approved(chapter,self.root/"approved.json")==self.plan,
                           "Outline changed.")
            agents.require(Course(self.root,self.plan).snapshot()==snapshot,
                           "Agent results changed during export. Review the current slides again.")
            manifest = dict(status="Intermediate", revision=self.plan["revision"], snapshot=snapshot,
                            scope=selected, skipped=[n for n in selected if n not in included],
                            lectures=entries, chapters=chapters, design=design.metadata)
            atomic(bundle/"intermediate.json",encode(manifest))
            summary = ["INTERMEDIATE SLIDE SNAPSHOT — not a final reviewed course.",
                       f"{len(entries)} of {len(selected)} selected lectures exported.",
                       "Saved slide content and available speaker notes are included.",
                       "No generation, assessment or review was performed by this export.", "",
                       *[f"Lecture {r['number']:03}: {r['slides']} slides; " +
                         ("all agents complete" if r["complete"] else "pending " +
                          ", ".join(agents.NAMES[x] for x in r["missing"])) for r in entries],
                       "", "Skipped (no saved slides): " +
                       (", ".join(map(str,manifest["skipped"])) or "none"),
                       "Reopen the original textbook project to review and resume missing stages."]
            (bundle/"README.txt").write_text("\n".join(summary)+"\n",encoding="utf-8")
            target = self.base/("intermediate-"+uuid.uuid4().hex[:10])
            bundle.rename(target)
        atomic(self.base/"latest-intermediate.json",encode(dict(path=target.name)))
        return target

    def latest_intermediate(self):
        """A historical snapshot is still useful after later agent results change."""
        try:
            name=agents.draft.load(self.base/"latest-intermediate.json")["path"]
            if not re.fullmatch(r"intermediate-[a-f0-9]{10}",name):
                return None
            folder = self.base/name
            if folder.is_symlink():
                return None
            manifest=agents.draft.load(folder/"intermediate.json")
            if manifest["status"]=="Intermediate" and manifest["revision"]==self.plan["revision"]:
                if all((folder/f"lecture-{row['number']:03}"/"lecture.pptx").is_file()
                       for row in manifest["lectures"]) and manifest["lectures"]:
                    return folder
        except (OSError,ValueError,KeyError,TypeError,IndexError):
            pass
        return None

    def release(self,chapter,design,progress=lambda n:None):
        agents.require(not self.pending(),"Finish all six agents for every lecture.")
        verified_plan=agents.draft.approved(chapter,self.root/"approved.json")
        agents.require(verified_plan==self.plan,"Outline changed.")
        payload=dict(revision=self.plan["revision"],teams=self.snapshot(),design=design.metadata,version=2)
        cache=self.base/"cache"
        cache.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=self.base) as tmp:
            bundle=Path(tmp)/"course"
            bundle.mkdir()
            entries=[]
            for t in self.teams:
                key=digest([t.state,design.metadata,t.number,1])
                receipt=cache/(key+".json")
                package=None
                if receipt.exists():
                    stored=agents.draft.load(receipt)
                    name=stored.get("name","")
                    previous=t.folder/name
                    if (re.fullmatch(r"package-[a-f0-9]{10}",name) and previous.is_dir()
                        and not previous.is_symlink() and not any(f.is_symlink() for f in previous.rglob("*"))
                        and inventory(previous)==stored["files"]):
                        package=previous
                if not package:
                    package=t.export(chapter,design,verified_plan=verified_plan)
                    atomic(receipt,encode(dict(name=package.name,files=inventory(package))))
                name=f"lecture-{t.number:03}"
                shutil.copytree(package,bundle/name)
                entries.append(dict(number=t.number,title=t.lesson["title"],folder=name,
                                    slides=len(t.board()["slides"]),deck=name+"/lecture.pptx"))
                progress(t.number)
            agents.require(agents.draft.approved(chapter,self.root/"approved.json")==self.plan,"Outline changed.")
            if Course(self.root,self.plan).snapshot()!=payload["teams"]:
                raise ValueError("Agent results changed during export. Review the course again.")
            report=book.quality_report(self.plan,self.teams)
            atomic(bundle/"batch-quality.json",encode(report))
            atomic(bundle/"knowledge-index.json",encode(book.knowledge_index(self.teams)))
            chapters=[]
            if self.plan.get("model")=="offline-book":
                for i,group in enumerate(report["chapters"],1):
                    units=[self.teams[n-1] for n in group["lectures"]]
                    key=f"chapter-{i:03}"
                    # Recompose from reviewed canvases, retaining original assets and native notes.
                    rows=[]
                    blocks={}
                    visuals={}
                    target=0
                    for t in units:
                        board=t.board()
                        target+=board["target_words"]
                        blocks.update(t.blocks)
                        visuals.update(t.visuals)
                        for row in board["slides"]:
                            rows.append(dict(row,id=f"s{len(rows)+1}"))
                    combined=dict(status="draft",slides=rows,glossary={},target_words=target)
                    lesson=dict(title=group["title"],warnings=[],review=[],objectives=[])
                    agents.draft.render(chapter,combined,self.plan,lesson,blocks,visuals,
                                        bundle/key,True,quiet=True,design=design)
                    agents.verify(bundle/key/"lecture.pptx",[r["notes"] for r in rows])
                    chapters.append(dict(**group,deck=key+"/lecture.pptx",slides=len(rows)))
            manifest=dict(payload,lectures=entries,chapters=chapters,status="Published",audit=audit(self.teams))
            atomic(bundle/"course.json",encode(manifest))
            quiz_xml(bundle/"moodle-questions.xml",self.teams)
            student_pack(bundle,entries)
            target=self.base/("course-"+uuid.uuid4().hex[:10])
            bundle.rename(target)
        atomic(self.base/"latest.json",encode(dict(path=target.name,teams=payload["teams"],design=design.metadata)))
        return target

    def latest(self,design):
        file=self.base/"latest.json"
        if file.exists():
            data=agents.draft.load(file)
            if (data["teams"]==self.snapshot() and data["design"]==design.metadata and
                    re.fullmatch(r"course-[a-f0-9]{10}",data["path"])):
                folder=self.base/data["path"]
                if (folder/"course.json").is_file() and (folder/"batch-quality.json").is_file():
                    return folder


def quiz_xml(path,teams):
    root=ET.Element("quiz")
    def field(parent,key,text):
        node=ET.SubElement(parent,key,format="plain_text")
        ET.SubElement(node,"text").text=text
    for team in teams:
        cat=ET.SubElement(root,"question",type="category")
        ET.SubElement(ET.SubElement(cat,"category"),"text").text=f"$course$/Book2Slides/Lecture {team.number:03}"
        for n,item in enumerate(team.results["practice"]["questions"],1):
            q=ET.SubElement(root,"question",type="multichoice")
            ET.SubElement(ET.SubElement(q,"name"),"text").text=f"{team.number:03}.{n}   "+team.lesson["title"]
            field(q,"questiontext",item["question"])
            field(q,"generalfeedback",item["explanation"])
            for k,v in (("defaultgrade","1"),("single","true"),("shuffleanswers","1"),("answernumbering","abc")):
                ET.SubElement(q,k).text=v
            for i,choice in enumerate(item["choices"],1):
                answer=ET.SubElement(q,"answer",fraction="100" if i==item["answer"] else "0",format="plain_text")
                ET.SubElement(answer,"text").text=choice
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)
    ET.parse(path)


def student_pack(folder,entries,videos=None):
    """Allowlist student files. Keep quiz import files, raw agent handoffs and QA private."""
    name="narrated-course" if videos else "study-course"
    links=[]
    with TemporaryDirectory(dir=folder) as work:
        path=Path(work)/(name+".zip")
        with ZipFile(path,"w",ZIP_DEFLATED) as archive:
            for i,row in enumerate(entries):
                key=row["folder"]
                if not re.fullmatch(r"lecture-\d{3,}",key):
                    raise ValueError("Invalid lecture folder.")
                title=escape(row["title"])
                items=[]
                for file,label in (("study-guide.html","Practice"),("lecture.pptx","Slides"),
                                   ("flashcards.csv","Flashcards"),("speaker-notes.md","Transcript")):
                    archive.write(folder/key/file,key+"/"+file)
                    items.append(f'<a href="{key}/{file}">{label}</a>')
                if videos:
                    source=Path(videos[i])
                    receipt=agents.draft.load(source/"handoff.json")
                    if receipt["deck_sha256"]!=checksum(folder/key/"lecture.pptx"):
                        raise ValueError("Video is from another deck. Render the current course.")
                    for file in ("lecture.mp4","lecture.srt"):
                        if checksum(source/file)!=receipt["files"][file]:
                            raise ValueError("Video or captions changed. Render again.")
                        archive.write(source/file,key+"/"+file)
                    items.insert(0,f'<a href="{key}/lecture.mp4">Watch lecture</a>')
                    items.append(f'<a href="{key}/lecture.srt">Captions</a>')
                links.append(f'<section><b>LECTURE {i+1:02}</b><h2>{title}</h2>'+" ".join(items)+"</section>")
            html='''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Course materials</title><style>body{margin:5% auto;max-width:900px;padding:16px;background:#f1f5f9;color:#133149;font:17px/1.5 system-ui}section{background:white;border-radius:14px;margin:16px 0;padding:24px}b,a{color:#006e65}a{display:inline-block;margin:4px 18px 4px 0}h2{margin:8px 0}</style><h1>Course materials</h1>'''+"".join(links)
            archive.writestr("index.html",html)
            manifest=ET.Element("manifest",identifier="B2S",xmlns="http://www.imsglobal.org/xsd/imscp_v1p1")
            org=ET.SubElement(ET.SubElement(manifest,"organizations",default="course"),"organization",identifier="course")
            ET.SubElement(org,"title").text="Course materials"
            item=ET.SubElement(org,"item",identifier="overview",identifierref="home")
            ET.SubElement(item,"title").text="Lecture library"
            res=ET.SubElement(ET.SubElement(manifest,"resources"),"resource",
                              identifier="home",type="webcontent",href="index.html")
            for file in archive.namelist():
                ET.SubElement(res,"file",href=file)
            archive.writestr("imsmanifest.xml",ET.tostring(manifest,encoding="utf-8",xml_declaration=True))
        dest=folder/(name+".zip")
        if dest.exists():
            dest=folder/(name+"-"+uuid.uuid4().hex[:8]+".zip")
        path.rename(dest)
    return dest


def worker(info):
    if "videos" in info:
        folder=Path(info["folder"])
        entries=agents.draft.load(folder/"course.json")["lectures"]
        return student_pack(folder,entries,info["videos"])
    root=Path(info["root"])
    plan=agents.draft.approved(Path(info["source"]),root/"approved.json")
    course=Course(root,plan)
    agents.require(plan["revision"]==info["revision"] and course.snapshot()==info["snapshot"],"Review the changed course again.")
    design=Design(info["theme"],info["mode"],info["brand"],b64decode(info["logo"]))
    progress=lambda n:print(json.dumps(dict(completed=n)),flush=True)
    if info.get("intermediate"):
        return course.release_intermediate(Path(info["source"]),design,info.get("scope"),progress)
    return course.release(Path(info["source"]),design,progress)


if __name__=="__main__":
    try:
        print(json.dumps(dict(path=str(worker(json.load(sys.stdin))))))
    except Exception as exc:
        print(json.dumps(dict(error=str(exc)[:250])))
        sys.exit(2)
