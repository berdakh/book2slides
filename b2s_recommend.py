"""Lecture-wide illustration planning from slide citations, without network access."""
from copy import deepcopy
import re

from b2s_science import DIAGRAMS,template,validate

NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)"
COUNT = {"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,"eight":8,"nine":9,"ten":10}


def protected(row):
    return bool(row.get("visual") or "equation_edit" in row or "science" in row)


def averages(text):
    if not re.search(r"moving average|rolling (?:mean|average)|window(?:ed)? (?:mean|average)",text,re.I):
        return
    counts = set()
    for m in re.finditer(r"\b(\d{1,3}|two|three|four|five|six|seven|eight|nine|ten)[ -]sample (?:moving average|window)\b"
                         r"|\bwindow (?:size|length|of)(?: is| =)? (\d{1,3})\b",text,re.I):
        token = (m[1] or m[2]).lower()
        counts.add(int(token) if token.isdigit() else COUNT[token])
    lists = set()
    for m in re.finditer(r"\b(?:samples?|values|window)\s*(?:are|contains|=|:)?\s*\[?("+NUMBER+
                         r"(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+)"+NUMBER+r")+)(?![\w.]*\d)",text,re.I):
        if re.match(r"[a-zA-Z%/]|\s*,?\s*(?:and\s+)?[+-]?\d",text[m.end():]):
            continue
        lists.add(tuple(map(float,re.findall(NUMBER,m[1]))))
    if len(lists)==len(counts)==1:
        return dict(template("average"),values=list(lists.pop()),window=counts.pop())


def tones(text,kind):
    # The renderer simulates one second at 256 Hz with unit sine amplitudes.
    if not all(re.search(pattern,text,re.I) for pattern in
               (r"\b(?:sine|sinusoid)",r"unit[ -]amplitude|amplitude (?:one|1)\b",
                r"\b(?:sampl\w*|rate)\b[^.\n]{0,40}\b256\s*Hz\b",r"\b(?:one|1)[ -]second\b")):
        return
    if re.search(r"\d\s*(?:,|and)\s*\d+\s*Hz|[+-]\d+\s*Hz|\d\s*kHz",text,re.I):
        return
    frequencies = []
    for m in re.finditer(r"(?<![\w.+-])(\d+(?:\.\d+)?)\s*Hz\b",text,re.I):
        f = float(m[1])
        if f==256 and re.search(r"\b(?:sampl\w*|rate)\b[^.\n]{0,40}$",text[:m.start()],re.I):
            continue
        if f not in frequencies:
            frequencies.append(f)
    if frequencies:
        return dict(template(kind),values=frequencies)


def quadratic(text):
    text = text.replace("−","-").replace("²","^2").replace("^{2}","^2")
    matches = re.findall(r"\b(?:y|f\(x\))\s*=\s*([+-]?(?:\d+(?:\.\d+)?)?)\s*x\^2\s*"
                         r"([+-])\s*(\d+(?:\.\d+)?)?\s*x\s*([+-])\s*(\d+(?:\.\d+)?)"
                         r"(?![\w.]*\d|\s*[+*/^-]|[a-zA-Z])",text)
    if len(matches)==1:
        a,sign,b,last,c = matches[0]
        return dict(template("quadratic"),values=[float(a+"1" if a in ("","-","+") else a),
                                                 float(sign+(b or "1")),float(last+c)])


def diagram(text):
    for line in text.splitlines():
        parts = re.split(r"\s*(?:→|->)\s*",line.strip().rstrip("."))
        if 2<=len(parts)<=4:
            return dict(kind="flow",values=parts,note="Follow the sequence from left to right.")
        m = re.fullmatch(r"(.{1,32}?) (?:includes|consists of|comprises) (.+)",line.strip().rstrip("."),re.I)
        if m:
            items = re.split(r",\s*(?:and )?| and ",m[2])
            if 2<=len(items)<=3:
                return dict(kind="map",values=[m[1],*items],note="Each branch names a component of the central concept.")
    if re.search(r"moving average",text,re.I) and re.search(r"equal weight",text,re.I) and re.search(r"advances|slides|shift",text,re.I):
        return dict(template("flow"),note="Each sample in the window contributes equally.")


def recommend(row,blocks):
    if protected(row):
        return dict(status="Existing visual",reason="Review the current visual in the studio. It will be preserved.")
    if row["locked"]:
        return dict(status="Locked",reason="Unlock this slide in the studio to request a suggestion.")
    passages = [blocks[k]["text"] for k in row["source_ids"]]
    if not any(p.strip() for p in passages):
        return dict(status="Needs sources",reason="Assign a passage in Sources before generating a visual.")
    text = "\n".join(passages)
    focus = (row["title"]+" "+row["body"]).lower()
    kind = "map" if re.search("concept|types|components|parts|categories",focus) else "flow"
    if re.search(r"pipeline|system|processing chain",focus):
        kind = "blocks"
    spec = None
    reason = "Review the cited ideas and decide whether a diagram would help."
    if re.search(r"\b(?:fft|spectrum|frequenc\w*|peaks?|waveform|tones?|time domain|signal in time)\b",focus):
        mode = "spectrum" if re.search("fft|spectrum|frequenc|peak",focus) else "wave"
        spec = tones(text,mode)
        reason = ("Unit sine waves sampled at 256 Hz for one second. Verify the frequencies."
                  if spec else "Check the tone frequencies, amplitude, sampling rate and duration before plotting.")
    elif re.search(r"\bquantiles?\b|inverse cdf",focus) and re.search(r"\bquantiles?\b|inverse cdf",text,re.I):
        spec = template("quantile")
        reason = "Illustrative uniform distribution, not textbook data. Shows how to read a quantile from a CDF."
    elif re.search(r"quadratic|polynomial|parabola|roots?|x²|x\^2",focus):
        spec = quadratic(text)
        reason = "Check the coefficients of the cited quadratic." if spec else "A complete quadratic with explicit terms is needed."
    elif re.search(r"mean|window|sample|average",focus):
        spec = averages(text)
        reason = ("Sample list and window size found together in the citations." if spec else
                  "Check the sample sequence and window size. No unambiguous numeric series was found.")
    if not spec:
        spec = diagram(text)
        if spec:
            reason = "The cited passage describes a sequence or a relationship between concepts."
    if spec:
        try:
            validate(spec)
        except ValueError as exc:
            return dict(status="Check inputs",reason=str(exc))
        return dict(status="Suggested",science=spec,reason=reason,
                    **({"kind":spec["kind"]} if spec["kind"] in DIAGRAMS else {}))
    return dict(status="Text only",reason=reason,kind=kind)


def illustrated(row,spec):
    if protected(row) or row["locked"] or not row["source_ids"]:
        raise ValueError("A visual can only be added to an unlocked, cited text slide.")
    result = dict(row,science=deepcopy(validate(spec)))
    result.pop("layout",None)
    return result


def apply_batch(session,choices):
    if not choices:
        return
    rows = session.rows.copy()
    for i,spec in choices.items():
        rows[i] = illustrated(rows[i],spec)
    session.remember()
    session.rows = rows
    session.index = min(choices)
