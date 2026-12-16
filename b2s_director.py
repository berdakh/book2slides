"""Lecture planning shared by the preflight dialog and isolated video runtime."""
import bisect
import json
import math
import re

# Ordered verbal landmarks. Unmatched steps keep their order and share remaining time.
CUES={
 "derive":["logits|scores","subtract|shift","exponentiate|exponentials|exponential","divide|normalize|probabilities"],
 "matmul":["first row|top left","second column|top right","second row|bottom left","bottom right|last cell"],
 "projection":["query","key","value"],
 "heads":["first head|head one","second head|head two","concatenate|side by side|combine"],
 "backprop":["prediction|forward","loss|squared","derivative|backward","gradient|chain rule","update|take a step|new weight"],
 "tokens":["cats","chase","mice","mice","chase","cats"],
 "embedding":["cats","chase","mice"],
 "position":["first|zero|cats","second|one|chase","third|two|mice"],
 "generate":["cats|first","mice|second","today|third"],
}
PREFIX="B2S-motion-v1 "


def lines_of(notes):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+",notes) if s.strip()]


def inspect_page(page):
    names=[s.name for s in page.shapes]
    for name in names:
        if name.startswith(PREFIX) and len(name)<=180:
            kind,values=json.loads(name[len(PREFIX):])
            if not isinstance(kind,str) or not isinstance(values,list):
                raise ValueError("Invalid animation recipe")
            return kind,values
    for name in ("Equation","Formula","Figure"):
        if name in names:
            return name,[]
    if any(n.startswith("Node ") for n in names):
        return "Diagram",[]
    return "Slide",[]


def cues(kind,values):
    if kind=="transformer":
        return ["normalize|norm","attention","normalize|norm","feed.forward|network"]*int(values[0])
    return CUES.get(kind,[])


def schedule(labels,lines,times,start,frames):
    """Use sentence onsets, avoiding premature answers during an opening question."""
    n=len(labels)
    if not n:
        return []
    if len(times)!=len(lines) or not times:
        return [round(i*frames/(n+1)) for i in range(n)]+[frames]
    onsets=[start+round(a/800) for a,_ in times]
    finish=min(frames,start+round(times[-1][1]/800))
    first=int(len(lines)>1 and lines[0].endswith("?"))
    anchors={0:onsets[first],n:finish}
    last=first
    for i,pattern in enumerate(labels[1:],1):
        candidates=range(last+1,len(lines))
        matches=[j for j in candidates if re.search(r"\b(?:"+pattern+r")\b",lines[j],re.I)]
        if matches:
            j=min(matches,key=lambda j:abs((j-first)/(len(lines)-first)-i/n))
            anchors[i]=onsets[j]
            last=j
    result=[]
    ordered=sorted(anchors)
    for a,b in zip(ordered,ordered[1:]):
        result.extend(round(anchors[a]+(anchors[b]-anchors[a])*(i-a)/(b-a)) for i in range(a,b))
    return result+[finish]


def phase(frame,ticks):
    i=bisect.bisect_right(ticks,frame)-1
    if i<0:
        return 0
    if i>=len(ticks)-1:
        return 1
    part=(frame-ticks[i])/max(1,ticks[i+1]-ticks[i])
    return (i+min(.99999,part*1.4))/(len(ticks)-1)


def numeric_check(kind,v,notes):
    """Compare stated results with known calculations, tolerating rounded answers."""
    expected={}
    if kind=="backprop":
        x,w,eta=v
        y=x*w
        g=x*(y-1)
        expected={"prediction":y,"loss":(y-1)**2/2,"gradient":g,"new weight":w-eta*g}
    elif kind=="matmul":
        a,b=v
        expected={"top left":a+4,"top right":2*a+b,"bottom left":11,"bottom right":6+2*b}
    elif kind=="derive":
        e=[math.exp(x-max(v)) for x in v]
        expected={"divisor":sum(e),"largest probability":max(e)/sum(e)}
    issues=[]
    words="zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
    text=notes.lower().replace("−","-")
    for tens,word in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(),2):
        text=re.sub(r"\b"+word+r"(?:[ -]("+"|".join(words[1:10])+r"))?\b",
                    lambda m:str(tens*10+(words.index(m[1]) if m[1] else 0)),text)
    for i,word in enumerate(words):
        text=re.sub(r"\b"+word+r"\b",str(i),text)
    text=re.sub(r"\bminus\s+(?=\d)","-",text)
    text=re.sub(r"(\d+) point ((?:\d )*\d)\b",lambda m:m[1]+"."+m[2].replace(" ",""),text)
    for key,value in expected.items():
        for match in re.finditer(r"\b"+key+r"(?: cell| entry)?\s*(?:is|equals|becomes|=|of|gives)\s*(?:about |approximately )?(-?\d+(?:\.\d+)?)(%| percent)?",text):
            if re.search(r"(?:with respect to|derivative of|slope of) (?:the )?$",text[:match.start()]):
                continue
            spoken=float(match[1])/(100 if match[2] else 1)
            if not math.isclose(spoken,value,rel_tol=.015,abs_tol=.005):
                issues.append(f"{key.capitalize()} · narration {spoken:g}, calculated {value:.4g}")
    return expected,issues


def report(page,notes):
    kind,values=inspect_page(page)
    if kind=="transformer" and (len(values)!=1 or values[0] not in (1,2,3,4)):
        raise ValueError("Invalid block count")
    labels=cues(kind,values)
    lines=lines_of(notes)
    expected,issues=numeric_check(kind,values,notes)
    if labels and len(lines)<len(labels):
        issues.append("Some steps will share a sentence.")
    return dict(kind=kind,steps=len(labels),sentences=len(lines),questions=sum(s.endswith("?") for s in lines),
                expected=expected,issues=issues)


def direct(path,slides,config):
    from pptx import Presentation
    from slidestudio.domain import layer
    from slidestudio.production import sentences
    deck=Presentation(str(path))
    result=[]
    for page,slide in zip(deck.slides,slides,strict=True):
        slide["layers"]=[o for o in slide["layers"] if not o.get("director_cue")]
        slide.pop("lecture_ticks",None)
        info=report(page,slide["notes"])
        info.update(title=slide["title"],frames=slide["frames"],actions=[])
        result.append(info)
        clip=next((o for o in slide["layers"] if o.get("narration")),None)
        if not clip or not config.get("director"):
            continue
        lines=sentences(slide["notes"])
        times=clip.get("times",[])
        if not lines or len(lines)!=len(times):
            continue
        kind,values=inspect_page(page)
        starts=[clip["start"]+round(a/800) for a,_ in times]
        info["sentence_frames"]=starts
        labels=cues(kind,values)
        if labels and config.get("story",True):
            ticks=schedule(labels,lines,times,clip["start"],slide["frames"])
            slide["lecture_ticks"]=info["step_frames"]=ticks
            info["actions"].append("Sentence timing")
        def overlay(name,x,y,w,h,a,b,color):
            o=layer("Rectangle",name)
            o.update(x=round(x),y=round(y),w=max(1,round(w)),h=max(1,round(h)),start=a,
                     length=max(1,b-a),auto=True,director_cue=True,color=color)
            slide["layers"].append(o)
            return o
        for s in page.shapes:
            if s.name not in ("Figure","Equation","Formula") and not s.name.startswith(PREFIX):
                continue
            x,w=[1920*v/deck.slide_width for v in (s.left,s.width)]
            y,h=[1080*v/deck.slide_height for v in (s.top,s.height)]
            if s.name in ("Equation","Formula") and len(starts)>1:
                # Mask only the known equation panel. Keep the approved equation intact.
                panels=[p for p in page.shapes if p.left<s.left and p.top<s.top
                        and p.left+p.width>=s.left+s.width and p.top+p.height>=s.top+s.height]
                if panels:
                    try:
                        color="#"+str(panels[-1].fill.fore_color.rgb)
                    except (ValueError,AttributeError,TypeError):
                        continue
                    cuts=[0]
                    if s.name=="Formula" and "\n" not in s.text and "=" in s.text:
                        from PIL import ImageFont
                        face=ImageFont.truetype("DejaVuSans-Bold.ttf",round(s.text_frame.paragraphs[0].runs[0].font.size.pt*2))
                        cuts=[face.getlength(s.text[:m.start()]) for m in re.finditer("=",s.text)]
                        cuts=[c for c in cuts if 0<c<w][:len(starts)-1] or [0]
                    for j,c in enumerate(cuts):
                        index=max(1,(j+1)*len(lines)//(len(cuts)+1))
                        if j==len(cuts)-1:
                            answer=next((k for k,line in enumerate(lines[1:],1) if re.search(
                                r"\b(?:we get|the answer is|the result is|this gives|that gives)\b",line,re.I)),None)
                            if answer is not None and answer>j:
                                index=answer
                        stop=starts[index]
                        info.setdefault("reveal_frames",[]).append(stop)
                        right=cuts[j+1] if j+1<len(cuts) else w
                        overlay("Equation reveal",x+c,y-5,right-c+1,h+10,0,stop,color)
                    info["actions"].append("Equation reveal")
            if config.get("cinema",True):
                idx=next((i for i,line in enumerate(lines) if re.search(r"\b(look|notice|watch|figure|graph|diagram|curve|matrix|equation)\b",line,re.I)),min(1,len(lines)-1))
                a=starts[idx]
                b=min(slide["frames"],starts[min(idx+2,len(lines)-1)] if idx+2<len(lines) else slide["frames"])
                if b-a>30:
                    o=overlay("Figure focus",-8,-8,1,1,a,b,"#000000")
                    o.update(zoom=1.055,points=[[0,round(x+w/2),round(y+h/2)]])
                    info["actions"].append("Figure focus")
            break
    return result
