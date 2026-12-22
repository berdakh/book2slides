"""Teaching targets and objective mapping shared by the agent team and local editors."""
from html import escape
from math import ceil
import b2s_quality as quality

DENSITIES = {"concise": (2, 4, 3), "balanced": (3, 6, 5), "detailed": (5, 10, 8)}
DEFAULT_DENSITY = "concise"


def slide_range(values):
    """Soft automatic target per bounded source unit; explicit count takes precedence."""
    if values["slides"]:
        return (values["slides"],) * 3
    return DENSITIES[values.get("density", DEFAULT_DENSITY)]


PURPOSES=("opening","concept","example","comparison","practice","summary","check")


DELIVERY = {
    "opening":"Give the class a concrete puzzle to carry into the lesson.",
    "concept":"Explain the mechanism and why it matters. Clarify one likely misunderstanding.",
    "example":"Work from known inputs through each operation aloud. Interpret the result.",
    "comparison":"Hold one condition fixed and explain what changes and why.",
    "practice":"Invite a prediction, then reason through the supported answer.",
    "summary":"Connect the takeaway to the original puzzle in fresh words.",
    "check":"Test whether students can apply the reasoning to the cited material.",
}


def defaults(plan):
    return dict(level="audience",style="professor",minutes=0,slides=0,wpm=plan["wpm"],
                worked_example=True,questions=True,density=DEFAULT_DENSITY)


def validate(values):
    if values.get("density", DEFAULT_DENSITY) not in DENSITIES:
        raise ValueError("Choose a slide density.")
    if values["level"] not in quality.LEVELS or values["style"] not in quality.STYLES:
        raise ValueError("Choose a listed teaching level and style.")
    for key,low,high in [("minutes",0,20),("slides",0,10),("wpm",60,200)]:
        if type(values[key])!=int or not low<=values[key]<=high or (key=="slides" and values[key]==1):
            raise ValueError("Choose a valid "+key+" target.")
    if any(type(values[k])!=bool for k in ("worked_example","questions")):
        raise ValueError("Invalid teaching preference.")


def budget(minutes,wpm,seconds,slides):
    if minutes:
        return minutes*wpm
    # Automatic timing allows a full explanation even for a short paragraph.
    return min(3600,max(120*slides,round(seconds*wpm/60)))


def spec(team):
    values=team.brief
    low, high, preferred=slide_range(values)
    # Keep narration time independent of automatic deck compression.
    target=budget(values["minutes"],values["wpm"],team.lesson["estimated_seconds"],values["slides"] or 6)
    return dict(**values,word_target=target,slide_range=[low,high],preferred_slides=preferred,
                instructions=quality.instructions(values))


def allocation(total,purposes):
    """Assign a smaller share to bookends and extra time to examples."""
    weights=[{"opening":2,"summary":2,"check":2,"example":5}.get(k,4) for k in purposes]
    targets=[round(total*sum(weights[:i])/sum(weights)) for i in range(len(weights)+1)]
    return [b-a for a,b in zip(targets,targets[1:])]


def clock(seconds):
    return f"{seconds//60}:{seconds%60:02}"


def mapping(team):
    original=team.results["slides"]["slides"]
    if "edited" not in team.state:
        return original
    # Keep a mapping through reorder and narration edits. Avoid guessing after a rewrite.
    items=[]
    for row in team.state["edited"]:
        matches=[r for r in original if [team.ids[k] for k in r["sources"]]==row["source_ids"]
                 and r["title"].strip()==row["title"] and r["body"].split()==row["body"].split()]
        items.append(matches[0] if len(matches)==1 else {})
    return items


def visual_coverage(rows):
    """Measure the actual canvas, excluding branding, speaker notes and title text."""
    text_only=[]
    long_bodies=[]
    for i,row in enumerate(rows,1):
        if not (row.get("visual") or row.get("science") or row.get("equation_edit")):
            text_only.append(i)
        if sum(word!="•" for word in row["body"].split())>24:
            long_bodies.append(i)
    return dict(total=len(rows),with_visual=len(rows)-len(text_only),
                text_only=text_only,over_twenty_four_words=long_bodies)


def visual_summary(rows):
    data=visual_coverage(rows)
    lines=[f'{data["with_visual"]} of {data["total"]} slides have a visual']
    for key,label in [("text_only","Text only"),("over_twenty_four_words","Over twenty-four body words")]:
        if data[key]:
            lines.append(label+" · "+", ".join(map(str,data[key])))
    return "\n".join(lines)


def report(team,rows):
    objectives=team.lesson["objectives"]
    links=mapping(team)
    stages=[r.get("purpose","unmapped") for r in links]
    targets=allocation(spec(team)["word_target"],stages)
    coverage=[[] for _ in objectives]
    result=[]
    for i,(row,link,stage,target) in enumerate(zip(rows,links,stages,targets,strict=True),1):
        for j in link.get("objectives",[]):
            coverage[j-1].append(i)
        count=len(row["notes"].split())
        result.append(dict(title=row["title"],purpose=stage,words=count,target=target,short=count<target*.75,
                           seconds=ceil(60*count/team.brief["wpm"]),objectives=link.get("objectives",[])))
    return dict(slides=result,coverage=[dict(objective=o,slides=c) for o,c in zip(objectives,coverage)],
                words=sum(r["words"] for r in result),target=sum(targets),
                seconds=sum(r["seconds"] for r in result),wpm=team.brief["wpm"])


def write(path,team,rows):
    info=report(team,rows)
    text=['<!doctype html><meta charset="utf-8"><title>Teaching plan</title>',
          '<style>body{font:17px/1.55 system-ui;max-width:850px;margin:5% auto;color:#19364b}h2,b{color:#007568}article{border-top:1px solid #ccdce0;padding:1em 0;break-inside:avoid}p{white-space:pre-wrap}</style>',
          '<h1>'+escape(team.lesson["title"])+'</h1>',
          f'{clock(info["seconds"])} estimated · {info["words"]} of {info["target"]} target words · {info["wpm"]} wpm',
          '<p>'+escape(visual_summary(rows)).replace('\n','<br>')+'</p>',
          '<h2>Approved objectives</h2>']
    for item in info["coverage"]:
        refs=", ".join(map(str,item["slides"]))
        text.append('<p>'+escape(item["objective"])+' · '+("Slides "+refs if refs else "Check alignment")+'</p>')
    text.append('<h2>Teaching sequence</h2>')
    text.extend('<p>'+escape(step)+'</p>' for step in team.results["curriculum"]["sequence"])
    text.append('<h2>Speaker scripts</h2>')
    for i,(row,summary) in enumerate(zip(rows,info["slides"]),1):
        text.append(f'<article><b>{i}. {escape(row["title"])}</b> · {escape(summary["purpose"])} · '
                    f'{clock(summary["seconds"])} · {summary["words"]} / {summary["target"]} words'
                    '<p>'+escape(row["notes"])+'</p></article>')
    path.write_text("\n".join(text),encoding="utf8")
