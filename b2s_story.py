"""A shared, editable example of single-head self-attention."""
import math
import re

EXAMPLE = ["Cats, 2, 1, 0, 1", "chase, 1, 0, 1, 4", "mice, 0, 2, 1, 2"]
STEPS = {
    "scores": ("01   Compare scores", "Read the last query across the keys. Scores are scaled logits."),
    "softmax": ("02   Normalize", "Divide each exponential by their sum. The unrounded weights sum to one."),
    "attention": ("03   Map attention", "Each row is a query. Darker cells carry more weight within that row."),
    "context": ("04   Mix values", "One output coordinate is the sum of the weighted value coordinates."),
}


def compute(rows):
    n = len(rows)
    names, scores, values = [], [], []
    if not 3 <= n <= 5:
        raise ValueError("Enter three to five tokens.")
    for i, row in enumerate(rows, 1):
        fields = [s.strip() for s in row.split(",")] if isinstance(row, str) else []
        if len(fields) != n+2 or not re.fullmatch(r"[^\W\d_][\w-]{0,7}", fields[0]):
            raise ValueError(f"Row {i} needs a short token, {n} scores and one value.")
        if fields[0] in names:
            raise ValueError("Use distinct token labels.")
        names.append(fields[0])
        try:
            numbers = list(map(float, fields[1:]))
        except ValueError:
            raise ValueError(f"Check the numbers in row {i}.") from None
        if not all(-99 <= x <= 99 for x in numbers):
            raise ValueError("Use finite numbers between −99 and 99.")
        scores.append(numbers[:-1])
        values.append(numbers[-1])
    exps = [[math.exp(x-max(row)) for x in row] for row in scores]
    weights = [[x/sum(row) for x in row] for row in exps]
    outputs = [sum(a*b for a,b in zip(row, values)) for row in weights]
    return names, scores, values, exps, weights, outputs


def draw(c, kind, rows, t, ink, accent):
    names, scores, values, exps, weights, outputs = compute(rows)
    n = len(names)
    def text(label, value, x, y, w, h, size=18, color=ink):
        c.text(label, value, (x,y,w,h), list(range(size,9,-1)), color, True)

    def cue(i):
        return f"Story {i:02}"

    if kind == "attention":
        w, h = 692/n, 184/n
        text("Axis", "QUERY  /  KEY", 52,218,148,29,14,accent)
        for j,name in enumerate(names):
            text("Key", name, 224+j*w,218,w-14,29)
        for i,row in enumerate(weights):
            y = 249+i*h
            text(cue(i), names[i],52,y,146,h-4)
            for j,p in enumerate(row):
                x = 210+j*w
                fill = "".join(f"{round(a+(b-a)*p):02X}" for a,b in zip((231,247,246),(1,63,80)))
                c.shape(x,y,w-5,h-4,fill)
                text("Weight",f"{p:.1%}",x+14,y,w-24,h-4,20,"FFFFFF" if p>.52 else "072336")
        return
    if kind == "scores":
        c.shape(52,226,207,201,t.night)
        text("Query", "QUERY",73,252,165,32,16,"8BE5D9")
        text("Token", names[-1],73,286,172,60,38,"FFFFFF")
        text("Operation","scaled Q · K",73,362,171,38,19,"FFFFFF")
        span = max(map(abs,scores[-1])) or 1
        lo = -span if min(scores[-1])<0 else 0
        scale = 386/(span-lo)
        zero = 446-lo*scale
        h = 201/n
        for i,(name,x) in enumerate(zip(names,scores[-1])):
            y = 226+i*h
            color = t.highlight if x==max(scores[-1]) else accent
            text(cue(i),name,297,y,142,h,22)
            c.shape(446,y+h/2-9,386,18,t.tint)
            if x:
                c.shape(zero+min(0,x)*scale,y+h/2-9,abs(x)*scale,18,color)
            c.shape(zero-1,y+h/2-14,2,28,ink)
            text("Score",f"{x:.3g}",844,y,64,h,20)
        return
    mix = kind == "context"
    headers = ("KEY","WEIGHT","VALUE","PRODUCT") if mix else ("KEY","SCORE","exp(s − max)","WEIGHT")
    for x,header in zip((60,212,356,538),headers):
        text("Column",header,x,216,139,32,16,accent)
    h = 183/n
    for i,name in enumerate(names):
        y = 250+i*h
        p = weights[-1][i]
        c.shape(52,y,622,h-5,t.tint)
        c.shape(52,y,5,h-5,t.highlight if p==max(weights[-1]) else t.accent)
        text(cue(i),name,66,y,139,h-5,19,t.ink)
        fields = ([f"{p:.1%}",f"×   {values[i]:.3g}",f"{p*values[i]:.3f}"] if mix else
                  [f"{scores[-1][i]:.3g}",f"{exps[-1][i]:.3g}",f"{p:.1%}"])
        for x,value in zip((212,356,538),fields):
            text("Term",value,x,y,134,h-5,20,t.ink)
    c.shape(694,250,214,178,t.night)
    text("Aggregate","OUTPUT" if mix else "DIVISOR",712,266,179,34,16,"8BE5D9")
    result = outputs[-1] if mix else sum(exps[-1])
    text(cue(n), f"{result:.3f}",712,302,181,63,38,"FFFFFF")
    text("Formula","Σ weight × value" if mix else "Σ exp(s − max)",712,373,183,32,17,"FFFFFF")


def from_text(text):
    """Only offer a numerical story when a complete marked table is present."""
    matches = re.findall(r"\battention table\s*\[([^\[\]]{1,1200})\]", text, re.I)
    if len(matches)!=1:
        return
    values = [line.strip() for line in matches[0].split(";")]
    try:
        compute(values)
    except ValueError:
        return
    for kind,(_,note) in STEPS.items():
        yield dict(kind=kind,values=values.copy(),note=note)
