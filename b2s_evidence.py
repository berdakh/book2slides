"""Citation-bound asset choices and small exact arithmetic checks."""
import ast
from fractions import Fraction
import re
from b2s_science import TEMPLATES,validate,template
from b2s_recommend import averages,tones,quadratic,diagram


def arithmetic(source):
    """Check plain numeric equalities only. Never evaluate a Python expression."""
    import operator
    def calculate(n):
        if isinstance(n,ast.Constant) and type(n.value) in (float,int):
            return Fraction(ast.get_source_segment(expression,n))
        if isinstance(n,ast.UnaryOp) and isinstance(n.op,(ast.USub,ast.UAdd)):
            return calculate(n.operand)*(-1 if isinstance(n.op,ast.USub) else 1)
        if isinstance(n,ast.BinOp):
            ops={ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv}
            return ops[type(n.op)](calculate(n.left),calculate(n.right))
        raise ValueError
    unknown="Symbolic expression · check manually"
    if len(source)>256:
        return unknown
    text=source.replace(r"\times","*").replace(r"\cdot","*").replace("−","-")
    text=re.sub(r"\\frac\{([^{}]+)\}\{([^{}]+)\}",r"((\1)/(\2))",text)
    parts=text.split("=")
    if len(parts)>2 and re.fullmatch(r"\s*[A-Za-z]\s*",parts[0]):
        parts.pop(0)
    if len(parts)<2:
        return unknown
    values=[]
    try:
        for part in parts:
            expression=part.strip()
            if not re.fullmatch(r"[0-9+*/.() \-]+",expression):
                return unknown
            values.append(calculate(ast.parse(expression,mode="eval").body))
    except ZeroDivisionError:
        return "Check equation · division by zero"
    except (SyntaxError,ValueError,TypeError,KeyError,RecursionError,OverflowError):
        return unknown
    if len(set(values))!=1:
        return "Check equation · unequal numeric values"
    return "Numeric equality checked · "+str(values[0])


def inferred(text):
    from b2s_story import from_text
    yield from from_text(text)
    from b2s_motion import suggest
    yield from suggest(text)
    for spec in (averages(text),quadratic(text),tones(text,"wave"),tones(text,"spectrum"),diagram(text)):
        if spec:
            try:
                yield validate(spec)
                if spec["kind"]=="flow":
                    yield validate(dict(spec,kind="pipeline"))
            except ValueError:
                continue
    if re.search(r"\b(?:lstm|long short[- ]term memory)\b",text,re.I):
        yield template("lstm")
    widths=set(re.findall(r"\b(?:dense|fully connected|feedforward|feed-forward)(?: neural)? network"
                          r"(?: with (?:layers?|widths?))?\s*[:=]?\s*([1-6](?:\s*(?:→|->|-)\s*[1-6]){1,5})(?!\d|\s*(?:→|->|-)\s*\d)",text,re.I))
    if len(widths)==1:
        yield dict(template("network"),values=[int(i) for i in re.findall(r"\d",widths.pop())])
    if re.search(r"\bquantiles?\b|inverse cdf",text,re.I):
        yield template("quantile")
    curves=[name for name in TEMPLATES["activation"][1] if re.search(r"\b"+name+r"\b",text,re.I)]
    if curves:
        yield dict(template("activation"),values=curves,note="Standard activation functions over the interval from −4 to 4.")


def options(ids,blocks,visuals):
    """Only local rows contain source asset keys. Never accept paths from a model."""
    from b2s_layout import formula
    choices=[]
    for key,item in visuals.items():
        if item["source"] not in ids:
            continue
        if "equation" in item:
            eq=item["equation"]
            try:
                _,width,_=formula(eq)
                if width>804*38/24:
                    continue
            except ValueError:
                continue
            choices.append(dict(kind="Equation",visual=key,detail=eq,check=arithmetic(eq)))
        else:
            choices.append(dict(kind="Textbook figure",visual=key,detail=item["caption"] or item["alt"] or "Source image",
                                check="Original figure · verify labels and crop"))
    text="\n".join(blocks[i]["text"] for i in ids)
    from b2s_motion import SCENES
    for spec in inferred(text):
        values=", ".join(map(str,spec["values"]))
        if "window" in spec:
            values+=f' · window {spec["window"]}'
        choices.append(dict(kind=TEMPLATES[spec["kind"]][0],science=spec,detail=values,
                            check="Local template · verify interpretation and units"))
        if spec["kind"] in SCENES:
            from b2s_ml import HINTS
            if spec["kind"] in HINTS:
                choices[-1]["teaching_hint"]=HINTS[spec["kind"]]
            choices[-1].update(check="Illustrative animation · verify settings",
                simulation_fields=[dict(label=n,minimum=lo,maximum=hi,decimals=digits)
                                   for n,lo,hi,_,digits in SCENES[spec["kind"]][2]])
    return choices


def assign(row,choice):
    if row.get("locked"):
        raise ValueError("Unlock the slide before changing its visual.")
    new=dict(row,visual=choice.get("visual"))
    for key in ("layout","science","equation_edit","figure_view"):
        new.pop(key,None)
    if "science" in choice:
        new["science"]=choice["science"]
    return new
