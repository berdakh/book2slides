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
        self.spent=0

    def pending(self):
        return [(team,role) for team in self.teams for role in agents.ROLES if role not in team.results]

    def snapshot(self):
        return digest([t.state for t in self.teams])

    def job(self,team,role,preview=False):
        from copy import deepcopy
        routes=team.state["routes"]
        saved=deepcopy(routes)
        if self.model:
            routes[role]=dict(team.route(role),model=self.model)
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
        job["payload"]["course_sequence"]=dict(current=team.number,total=len(self.teams),neighbors=context)
        job["prompt"]+="\nUse course_sequence for continuity only. Teach this lecture's cited material. Avoid reteaching prior examples, connect to the preceding lesson, and leave future objectives for later. Flag unsupported prerequisites during review."
        _,job["consent"]=agents.plan.Cloud(job["model"]).request(job["prompt"],job["payload"])
        return job

    def forecast(self):
        return [(team.number,role,agents.estimate(self.job(team,role,True))) for team,role in self.pending()]

    def next_call(self,limit=0):
        queue=self.pending()
        if not queue:
            return None
        team,role=queue[0]
        job=self.job(team,role)
        amount=agents.estimate(job).amount
        if limit and (amount is None or self.spent+amount>limit):
            raise ValueError("Paused before the next call. Check the updated estimate and run limit.")
        if team.file.exists() and agents.draft.load(team.file)!=team.state:
            raise ValueError("Agent Studio changed this lecture. Reopen course production.")
        return team,job

    def record(self,team,job,reply):
        role=job["role"]
        if team.file.exists() and agents.draft.load(team.file)!=team.state:
            raise ValueError("Another session edited the lecture. Reopen course production.")
        agents.require(isinstance(reply,dict),"Invalid provider response.")
        tokens=reply.get("tokens")
        if tokens is not None:
            team.state["history"].append(dict(role=role,model=job["model"],tokens=tokens))
        actual=price.cost(job["model"],*tokens) if tokens and any(tokens) else None
        self.spent+=actual if actual is not None else (agents.estimate(job).amount or 0)
        team.state["routes"][role]=dict(team.route(role),model=job["model"])
        try:
            if "error" in reply:
                raise ValueError(reply["error"])
            team.store(role,reply["result"])
        except (KeyError,IndexError,TypeError,ValueError) as exc:
            team.state["failed_"+role]=dict(reason=str(exc)[:240],result=reply.get("result"))
            team.save()
            raise

    def release(self,chapter,design,progress=lambda n:None):
        agents.require(not self.pending(),"Finish all six agents for every lecture.")
        agents.require(agents.draft.approved(chapter,self.root/"approved.json")==self.plan,"Outline changed.")
        payload=dict(revision=self.plan["revision"],teams=self.snapshot(),design=design.metadata,version=1)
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
                    package=t.export(chapter,design)
                    atomic(receipt,encode(dict(name=package.name,files=inventory(package))))
                name=f"lecture-{t.number:03}"
                shutil.copytree(package,bundle/name)
                entries.append(dict(number=t.number,title=t.lesson["title"],folder=name,
                                    slides=len(t.board()["slides"]),deck=name+"/lecture.pptx"))
                progress(t.number)
            agents.require(agents.draft.approved(chapter,self.root/"approved.json")==self.plan,"Outline changed.")
            if Course(self.root,self.plan).snapshot()!=payload["teams"]:
                raise ValueError("Agent results changed during export. Review the course again.")
            manifest=dict(payload,lectures=entries,status="Published",audit=audit(self.teams))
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
                if (folder/"course.json").is_file():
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
    return course.release(Path(info["source"]),design,lambda n:print(json.dumps(dict(completed=n)),flush=True))


if __name__=="__main__":
    try:
        print(json.dumps(dict(path=str(worker(json.load(sys.stdin))))))
    except Exception as exc:
        print(json.dumps(dict(error=str(exc)[:250])))
        sys.exit(2)
