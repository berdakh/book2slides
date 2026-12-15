"""Teaching preferences and deterministic, advisory lecture checks."""
import re
from fractions import Fraction
from math import ceil
from difflib import SequenceMatcher

LEVELS = {
    "audience":"Use the approved audience description.",
    "introductory":"Assume no prior coursework. Explain technical terms before using them.",
    "undergraduate":"Connect definitions to a concrete calculation and explain each step.",
    "graduate":"Explain assumptions, reasoning and limitations supported by the source.",
}
SPOKEN = """Write the exact words students will hear in one continuous classroom lecture.
Address them directly. Use natural phrasing, contractions where appropriate, and varied
sentence lengths. Explain why the idea works in language a listener can follow without
seeing the slide. Give each symbol a spoken meaning. Avoid stage directions, greetings
on each slide, canned transitions, and references to slides or imaginary student replies."""
PROFESSOR = """Speak as a university professor working through a problem with the class.
Begin with intuition, then name the concept. Pick the step students might find puzzling
and slow down there. Think aloud using 'we' and 'you' where they sound natural.
For example, explain the reason for a divisor before giving the quotient. Use that
pattern only where relevant. Answer rhetorical questions after giving students a moment
to think through the reasoning. A final comprehension question can stay open.
Link ideas by carrying a result or a puzzle forward. Vary the openings."""
STYLES = {
    "standard":"Use concise, natural spoken explanations.",
    "professor":PROFESSOR,
    "tutor":"Address one learner directly. Invite a prediction before explaining the answer.",
    "seminar":"Use discussion prompts and compare interpretations supported by the text.",
}
NOTICE = "These checks compare wording, numbers and pacing. Verify meaning and calculations against the source."


def options(parser):
    group = parser.add_argument_group("Lecture authoring")
    group.add_argument("--level",choices=LEVELS,default="audience")
    group.add_argument("--style",choices=STYLES,default="standard")
    group.add_argument("--worked-example",action="store_true")
    group.add_argument("--questions",action="store_true")


def preferences(args):
    if args.level=="audience" and args.style=="standard" and not args.worked_example and not args.questions:
        return {}
    if not args.model:
        raise ValueError("Teaching preferences require an AI model. The offline example has fixed scripts.")
    return {"teaching":dict(level=args.level,style=args.style,worked_example=args.worked_example,
                            questions=args.questions)}


def instructions(profile):
    if not profile:
        return ""
    lines = [LEVELS[profile["level"]],STYLES[profile["style"]]]
    if profile["worked_example"]:
        lines.append("Where the cited source contains a calculation, walk through its inputs, operations and result aloud. Never invent values.")
    if profile["questions"]:
        lines.append("Open with a conceptual question and end the last spoken script with a specific comprehension question.")
    return " ".join(lines)


SKIP = set("""about after again before being could every first follows going happen happens highlight
imagine means might other question remember should start their there these think those through together
understand using value values where which while would example across series technique calculates
calculate calculation consider shows shown changes change called because between until answer
explain introduction visualizing sample samples""".split())
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
NUMBERS = {word:str(n) for n,word in enumerate(ONES)}
for tens,word in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(),2):
    NUMBERS[word] = str(tens*10)
    for n,unit in enumerate(ONES[1:10],1):
        NUMBERS[word+" "+unit] = str(tens*10+n)


NUMBER_WORDS = re.compile(r"\b(?:"+"|".join(s.replace(" ","[ -]") for s in sorted(NUMBERS,key=len,reverse=True))+r")\b")


def arithmetic(text):
    """Check simple explicit equalities, never execute manuscript expressions."""
    normalized = text.casefold()
    for word,op in [("divided by","/"),("multiplied by","*"),("times","*"),("plus","+"),
                    ("minus","-"),("equals","="),("is","=")]:
        normalized = re.sub(r"\b"+word+r"\b",op,normalized)
    normalized = NUMBER_WORDS.sub(lambda m:NUMBERS[m[0].replace("-"," ")],normalized)
    value = r"(\d{1,12}(?:\.\d{1,8})?)"
    match = re.fullmatch(r"\s*"+value+r"\s*([+*/×÷−-])\s*"+value+r"\s*=\s*"+value+r"[.!]?\s*",normalized)
    if not match:
        return None
    x,op,y,answer = match.groups()
    a,b = Fraction(x),Fraction(y)
    if op in "/÷":
        if b==0:
            return "Division by zero is undefined."
        result = a/b
    elif op in "*×":
        result = a*b
    else:
        result = a+b if op=="+" else a-b
    if result!=Fraction(answer):
        return f"Check the calculation. The exact result is {result}."


def numbers(text):
    words = re.findall(r"\b(?:[a-z]+|\d+(?:\.\d+)?)\b",text.casefold())
    result = set()
    while words:
        pair = " ".join(words[-2:])
        if len(words)>1 and pair in NUMBERS:
            result.add(NUMBERS[pair])
            del words[-2:]
        else:
            word = words.pop()
            if word in NUMBERS or word[0].isdigit():
                result.add(NUMBERS.get(word,word))
    return result


def terms(text):
    return {word.rstrip("s") for word in re.findall(r"[^\W\d_]{5,}",text.casefold())
            if word not in SKIP and word not in NUMBERS}


def read_aloud(notes,body):
    """Advisory only. The editor never changes a professor's script."""
    spoken = re.findall(r"\w+",notes.casefold())
    slide = re.findall(r"\w+",body.casefold())
    if re.search(r"\b(this slide (shows|explains|introduces)|on (this|the next) slide|I(?:['’]ll| will) (show|ask|explain))\b|\[(pause|click|next slide)\]",notes,re.I):
        yield "Narration","Speak directly to students. Remove presentation directions."
    if spoken and (spoken==slide or (len(spoken)>8 and SequenceMatcher(None,spoken,slide).ratio()>.82)):
        yield "Narration","Explain why the idea works in your own words."
    if any(len(s.split())>35 for s in re.split(r"(?<=[.!?])\s+",notes)):
        yield "Pacing","Break the longest spoken sentence into shorter steps."
    if len(spoken)<12:
        yield "Narration","Check whether a listener needs one more step in the explanation."


def audit(board, blocks, wpm):
    profile = board.get("teaching",{})
    rows = board["slides"]
    slides = []
    previous = []
    total = sum(len(r["notes"].split()) for r in rows)
    target = board["target_words"]
    alerts = []
    if abs(total-target)>.2*target:
        alerts.append(f"Narration is {'shorter' if total<target else 'longer'} than planned by {abs(total-target)} words.")
    supported_math = any(b.get("math") or re.search(r"\d\s*[+*/=−-]\s*\d",b["text"])
                         or any(f.get("pdf",{}).get("kind")=="Equation" for f in b.get("figures",[]))
                         for b in blocks.values())
    example = False
    for i,row in enumerate(rows):
        notes = row["notes"]
        cited = "\n".join(blocks[k]["text"] for k in row["source_ids"])
        flags = []
        def flag(kind,message,excerpt=""):
            flags.append(dict(kind=kind,message=message,excerpt=excerpt))
        if "science" in row:
            flag("Scientific visual","Check the illustration, labels and parameters against the source.",row["science"]["note"])
        if "equation_edit" in row:
            flag("Equation","Verify this instructor equation against the cited source.",row["equation_edit"])
        lines = re.split(r"(?<=[.!?])\s+",notes)
        spoken = re.findall(r"\w+",notes.casefold())
        for kind,message in read_aloud(notes,row["body"]):
            flag(kind,message)
        for j,other in enumerate(previous,1):
            if min(len(spoken),len(other))<8:
                continue
            comparison = SequenceMatcher(None,spoken,other)
            if comparison.ratio()>=.78 or comparison.find_longest_match().size>=12:
                flag("Repetition",f"Rephrase the explanation shared with slide {j}.")
                break
        previous.append(spoken)
        source_terms = terms(cited) | terms(" ".join(b.get("title","") for b in blocks.values() if b.get("level")))
        source_numbers = numbers(cited)
        for sentence in [row["title"],row["body"],*lines]:
            error = arithmetic(sentence)
            if error:
                flag("Arithmetic",error,sentence)
            unseen = terms(sentence)-source_terms
            if len(unseen)>=3 and len(unseen)>=len(terms(sentence))*.6:
                flag("Source check","Check terms absent from the cited passages · "+", ".join(sorted(unseen)[:6]),sentence)
            extra = numbers(sentence)-source_numbers-{"1"}
            if extra:
                flag("Numbers","Check numbers absent from the cited passages · "+", ".join(sorted(extra)),sentence)
        if profile.get("questions"):
            if i==0 and "?" not in notes:
                flag("Question","Ask a conceptual question in the opening narration.")
            if i==len(rows)-1 and not notes.rstrip().endswith("?"):
                flag("Question","End with a question that checks understanding.")
        if len(numbers(notes))>=2 and re.search(r"\b(add|plus|subtract|minus|divide|multiply|times|sum|average|mean|square|squared|equals)\w*\b",notes,re.I):
            example = True
        slides.append(dict(id=row["id"],words=len(notes.split()),seconds=ceil(60*len(notes.split())/wpm),
                           flags=flags,locked=row["locked"],sources=row["source_ids"]))
    if profile.get("worked_example") and not example:
        if supported_math:
            index = next((i for i,r in enumerate(rows) if r["visual"] and "-eq" in r["visual"]),len(rows)-1)
            slides[index]["flags"].append(dict(kind="Worked example",message="Explain the given inputs, operation and result aloud.",excerpt=""))
        else:
            alerts.append("No source calculation detected. Check the source before adding an example.")
    return dict(words=total,target_words=target,seconds=ceil(total*60/wpm),target_seconds=ceil(target*60/wpm),
                wpm=wpm,slides=slides,alerts=alerts,notice=NOTICE,teaching=profile,
                findings=sum(len(s["flags"]) for s in slides)+len(alerts))


def guidance(board,blocks,wpm,index):
    report = audit(board,blocks,wpm)
    problems = report["slides"][index]["flags"]
    directions = [f["message"] for f in problems]
    if not directions:
        directions.append("Improve clarity and precision without introducing additional facts.")
    return directions


def text_report(report):
    lines = ["Lecture quality",report["notice"],
             f'{report["words"]} words · {report["seconds"]} seconds · target {report["target_seconds"]} seconds',
             *report["alerts"]]
    for i,item in enumerate(report["slides"],1):
        for flag in item["flags"]:
            lines.append(f'Slide {i} · {flag["kind"]} · {flag["message"]}')
            if flag["excerpt"]:
                lines.append(flag["excerpt"])
    return "\n".join(lines)


def spoken_calculations(text):
    """Verbalize exact whole-number equalities. Leave other math for validation."""
    def mean(match):
        values = re.findall(r"\d+",match[1])
        divisor,answer = int(match[2]),int(match[3])
        if divisor!=len(values) or sum(map(int,values))!=divisor*answer:
            return match[0]
        return f"the sum of {', '.join(values[:-1])} and {values[-1]}, divided by {divisor}, which gives {answer}"
    def binary(match):
        if arithmetic(match[0]):
            return match[0]
        op = {"+":"plus","-":"minus","−":"minus","/":"divided by","÷":"divided by","*":"times","×":"times"}
        return f"{match[1]} {op[match[2]]} {match[3]} equals {match[4]}"
    text = re.sub(r"\((\d{1,8}(?:\s*\+\s*\d{1,8}){1,9})\)\s*[/÷]\s*(\d{1,3})\s*=\s*(\d{1,9})(?!\w|\.\d)",mean,text)
    return re.sub(r"(?<![\w.+*/−-])(\d{1,9})\s*([+*/×÷−-])\s*(\d{1,9})\s*=\s*(\d{1,9})(?!\w|\.\d)",binary,text)


def prepare(row,profile,index,count):
    if not isinstance(row.get("notes"),str):
        return
    if profile.get("worked_example"):
        row["notes"] = spoken_calculations(row["notes"])
    if profile.get("questions") and index in (0,count-1):
        for field in ("body","title"):
            question = row[field]
            if isinstance(question,str) and question.endswith("?") and "?" not in row["notes"]:
                question = " ".join(question.split())
                row["notes"] = question+" "+row["notes"] if not index else row["notes"]+" "+question
                break
