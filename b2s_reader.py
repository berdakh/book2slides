"""Offline CommonMark reader. Keep the manuscript as the source of truth."""
from dataclasses import dataclass, field
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote, urlsplit


@dataclass
class Block:
    id: str
    file: str
    start: int
    end: int
    kind: str
    text: str
    level: int = 0
    title: str = ""
    figures: list[dict] = field(default_factory=list)
    math: list[dict] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    refs: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def nodes(value):
    if isinstance(value, dict):
        yield value
        yield from nodes(value.get("c"))
    elif isinstance(value, list):
        for item in value:
            yield from nodes(item)


def plain(value):
    parts = []
    for node in nodes(value):
        kind, c = node["t"], node.get("c")
        if kind == "Str":
            parts.append(c)
        elif kind in ("Space", "SoftBreak", "LineBreak"):
            parts.append(" ")
        elif kind in ("Math", "Code"):
            parts.append(c[1])
    return "".join(parts)


def figure(block, root, c):
    path, caption = c[2]
    item = dict(path=path, alt=plain(c[1]), caption=caption, label=c[0][0])
    block.figures.append(item)
    try:
        url = urlsplit(path)
        local = Path(unquote(url.path))
        if url.scheme or url.netloc or local.is_absolute():
            raise ValueError
        asset = (root / local).resolve()
        if not asset.is_relative_to(root):
            raise ValueError
        if not asset.is_file():
            block.warnings.append(f"Missing figure {path}")
        else:
            checksum = sha256()
            with asset.open("rb") as stream:
                for chunk in iter(lambda: stream.read(65536), b""):
                    checksum.update(chunk)
            item["sha256"] = checksum.hexdigest()
    except (ValueError, RuntimeError, OSError):
        block.warnings.append(f"Blocked or unreadable figure {path}")


def read(path: Path) -> list[Block]:
    path = path.resolve(strict=True)
    if path.is_dir():
        return collection(path)
    if path.suffix.lower()==".txt":
        # Keep plain text literal. Do not follow Markdown links or open sidecar assets.
        blocks=[]
        lines=path.read_text(encoding="utf-8-sig").splitlines()
        start=0
        for end,line in enumerate(lines+[""]):
            if line.strip():
                continue
            if start<end:
                raw="\n".join(lines[start:end])
                key=sha256((path.name+"\0"+raw).encode()).hexdigest()[:12]
                blocks.append(Block(f"b-{key}-{start+1}",path.name,start+1,end,"Plain",raw))
            start=end+1
        if not blocks:
            raise ValueError("Empty text file")
        return blocks
    if path.suffix.lower() == ".pdf":
        from b2s_pdf import read_pdf
        return read_pdf(path)
    if path.suffix.lower() == ".tex":
        from b2s_tex import read_tex
        return resolve_labels(read_tex(path))
    text = path.read_text(encoding="utf-8")
    lines = text.split("\n")
    # A direct .venv/bin/book2slides-desktop launch need not activate the venv.
    private = (Path(sys.prefix)/"Scripts"/"pandoc.exe" if os.name=="nt" else Path(sys.prefix)/"bin/pandoc")
    pandoc = str(private) if sys.prefix != sys.base_prefix and private.is_file() else "pandoc"
    result = subprocess.run(
        [pandoc, "--sandbox", "-f", "commonmark_x+sourcepos+tex_math_dollars",
         "-t", "json"], input=text.encode(), capture_output=True, timeout=60)
    if result.returncode:
        raise ValueError("Markdown parsing failed. Check Pandoc and sourcepos support.")
    blocks, counts = [], {}
    consumed = 0
    positioned = []
    for outer in json.loads(result.stdout)["blocks"]:
        if not outer.get("c"):
            raise ValueError(f"Unsupported {outer['t']} after line {consumed}")
        attrs = outer["c"][1 if outer["t"] == "Header" else 0]
        if not isinstance(attrs, list) or len(attrs) != 3:
            raise ValueError(f"Cannot locate {outer['t']} after line {consumed}")
        pos = next((v for k, v in attrs[2] if k == "data-pos"), "")
        spans = [re.fullmatch(r"(\d+):\d+-(\d+):(\d+)", part)
                 for part in pos.split(";")]
        if not all(spans):
            raise ValueError(f"Missing source location after line {consumed}")
        start = min(int(m[1]) for m in spans)
        end = max(int(m[2]) - int(m[3] == "1") for m in spans)
        positioned.append((start, max(start, end), outer))
        consumed = end
    consumed = 0
    for i, (start, end, outer) in enumerate(positioned):
        # Pandoc lists can extend through the first line of the next block.
        limit = positioned[i+1][0] - 1 if i+1 < len(positioned) else len(lines)
        end = min(end, limit)
        while end > start and not lines[end-1].strip():
            end -= 1
        if end < start or any(s.strip() for s in lines[consumed:start-1]) or start <= consumed:
            raise ValueError(f"Unsupported Markdown near {path.name} line {consumed+1}")
        consumed = end
        raw = "\n".join(lines[start-1:end])
        content = outer["c"][1] if outer["t"] == "Div" else [outer]
        kind = content[0]["t"] if len(content) == 1 else "Group"
        key = sha256((path.name + "\0" + raw).encode()).hexdigest()[:12]
        counts[key] = counts.get(key, 0) + 1
        b = Block(f"b-{key}-{counts[key]}", path.name, start, end, kind, raw)
        blocks.append(b)
        if kind == "Header":
            b.level, _, inline = content[0]["c"]
            b.title = plain(inline)
        if kind not in ("Header", "Para", "Plain", "CodeBlock", "BulletList", "OrderedList"):
            b.warnings.append(f"Review unsupported {kind}, preserved as Markdown")
        for node in nodes(outer):
            t, c = node["t"], node.get("c")
            if t == "Image":
                figure(b, path.parent, c)
            if t == "Math":
                b.math.append(dict(kind=c[0]["t"], source=c[1]))
            if t == "Link" and c[2][0].startswith("#"):
                b.refs.append(c[2][0][1:])
            if t in ("RawInline", "RawBlock"):
                b.warnings.append("Raw markup retained without execution")
            if t in ("Header", "Div", "Span", "Image", "CodeBlock", "Link"):
                label = c[1 if t == "Header" else 0][0]
                if label:
                    b.labels.append(label)
        if kind != "CodeBlock":
            prose = re.sub(r"`[^`]*`", "", raw)
            b.labels.extend(re.findall(r"\\label\{([^}]+)\}", prose))
            b.refs.extend(re.findall(r"\\(?:eq)?ref\{([^}]+)\}", prose))
            b.refs.extend(re.findall(r"@((?:fig|eq|sec|tbl):[\w.-]+[\w-]|(?:fig|eq|sec|tbl):\w)", prose))
    if any(s.strip() for s in lines[consumed:]) or not blocks:
        raise ValueError(f"Empty or unsupported source near {path.name} line {consumed+1}")
    return resolve_labels(blocks)


def resolve_labels(blocks):
    labels = {}
    for b in blocks:
        for key in b.labels:
            labels.setdefault(key, []).append(b)
    for b in blocks:
        for label in set(b.labels + b.refs):
            if label not in labels:
                b.warnings.append(f"Unresolved reference {label}")
            elif len(labels[label]) > 1:
                b.warnings.append(f"Ambiguous label {label}")
        b.warnings = sorted(set(b.warnings))
    return blocks


def sections(blocks):
    """Each heading owns its direct content. Selection also includes children."""
    groups = []
    for block in blocks:
        if block.level or not groups:
            groups.append([])
        groups[-1].append(block)
    return groups


def select(blocks, section):
    if not section:
        return blocks
    chosen = set(section.split(","))
    if "" in chosen:
        raise ValueError("Empty section ID")
    active = None
    result = []
    for i, b in enumerate(blocks):
        if active is not None and b.level and b.level <= active:
            active = None
        if b.id in chosen and (i == 0 or b.level):
            chosen.remove(b.id)
            if active is None:
                active = b.level
        if active is not None:
            result.append(b)
    if chosen:
        raise ValueError("Unknown section. Run inspect to see section IDs.")
    labels = {name for b in blocks for name in b.labels}
    kept = {name for b in result for name in b.labels}
    from dataclasses import replace
    return [replace(b, warnings=b.warnings + [f"Reference outside selection {ref}"
                    for ref in sorted(set(b.refs) & (labels-kept))]) for b in result]


def scoped(path, section):
    if section and section.startswith("pages:"):
        if path.suffix.lower() != ".pdf":
            raise ValueError("Page ranges require a PDF")
        from b2s_pdf import read_pdf
        return read_pdf(path.resolve(),section[6:])
    return select(read(path),section)


def describe(blocks, wpm):
    for group in sections(blocks):
        b = group[0]
        words = sum(len(x.text.split()) for x in group)
        unit = "pages" if b.file.lower().endswith(".pdf") else "lines"
        print(f"{b.id}  {b.title or b.file}  {b.file} {unit} {b.start}–{group[-1].end}  "
              f"~{words/wpm:.2f} min")
        for item in group:
            for fig in item.figures:
                print(f"  {unit} {item.start} figure {fig['path']} {fig['alt']} {fig['caption']}")
            for eq in item.math:
                print(f"  L{item.start} {eq['kind']} {eq['source'].strip()}")
            for warning in item.warnings:
                print(f"  {item.file}:{item.start} {warning}")

def collection(folder):
    """Treat top-level, standalone Markdown and TeX documents as chapters."""
    files = sorted((p for p in folder.iterdir() if not p.name.startswith(".")
                    and p.suffix.lower() in {".md",".markdown",".tex"} and p.is_file()),
                   key=lambda p:(p.name.casefold(),p.name))
    if not 1 <= len(files) <= 256:
        raise ValueError("Choose a folder of 1–256 standalone Markdown or TeX chapters")
    if any(p.is_symlink() for p in files) or sum(p.stat().st_size for p in files)>16*1024**2:
        raise ValueError("Only regular chapter files totalling at most 16 MiB are supported")
    blocks = []
    seen = set()
    for path in files:
        part = read(path)
        level = min((b.level for b in part if b.level),default=1)
        for b in part:
            if b.id in seen:
                raise ValueError(f"Repeated source {b.file}. Choose the main book instead of its folder.")
            seen.add(b.id)
            if b.level:
                b.level = b.level-level+1
            b.warnings = [w for w in b.warnings if not w.startswith(("Unresolved reference ","Ambiguous label "))]
        if part[0].level != 1 or sum(b.level==1 for b in part)>1:
            for b in part:
                if b.level:
                    b.level += 1
            key = sha256(path.name.encode()).hexdigest()[:12]
            part.insert(0,Block(f"b-{key}-0",path.name,1,1,"Header",path.stem,1,path.stem))
        blocks.extend(part)
    return resolve_labels(blocks)
