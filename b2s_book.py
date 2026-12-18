"""Bounded, local textbook planning and course-level evidence reports."""
import re

MAX_WORDS = 1050
MAX_BLOCKS = 20
MAX_BYTES = 18000


def chapter_keys(blocks):
    """Return stable chapter identities from top-level headings, files or page bands."""
    levels = [b.level for b in blocks if b.level and not re.fullmatch(r"Page \d+", b.title)]
    explicit = [b.level for b in blocks if b.level and re.match(r"^chapter\b",b.title,re.I)]
    parts = [b for b in blocks if b.level and re.search(
        r"^part\s+(?:\d+|[IVXLCDM]+)\b|\(part\s+(?:\d+|[IVXLCDM]+)\)", b.title, re.I)]
    if not explicit and parts and len({b.file for b in blocks}) == 1:
        first = next((b for b in blocks if b.level and not re.fullmatch(r"Page \d+", b.title)), None)
        anchors = {b.id for b in parts}
        if first is not None:
            anchors.add(first.id)
        current = None
        for b in blocks:
            if b.id in anchors:
                current = (b.id, b.title)
            yield current or (first.id, first.title)
        return
    tex = [b.level for b in blocks if b.file.lower().endswith(".tex") and b.level==2]
    top = min(explicit or tex or levels, default=1)
    current = None
    previous_file = None
    for b in blocks:
        if b.file != previous_file:
            current = None
        previous_file = b.file
        if b.level == top and not re.fullmatch(r"Page \d+", b.title):
            current = (b.id, b.title)
        if current is None:
            if b.file.lower().endswith(".pdf"):
                start = (b.start-1)//25*25+1
                yield (f"{b.file}:{start}", f"Pages {start}–{start+24}")
            else:
                yield (b.file,b.file)
        else:
            yield current


def segments(blocks):
    """Keep each original block intact, including its figures and equations."""
    groups = []
    chunk = []
    key = None
    words = size = 0
    for b, chapter in zip(blocks, chapter_keys(blocks)):
        n, length = len(b.text.split()), len(b.text.encode("utf8"))
        # Keep PDF headings with their page wherever possible.
        same_page = bool(chunk and chunk[-1].file == b.file and
                         b.file.lower().endswith(".pdf") and chunk[-1].start == b.start)
        if chunk and (chapter != key or (not same_page and
                (words+n > MAX_WORDS or size+length > MAX_BYTES or len(chunk)>=MAX_BLOCKS or
                 (b.level and words>=350)))):
            groups.append((key,chunk))
            chunk, words, size = [], 0, 0
        key = chapter
        chunk.append(b)
        words += n
        size += length
    if chunk:
        groups.append((key,chunk))
    return groups


class Book:
    model = "offline-book"

    def outline(self, blocks, audience, consent):
        lessons = []
        for chapter, group in segments(blocks):
            headings = [b.title for b in group if b.title and not re.fullmatch(r"Page \d+",b.title)]
            title = (headings[-1] if headings else
                     next((b.title for b in group if b.title), "Selected reading"))
            # Repeated headings remain valid; instructors can rename each unit.
            review = ["Check learning objectives and lecture scope."]
            if sum(len(b.text.split()) for b in group)>MAX_WORDS or sum(len(b.text.encode()) for b in group)>MAX_BYTES:
                review.append("A large indivisible source passage exceeds the target. Review or split the manuscript before generation.")
            if any("No text detected" in w for b in group for w in b.warnings):
                review.append("OCR required for one or more pages.")
            lessons.append(dict(title=title,objectives=[f"Explain {title} in your own words." if headings else "Explain the central concepts in the selected passages."],
                                prerequisites=[],source_ids=[b.id for b in group],review=review))
        return dict(lessons=lessons)


def hierarchy(plan):
    from b2s_reader import Block
    blocks = [Block(**b) for b in plan["sources"]]
    by_id = {b.id:key for b,key in zip(blocks,chapter_keys(blocks))}
    chapters = {}
    for i,l in enumerate(plan["lessons"],1):
        keys = list(dict.fromkeys(by_id[k] for k in l["source_ids"]))
        key,title = keys[0]
        if len(keys)>1:
            title += " (cross-chapter lecture)"
        chapter = chapters.setdefault(key,dict(title=title,lectures=[]))
        chapter["lectures"].append(i)
    return list(chapters.values())


def coverage(plan, teams):
    """Citations are traceability, not proof that each passage is taught correctly."""
    mapping = {b["id"]:dict(file=b["file"],start=b["start"],end=b["end"],slides=[])
               for b in plan["sources"]}
    for t in teams:
        if "edited" in t.state:
            rows = [r["source_ids"] for r in t.state["edited"]]
        else:
            rows = [[t.ids[k] for k in r["sources"]] for r in t.results.get("slides",{}).get("slides",[])]
        for i,ids in enumerate(rows,1):
            for key in set(ids):
                mapping[key]["slides"].append(dict(lecture=t.number,slide=i))
    missing = [k for k,v in mapping.items() if not v["slides"]]
    return dict(total=len(mapping),covered=len(mapping)-len(missing),missing=missing,passages=mapping)


def knowledge(teams, current, limit=6):
    """Bound cross-course context; retrieve relevant earlier units beyond neighbors."""
    def terms(text):
        return set(re.findall(r"[a-zA-Z]{4,}",text.casefold()))
    query=terms(current.lesson["title"]+" "+" ".join(current.lesson["objectives"]+current.lesson["prerequisites"])+" "+" ".join(current.source.values()))
    ranked=[]
    for t in teams[:current.number-1]:
        rows=t.state.get("edited",t.results.get("slides",{}).get("slides",[]))
        if not rows:
            continue
        titles=[r["title"] for r in rows]
        score=len(query & terms(t.lesson["title"]+" "+" ".join(titles+t.lesson["objectives"])))
        ranked.append((score,t.number,dict(number=t.number,title=t.lesson["title"],taught=titles[:10],objectives=t.lesson["objectives"][:4])))
    return [r[2] for r in sorted(ranked,reverse=True)[:limit]]


def quality_report(plan,teams):
    import b2s_quality as qa
    import b2s_lesson as teaching
    reports={}
    for t in teams:
        if not all(k in t.results for k in ("slides","notes","visuals")):
            continue
        board=t.board()
        reports[str(t.number)]=dict(local=qa.audit(board,t.blocks,t.brief["wpm"]),
                                    visual=teaching.visual_coverage(board["slides"]),
                                    teaching=teaching.report(t,board["slides"]))
    return dict(coverage=coverage(plan,teams),chapters=hierarchy(plan),lectures=reports)


def knowledge_index(teams):
    """Human-readable index of the reviewed teaching sequence, not a semantic verifier."""
    entries=[]
    for t in teams:
        rows=t.state.get("edited",t.results.get("slides",{}).get("slides",[]))
        entries.append(dict(lecture=t.number,title=t.lesson["title"],objectives=t.lesson["objectives"],
                            prerequisites=t.lesson["prerequisites"],slide_titles=[r["title"] for r in rows],
                            citations=t.lesson["source_ids"]))
    return entries
