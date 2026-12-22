"""Conservative, offline review of adjacent slides; never changes a saved project."""
from copy import deepcopy
from b2s_draft import check, fits_slide, FIELDS, META
from b2s_quality import terms, audit


def combined(a,b):
    # Skip custom formatting and any visual, even when they look identical.
    if any(r["locked"] or r["visual"] or set(r)!=FIELDS|META for r in (a,b)):
        return None
    if any(a[k]!=b[k] for k in ("model","prompt_version")):
        return None
    if set(a["source_ids"])!=set(b["source_ids"]):
        return None
    if a["title"]!=b["title"] and not terms(a["title"]) & terms(b["title"]):
        return None
    lines = list(dict.fromkeys(a["body"].splitlines() +
                    ([b["title"]] if a["title"]!=b["title"] else []) + b["body"].splitlines()))
    body = "\n".join(lines)
    if not fits_slide(a["title"],body):
        return None
    out = deepcopy(a)
    out.update(body=body, notes=a["notes"]+"\n\n"+b["notes"],
               review=list(dict.fromkeys(a["review"]+b["review"])))
    return out


def proposal(rows, indexes):
    result = deepcopy(rows)
    indexes = sorted(set(indexes))
    if len(result)-len(indexes)<2 or any(i<0 or i>=len(rows)-1 for i in indexes):
        raise ValueError("Keep at least two slides in the lecture.")
    if any(b==a+1 for a,b in zip(indexes,indexes[1:])):
        raise ValueError("Select non-overlapping pairs.")
    for i in reversed(indexes):
        row = combined(result[i],result[i+1])
        if row is None:
            raise ValueError("The pair is not eligible for a safe consolidation.")
        result[i:i+2] = [row]
    for i,row in enumerate(result,1):
        row["id"] = f"s{i}"
    return result


def candidates(rows,blocks,visuals):
    result = {}
    for i in range(len(rows)-1):
        row = combined(rows[i],rows[i+1])
        if row is not None:
            try:
                check(proposal(rows,[i]),blocks,visuals)
            except ValueError:
                continue
            result[i] = row
    return result


def review(rows,blocks,wpm,target):
    report = audit(dict(slides=rows,target_words=target),blocks,wpm)
    for row,item in zip(rows,report["slides"]):
        if len(row["body"].split())>24 or not fits_slide(row["title"],row["body"]):
            item["flags"].append(dict(kind="Readability",message="Consider shortening dense slide text while retaining the explanation in the notes.",excerpt=row["body"]))
        if not row["visual"] and not row.get("science") and not row.get("equation_edit"):
            item["flags"].append(dict(kind="Visual",message="Consider a meaningful figure or example if it supports this concept.",excerpt=""))
    return report


def apply(session,indexes,blocks,visuals):
    rows = proposal(session.rows,indexes)
    check(rows,blocks,visuals)
    session.remember()
    session.rows=rows
    session.index=min(session.index,len(rows)-1)
