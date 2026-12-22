"""Native scientific drawing primitives shared by the preview, PowerPoint and SVG."""
from b2s_story import STEPS, compute
from io import BytesIO
from xml.etree import ElementTree as ET
from math import hypot


def link(c,x,y,u,v,color,width=1.4):
    if isinstance(c,SVG):
        c.add("line",x1=x,y1=y,x2=u,y2=v,stroke="#"+color,**{"stroke-width":width})
    elif c.preview is not None:
        from PIL import ImageDraw
        ImageDraw.Draw(c.preview).line((x,y,u,v),fill="#"+color,width=round(width))
    else:
        from pptx.enum.shapes import MSO_CONNECTOR
        from pptx.util import Pt
        from pptx.dml.color import RGBColor
        line=c.slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT,*map(Pt,(x,y,u,v)))
        line.name="Connection"
        line.line.color.rgb=RGBColor.from_string(color)
        line.line.width=Pt(width)
        line.shadow.inherit=False


def arrow(c,x,y,u,v,color):
    link(c,x,y,u,v,color,2)
    length=hypot(u-x,v-y)
    dx,dy=(u-x)/length,(v-y)/length
    for side in [-1,1]:
        link(c,u,v,u-8*dx+side*4*dy,v-8*dy-side*4*dx,color,2)


def dense(c,counts,t,ink,accent):
    layers=[]
    for i,n in enumerate(counts):
        x=125+i*710/(len(counts)-1)
        step=min(43,155/max(1,n-1))
        ys=[345+(j-(n-1)/2)*step for j in range(n)]
        layers.append([(x,y) for y in ys])
        title="INPUT" if i==0 else "OUTPUT" if i==len(counts)-1 else f"HIDDEN {i}"
        c.text("Layer "+str(i),title+" · "+str(n),(x-54,218,117,24),[14,13,12],ink,True)
    wire="93A9BC" if ink=="FFFFFF" else "A5BACC"
    for left,right in zip(layers,layers[1:]):
        for x,y in left:
            for u,v in right:
                link(c,x,y,u,v,wire)
    for i,layer in enumerate(layers):
        for x,y in layer:
            fill=t.highlight if i==len(layers)-1 else accent
            c.shape(x-12,y-12,24,24,fill,True)
            if getattr(c,"slide",None) is not None:
                c.slide.shapes[-1].name=f"Story neuron {i}"
            c.shape(x-7,y-7,14,14,t.paper if i==0 else t.night,True)
            if i and i!=len(layers)-1:
                c.shape(x-4,y-4,8,8,fill,True)


def lstm(c,labels,t,ink,accent):
    # Standard cell without peephole connections. The lower bus feeds all four projections.
    def node(x,y,op):
        c.shape(x-17,y-17,34,34,t.highlight,True)
        c.text("Operation "+op,op,(x-8,y-15,23,30),[21],t.night,True)
    def gate(i,x):
        c.shape(x-63,341,126,55,t.tint)
        c.shape(x-63,341,4,55,t.accent)
        c.text("Gate "+str(i),labels[i],(x-52,343,112,25),[15,14,12],t.ink,True)
        c.text("Activation "+str(i),"tanh" if i==2 else "sigmoid",(x-52,368,110,23),[14],t.accent,True)
    c.text("Previous state","c(t−1)",(52,222,81,32),[19],ink,True)
    c.text("Cell state","c(t)",(833,222,75,32),[19],ink,True)
    c.text("Hidden state","h(t)",(833,280,75,32),[19],ink,True)
    c.text("Gate inputs","x(t), h(t−1)",(52,406,129,35),[18],ink,True)
    for x,u in [(128,194),(231,508),(546,821)]:
        arrow(c,x,238,u,238,accent)
    link(c,179,423,730,423,ink,2)
    for i,x in enumerate([212,367,526,730]):
        arrow(c,x,423,x,397,ink)
        gate(i,x)
    arrow(c,212,341,212,256,accent)
    link(c,367,341,367,296,accent,2)
    arrow(c,367,296,508,296,accent)
    arrow(c,526,341,526,314,accent)
    arrow(c,526,278,526,256,accent)
    arrow(c,730,341,730,314,accent)
    arrow(c,617,238,617,275,accent)
    c.shape(579,276,76,40,t.accent)
    c.text("State activation","tanh",(594,278,57,36),[17],"FFFFFF",True)
    arrow(c,655,296,712,296,accent)
    arrow(c,748,296,821,296,accent)
    for x,y,op in [(212,238,"×"),(526,238,"+"),(526,296,"×"),(730,296,"×")]:
        node(x,y,op)


class SVG:
    def __init__(self):
        self.root=ET.Element("svg",xmlns="http://www.w3.org/2000/svg",viewBox="32 210 896 288",
                             width="896",height="288")
        self.report=[]

    def add(self,tag,**attrs):
        return ET.SubElement(self.root,tag,{k:str(v) for k,v in attrs.items()})

    def shape(self,x,y,w,h,color,circle=False):
        if circle:
            self.add("ellipse",cx=x+w/2,cy=y+h/2,rx=w/2,ry=h/2,fill="#"+color)
        else:
            self.add("rect",x=x,y=y,width=w,height=h,fill="#"+color)

    def text(self,name,value,rect,sizes,color,bold=False):
        from b2s_layout import fit
        x,y,w,h=rect
        size,lines=fit(value,w,h,sizes,bold)
        for i,line in enumerate(lines):
            baseline=y+h/2+(i-(len(lines)-1)/2)*size*1.28+size*.34
            self.add("text",x=x,y=baseline,fill="#"+color,**{"font-size":size,
                     "font-family":"DejaVu Sans, sans-serif","font-weight":"bold" if bold else "normal"}).text=line


def svg(spec,palette):
    from b2s_science import draw,plot,validate,DIAGRAMS
    validate(spec)
    import b2s_motion as motion
    if spec["kind"] in motion.SCENES:
        import base64
        data=base64.b64encode(motion.poster(spec["kind"],spec["values"])).decode()
        return f'<svg xmlns="http://www.w3.org/2000/svg" width="1712" height="436"><image width="1712" height="436" href="data:image/png;base64,{data}"/></svg>'.encode()
    if spec["kind"] not in (*DIAGRAMS,*STEPS,"network","lstm"):
        return plot(spec,palette,"svg")
    canvas=SVG()
    canvas.shape(32,210,896,288,palette.paper)
    draw(canvas,spec,palette,palette.ink,palette.accent)
    return ET.tostring(canvas.root,encoding="utf-8",xml_declaration=True)


def equation_svg(source):
    from b2s_layout import formula,expression
    from matplotlib.mathtext import math_to_image
    from matplotlib.font_manager import FontProperties
    formula(source)
    buf=BytesIO()
    math_to_image("$"+expression(source).replace("\n"," ")+"$",buf,
                  prop=FontProperties(size=38,math_fontfamily="dejavusans"),format="svg")
    return buf.getvalue()


def export_assets(folder,rows,design):
    import csv
    import json
    from b2s_theme import THEMES
    from b2s_science import series
    from b2s_evidence import arithmetic
    dest=folder/"visuals"
    manifest=[]
    for i,row in enumerate(rows,1):
        spec=row.get("science")
        eq=row.get("equation")
        if not (spec or eq):
            continue
        dest.mkdir(exist_ok=True)
        name=f"slide-{i:03}"
        entry=dict(slide=i,title=row["title"],svg=name+".svg")
        if eq:
            data=equation_svg(eq)
            entry.update(kind="equation",expression=eq,check=arithmetic(eq))
            (dest/(name+".tex")).write_text(eq,encoding="utf8")
        else:
            kind=spec["kind"]
            data=svg(spec,THEMES[design.theme])
            entry.update(kind=kind,annotation=spec["note"])
            (dest/(name+".json")).write_text(json.dumps(spec,indent=2,ensure_ascii=False),encoding="utf8")
            if kind in ("valley","descent"):
                from b2s_motion import trajectory
                with (dest/(name+".csv")).open("w",newline="",encoding="utf8") as stream:
                    writer=csv.writer(stream)
                    writer.writerow(["update","x","y","loss"])
                    for j,point in enumerate(trajectory(kind,spec["values"])):
                        writer.writerow([j,*point])
            if kind in STEPS:
                names,_,_,_,weights,outputs=compute(spec["values"])
                with (dest/(name+".csv")).open("w",newline="",encoding="utf8") as stream:
                    writer=csv.writer(stream)
                    writer.writerow(["query",*names,"output"])
                    for token,row,out in zip(names,weights,outputs):
                        writer.writerow([token,*row,out])
            if kind in ("activation","wave","spectrum","quadratic","average","quantile"):
                x,y,means=series(spec)
                columns=[list(x)]
                if kind=="activation":
                    labels=["x",*spec["values"]]
                    columns.extend(y)
                else:
                    labels={"wave":["time_seconds","amplitude"],"spectrum":["frequency_hz","amplitude"],
                            "average":["sample","value"],"quadratic":["x","f(x)"],"quantile":["x","uniform_cdf"]}[kind]
                    columns.append(y)
                if means is not None:
                    labels.append("mean")
                    columns.append([""]*(spec["window"]-1)+list(means))
                with (dest/(name+".csv")).open("w",encoding="utf8",newline="") as file:
                    writer=csv.writer(file)
                    writer.writerow(labels)
                    writer.writerows(zip(*columns,strict=True))
        (dest/entry["svg"]).write_bytes(data)
        manifest.append(entry)
    if manifest:
        (dest/"index.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False),encoding="utf8")


def pipeline(c,labels,t,ink,accent):
    """Draw editable process illustrations using the concepts in each label."""
    import math
    import re
    width=(856-40*(len(labels)-1))/len(labels)
    for i,name in enumerate(labels):
        left=52+i*(width+40)
        x,y=left+width/2,297
        if i:
            arrow(c,left-33,y,left-7,y,accent)
        c.shape(left,226,width,201,t.tint)
        color=t.accent
        if re.search(r"wave|signal|audio|sound|sensor",name,re.I):
            for j in range(-8,9):
                h=10+66*abs(math.sin(j*.68))*math.exp(-j*j/70)
                c.shape(x+8*j-2,y-h/2,5,h,color)
        elif re.search(r"weight|network|neuron|model|layer",name,re.I):
            for a in (-22,22):
                for b in (-36,0,36):
                    link(c,x-47,y+a,x,y+b,color,2)
                    link(c,x,y+b,x+47,y+a,color,2)
            for dx,ys in [(-47,(-22,22)),(0,(-36,0,36)),(47,(-22,22))]:
                for dy in ys:
                    c.shape(x+dx-9,y+dy-9,18,18,t.highlight if dx==47 else color,True)
        elif re.search(r"predict|probabil|score|rank|classif|output",name,re.I):
            for j,h in enumerate([26,52,84,41,18]):
                c.shape(x-61+26*j,y+42-h,18,h,t.highlight if j==2 else color)
        elif re.search(r"matrix|vector|embedding|pixel|image",name,re.I):
            for j in range(5):
                for k in range(4):
                    c.shape(x-54+22*j,y-43+22*k,18,18,color if (j+k)%3 else t.highlight)
        else:
            for j,w in enumerate([100,74,92,65]):
                c.shape(x-50,y-35+21*j,w,9,t.highlight if j==0 else color)
        c.text("Node "+str(i+1),name,(left+12,355,width-22,63),[21,19,17,15,13],t.ink,True)
