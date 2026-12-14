"""Bounded TeX source reader. No TeX engine, shell, package loading or macro expansion."""
from bisect import bisect_right
from hashlib import sha256
from pathlib import Path
import re
from urllib.parse import quote

from b2s_reader import Block, figure

HEAD = {"part": 1, "chapter": 2, "section": 3, "subsection": 4,
        "subsubsection": 5, "paragraph": 6}
MATH = {"equation", "displaymath", "align", "gather", "multline", "math"}
VERBATIM = {"verbatim", "Verbatim", "lstlisting", "minted"}
LISTS = {"itemize": "BulletList", "enumerate": "OrderedList", "description": "List"}
TOKEN = re.compile(r"\\(?P<cmd>chapter|part|(?:sub){0,2}section|paragraph|input|include|begin|end|"
                   r"maketitle|tableofcontents|frontmatter|mainmatter|backmatter|clearpage|newpage|appendix)"
                   r"(?![a-zA-Z])\*?|\\\[|\$\$|\n[ \t]*\n+")
INLINE = re.compile(r"(?<!\\)\$(?!\$)(.*?)(?<!\\)\$|\\\((.*?)\\\)", re.S)
SUPPORTED = set(("label ref eqref autoref pageref cref Cref cite citep citet emph textbf textit texttt "
                 "textsf textsc underline url href footnote LaTeX TeX ldots dots item begin end "
                 "centering includegraphics caption small normalsize noindent linewidth textwidth "
                 "columnwidth quad qquad tag nonumber notag hfill par enquote vspace").split()) | set(HEAD)


def group(text, start, opening="{", closing="}"):
    while start < len(text) and text[start].isspace():
        start += 1
    if not text.startswith(opening, start):
        raise ValueError("Expected a braced argument")
    depth = 1
    pos = start + 1
    while pos < len(text):
        if text[pos] == "\\":
            pos += 2
            continue
        depth += (text[pos] == opening) - (text[pos] == closing)
        if depth == 0:
            return text[start+1:pos], pos+1
        pos += 1
    raise ValueError("Unclosed argument")


def argument(text, pos):
    optional = re.match(r"\s*\[", text[pos:pos+256])
    if optional:
        _, pos = group(text, pos, "[", "]")
    return group(text, pos)


def uncomment(text):
    # Keep original line numbers, escaped percent signs and literal code.
    literal = None
    lines = []
    for line in text.split("\n"):
        if literal is None:
            found = re.search(r"\\begin\{(verbatim\*?|Verbatim|lstlisting|minted)\}", line)
            comment = re.search(r"(?<!\\)(?:\\\\)*%",line)
            if found and (not comment or found.start()<comment.start()):
                literal = found[1]
            elif comment:
                line = line[:comment.end()-1]
        if literal and "\\end{"+literal+"}" in line:
            literal = None
        lines.append(line)
    return "\n".join(lines)


def readable(title):
    return " ".join(re.sub(r"\\(?:emph|textbf|textit|texttt)\{([^{}]*)\}", r"\1", title).split())


class Reader:
    def __init__(self, root):
        self.root = root
        self.blocks = []
        self.stack = []
        self.counts = {}
        self.paths = []
        self.used = self.files = 0
        self.pending = []
        self.custom = set()

    def local(self, name, parent, image=False):
        name = name.strip()
        if not name or Path(name).is_absolute() or any(c in name for c in "\\{}#$:~\0"):
            raise ValueError(f"Blocked nonlocal or dynamic path {name}")
        bases = [self.root, parent]
        suffixes = [""]
        if image:
            bases += self.paths
            if not Path(name).suffix:
                suffixes += [".png", ".jpg", ".jpeg", ".pdf"]
        else:
            if not Path(name).suffix:
                name += ".tex"
            if Path(name).suffix.lower() != ".tex":
                raise ValueError("Only .tex files may be included")
        for base in bases:
            for suffix in suffixes:
                candidate = (base / (name+suffix)).resolve()
                if candidate.is_relative_to(self.root) and candidate.is_file():
                    return candidate
        raise ValueError(f"Missing or blocked {'figure' if image else 'include'} {name}")

    def parse(self, path):
        if path in self.stack:
            raise ValueError("Include cycle " + " → ".join(p.name for p in self.stack+[path]))
        self.files += 1
        self.used += path.stat().st_size
        if self.files > 256 or len(self.stack) >= 16 or self.used > 16*1024**2:
            raise ValueError("Textbook include limit exceeded (16 levels, 256 visits, 16 MiB)")
        self.stack.append(path)
        file = path.relative_to(self.root).as_posix()
        text = uncomment(path.read_text(encoding="utf8"))
        starts = [m.start() for m in re.finditer("\n", text)]
        line = lambda i: bisect_right(starts,i)+1
        pos = 0
        document = re.search(r"\\begin\s*\{document\}",text)
        if document:
            pos = document.end()
            preamble = text[:document.start()]
            self.custom.update(re.findall(
                r"\\(?:newcommand|renewcommand|providecommand|def)\*?\s*\{?\s*\\([A-Za-z]+)",preamble))
            for m in re.finditer(r"\\graphicspath\s*",preamble):
                spec,_ = group(preamble,m.end())
                for name in re.findall(r"\{([^{}]+)\}",spec):
                    folder = (self.root/name).resolve()
                    if folder.is_relative_to(self.root):
                        self.paths.append(folder)
            for m in re.finditer(r"\\(?:newcommand|renewcommand|providecommand|def|input|include|includeonly|write)\b",preamble):
                self.pending.append(f"{file}:{line(m.start())} Preamble command ignored {m[0]}")
        start = pos

        def emit(a,b,kind="Para",level=0,title="",env="",formula=None):
            raw = text[a:b].strip()
            if not raw:
                return
            a += len(text[a:b])-len(text[a:b].lstrip())
            key = sha256((file+"\0"+raw).encode()).hexdigest()[:12]
            self.counts[key] = self.counts.get(key,0)+1
            block = Block(f"b-{key}-{self.counts[key]}",file,line(a),line(a+len(raw)-1),
                          kind,raw,level,readable(title))
            self.blocks.append(block)
            if kind == "CodeBlock":
                return
            block.labels = re.findall(r"\\label\s*\{([^{}]+)\}",raw)
            block.refs = [s.strip() for names in re.findall(
                r"\\(?:ref|eqref|autoref|pageref|cref|Cref)\*?\s*\{([^{}]+)\}",raw)
                          for s in names.split(",")]
            if formula is not None:
                block.math.append(dict(kind="InlineMath" if env=="math" else "DisplayMath",
                                       source=formula.strip()))
                if env in ("align","gather","multline"):
                    block.warnings.append("Multi-line math retained. Review and split before rendering.")
            else:
                for m in INLINE.finditer(raw):
                    block.math.append(dict(kind="InlineMath",source=(m[1] or m[2] or "").strip()))
            caption = ""
            match = re.search(r"\\caption\*?(?![a-zA-Z])",raw)
            if match:
                caption,_ = argument(raw,match.end())
            for m in re.finditer(r"\\includegraphics\*?(?![a-zA-Z])",raw):
                name,_ = argument(raw,m.end())
                try:
                    asset = self.local(name,path.parent,True)
                except ValueError as exc:
                    block.warnings.append(str(exc))
                    block.figures.append(dict(path=name,alt=caption,caption=caption,label=""))
                    continue
                rel = quote(asset.relative_to(self.root).as_posix())
                figure(block,self.root,[[next(iter(block.labels),""),[],[]],
                                         [dict(t="Str",c=caption)],[rel,caption]])
                if asset.suffix.lower() not in (".png",".jpeg",".jpg"):
                    block.warnings.append("Convert the original figure to PNG or JPEG for export.")
                    block.figures[-1].pop("sha256",None)
            if kind == "Unsupported":
                block.warnings.append(f"Unsupported environment {env} retained for review")
            for eq in block.math:
                for cmd in sorted(set(re.findall(r"\\([A-Za-z]+)",eq["source"])) & self.custom):
                    block.warnings.append(f"Unexpanded math command \\{cmd}")
            if formula is None:
                commands = set(re.findall(r"\\([A-Za-z]+)",INLINE.sub("",raw)))
                for cmd in sorted(commands-SUPPORTED):
                    block.warnings.append(f"Unexpanded command \\{cmd}")
            if not title and kind=="Para" and re.fullmatch(r"\\label\s*\{[^{}]+\}",raw):
                block.kind = "Label"

        try:
            while (m := TOKEN.search(text,pos)):
                pos = m.end()
                if m.start() and text[m.start()-1]=="\\":
                    continue
                cmd = m["cmd"]
                emit(start,m.start())
                if cmd in HEAD:
                    title,pos = argument(text,pos)
                    label = re.match(r"[ \t]*(?:\n[ \t]*)?\\label\s*\{[^{}\n]+\}",text[pos:pos+512])
                    if label:
                        pos += label.end()
                    emit(m.start(),pos,"Header",HEAD[cmd],title)
                elif cmd in ("input","include"):
                    name,pos = group(text,pos)
                    target = self.local(name,path.parent)
                    self.parse(target)
                elif cmd == "begin":
                    name,inside = group(text,pos)
                    env = name.rstrip("*")
                    close = re.compile(r"\\end\s*\{"+re.escape(name)+r"\}").search(text,inside)
                    if not close:
                        raise ValueError(f"Unclosed environment {name}")
                    pos = close.end()
                    kind = ("Figure" if env=="figure" else "CodeBlock" if env in VERBATIM
                            else "Equation" if env in MATH else LISTS.get(env,"Unsupported"))
                    emit(m.start(),pos,kind,env=env,formula=text[inside:close.start()] if env in MATH else None)
                elif cmd == "end":
                    env,pos = group(text,pos)
                    if env == "document":
                        start = len(text)
                        break
                    raise ValueError(f"Unexpected end of {env}")
                elif m[0] in ("$$",r"\["):
                    end = "$$" if m[0]=="$$" else r"\]"
                    stop = text.find(end,pos)
                    if stop<0:
                        raise ValueError("Unclosed display equation")
                    emit(m.start(),stop+2,"Equation",formula=text[pos:stop])
                    pos = stop+2
                start = pos
            emit(start,len(text))
            if document and start!=len(text) and not re.search(r"\\end\s*\{document\}",text):
                raise ValueError("Unclosed document environment")
        except (ValueError,OSError,RuntimeError) as exc:
            raise ValueError(f"{file}:{line(pos)} {exc}") from exc
        self.stack.pop()


def read_tex(path):
    reader = Reader(path.parent)
    reader.parse(path)
    if not reader.blocks:
        raise ValueError(f"No chapter content in {path.name}")
    reader.blocks[0].warnings.extend(reader.pending)
    return reader.blocks
