"""Preserve Pandoc Office Math, add an explicit linear-math fallback for older viewers.

Pandoc's math-containing shape uses mc:Choice (a14) without mc:Fallback.
Some viewers, including LibreOffice Impress, then lose the ENTIRE shape.
Keep that choice unchanged; add a readable fallback shape. The fallback is
linear notation, not a typeset substitute for the native Office Math.
"""
from copy import deepcopy
from pathlib import Path
import os
import re
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

from lxml import etree

M="http://schemas.openxmlformats.org/officeDocument/2006/math"
A="http://schemas.openxmlformats.org/drawingml/2006/main"
MC="http://schemas.openxmlformats.org/markup-compatibility/2006"
A14="http://schemas.microsoft.com/office/drawing/2010/main"

SUB=str.maketrans("0123456789+-=()aehijklmnoprstuvx","₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")
SUP=str.maketrans("0123456789+-=()inT","⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁱⁿᵀ")


def index(value, table, operator):
    if not value:return ""
    if all(ord(c) in table for c in value):return value.translate(table)
    return operator+"("+value+")"


def linear(node):
    """Render common structured OMML without losing division or grouping.
    Raise for unknown constructs instead of silently inventing a formula.
    """
    qname=etree.QName(node)
    kind=qname.localname
    if qname.namespace==A14:
        return "".join(linear(x) for x in node if isinstance(x.tag,str))
    def part(key):
        value=node.find(f"{{{M}}}{key}")
        return linear(value) if value is not None else ""
    def prop(key,tag,default):
        value=node.find(f"{{{M}}}{key}/{{{M}}}{tag}")
        return value.get(f"{{{M}}}val",default) if value is not None else default
    if kind=="t":return node.text or ""
    if kind.endswith("Pr") or kind in ("ctrlPr","argPr"):return ""
    if kind=="f":return f"({part('num')}) / ({part('den')})"
    if kind=="rad":return f"√({part('e')})" if not part("deg") else f"root({part('deg')}, {part('e')})"
    if kind=="sSub":return part("e")+index(part("sub"),SUB,"_")
    if kind=="sSup":return part("e")+index(part("sup"),SUP,"^")
    if kind=="sSubSup":return part("e")+index(part("sub"),SUB,"_")+index(part("sup"),SUP,"^")
    if kind=="d":
        start=prop("dPr","begChr","(");end=prop("dPr","endChr",")");sep=prop("dPr","sepChr","|")
        return start+sep.join(linear(e) for e in node.findall(f"{{{M}}}e"))+end
    if kind=="nary":
        return prop("naryPr","chr","∑")+index(part("sub"),SUB,"_")+index(part("sup"),SUP,"^")+" "+part("e")
    if kind=="func":return part("fName")+part("e")
    if kind=="m":
        return "["+"; ".join(", ".join(linear(e) for e in row.findall(f"{{{M}}}e")) for row in node.findall(f"{{{M}}}mr"))+"]"
    if kind=="eqArr":return "; ".join(linear(e) for e in node.findall(f"{{{M}}}e"))
    if kind in ("m","oMath","oMathPara","r","e","sub","sup","num","den","deg","fName"):
        return "".join(linear(x) for x in node if isinstance(x.tag,str))
    raise ValueError("Unsupported Office Math fallback: "+kind)


def add_fallbacks(path):
    path=Path(path)
    count=unsupported=0
    descriptor,temp=tempfile.mkstemp(prefix=".math-",suffix=".pptx",dir=path.parent)
    os.close(descriptor)
    try:
        with ZipFile(path) as source,ZipFile(temp,"w",ZIP_DEFLATED) as target:
            for entry in source.infolist():
                data=source.read(entry.filename)
                if re.fullmatch(r"ppt/(?:slides/slide|notesSlides/notesSlide)\d+\.xml",entry.filename):
                    root=etree.fromstring(data)
                    changed=False
                    for alt in root.findall(f".//{{{MC}}}AlternateContent"):
                        if alt.find(f"{{{MC}}}Fallback") is not None:continue
                        choice=alt.find(f"{{{MC}}}Choice")
                        if choice is None or not choice.findall(f".//{{{A14}}}m"):continue
                        fallback=etree.SubElement(alt,f"{{{MC}}}Fallback")
                        for child in choice:
                            shape=deepcopy(child)
                            for math in shape.findall(f".//{{{A14}}}m"):
                                run=etree.Element(f"{{{A}}}r")
                                # Match surrounding text style; the fallback is linear.
                                display=math.find(f"{{{M}}}oMathPara") is not None
                                etree.SubElement(run,f"{{{A}}}rPr", **({"sz":"2400"} if display else {}))
                                para=math.getparent()
                                if display:
                                    props=para.find(f"{{{A}}}pPr")
                                    if props is not None:props.set("algn","ctr")
                                try:value=linear(math)
                                except ValueError:
                                    value="[Equation: see Markdown or Beamer source]";unsupported+=1
                                etree.SubElement(run,f"{{{A}}}t").text=value
                                math.getparent().replace(math,run)
                                count+=1
                            fallback.append(shape)
                        changed=True
                    if changed:data=etree.tostring(root,encoding="UTF-8",xml_declaration=True)
                target.writestr(entry,data)
        if count:os.replace(temp,path)
    finally:
        Path(temp).unlink(missing_ok=True)
    return {"linear_math_fallbacks":count,"unsupported_math_fallbacks":unsupported}
