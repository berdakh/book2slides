"""Procedural scientific illustrations. Shared by the editor, deck and video worker."""
import io
import json
import math
import re
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont
import b2s_ml

# Name, annotation, parameter definitions (label, minimum, maximum, default, decimals).
SCENES = {
    "descent": ("Gradient descent", "Illustration · The gradient of x² is 2x. Each update subtracts η times the gradient.",
                (("Learning rate η",.01,1,.15,2),("Starting x",-4,4,-3.5,1),("Updates",2,20,8,0))),
    "valley": ("Loss contours", "Illustration · Each ellipse connects points with equal loss. The target is the center.",
               (("Learning rate η",.01,.99,.85,2),("Curvature ratio",1,12,5,0),("Updates",2,20,10,0))),
    "oscillator": ("Harmonic motion", "Illustration · Uniform rotation projects onto a sinusoidal displacement.",
                   (("Amplitude",.1,2,1,1),("Cycles",1,5,2,0))),
    "interference": ("Wave superposition", "Illustration · Add the two displacements at the same position and time.",
                     (("Cycles A",1,6,2,0),("Cycles B",1,6,3,0),("Phase B (degrees)",0,360,0,0))),
}
SCENES.update(b2s_ml.SCENES)
PREFIX = "B2S-motion-v1 "
SIZE = (1712,436)
BG, PANEL, GRID = "#0B2035","#13304A","#26465D"
WHITE, MUTED, TEAL, GOLD, BLUE = "#F4FAFF","#AEC9DD","#47E4CC","#FFBB58","#9DABFF"


def check(kind, values):
    if not isinstance(kind,str) or kind not in SCENES or not isinstance(values,list):
        raise ValueError("Unknown animation.")
    fields=SCENES[kind][2]
    if len(values)!=len(fields):
        raise ValueError(f"Expected {len(fields)} parameters.")
    for v,(name,lo,hi,_,digits) in zip(values,fields):
        if type(v) not in (float,int) or not lo<=v<=hi or round(v,digits)!=v:
            raise ValueError(f"{name} must be {lo} to {hi} with up to {digits} decimal places.")


def defaults(kind):
    return [field[3] for field in SCENES[kind][2]]


def marker(kind,values):
    check(kind,values)
    return PREFIX+json.dumps([kind,values],separators=(",",":"))


def parse(name):
    if not name.startswith(PREFIX) or len(name)>180:
        raise ValueError("Invalid animation metadata.")
    kind,values=json.loads(name[len(PREFIX):])
    check(kind,values)
    return kind,values


def suggest(text):
    patterns={"descent":r"gradient descent|learning rate",
              "valley":r"loss (surface|landscape|contours?)|gradient descent",
              "oscillator":r"simple harmonic motion|sinusoidal (motion|displacement)",
              "interference":r"wave (interference|superposition)|superposition of waves"}
    patterns.update(b2s_ml.PATTERNS)
    for k,pattern in patterns.items():
        if re.search(r"\b(?:"+pattern+r")\b",text,re.I):
            yield dict(kind=k,values=defaults(k),note=SCENES[k][1])


def trajectory(kind,values):
    check(kind,values)
    if kind not in ("descent","valley"):
        raise ValueError("Choose an optimization scene.")
    rate,param,count=values
    x,y=(param,0) if kind=="descent" else (-3.6,2.4)
    ratio=1 if kind=="descent" else param
    result=[]
    for _ in range(int(count)+1):
        result.append((x,y,x*x/ratio+y*y))
        x,y=x*(1-2*rate/ratio),y*(1-2*rate)
    return result


@lru_cache(maxsize=32)
def font(size):
    return ImageFont.truetype("DejaVuSans-Bold.ttf",size)


def frame(kind,values,t):
    check(kind,values)
    t=max(0,min(1,t))
    if kind in b2s_ml.SCENES:
        return b2s_ml.render(kind,values,t)
    im=Image.new("RGB",SIZE,BG)
    d=ImageDraw.Draw(im)
    def label(x,y,s,size=26,color=WHITE,anchor="lm"):
        d.text((x,y),s,font=font(size),fill=color,anchor=anchor)
    def line(points,color=GRID,width=2):
        d.line(points,fill=color,width=width,joint="curve")
    def dot(x,y,r,color):
        d.ellipse((x-r,y-r,x+r,y+r),fill=color)
    def cursor(x,y):
        dot(x,y,21,BG)
        dot(x,y,16,GOLD)
        dot(x,y,6,WHITE)
    def grid(x0,x1,y0,y1):
        for j in range(9):
            x=x0+(x1-x0)*j/8
            line([(x,y0),(x,y1)])
        for j in range(5):
            y=y0+(y1-y0)*j/4
            line([(x0,y),(x1,y)])
    if kind in ("descent","valley"):
        path=trajectory(kind,values)
        rate,param,count=values
        z=t*count
        i=min(int(z),len(path)-1)
        f=max(0,min(1,((z-i)-.32)/.68))
        f=f*f*(3-2*f)
        a,b=path[i],path[min(i+1,len(path)-1)]
        x,y,_=[u+(v-u)*f for u,v in zip(a,b)]
        grid(72,1128,44,380)
        if kind=="descent":
            def pos(u,v=0):
                return 600+132*u,380-21*u*u
            line([pos(j/100) for j in range(-400,401)],TEAL,7)
            line([(600,44),(600,380)],MUTED)
            for j in [-4,-2,0,2,4]:
                label(600+j*132,406,str(j),21,MUTED,"mm")
            label(600,59,"L(x) = x²",34,WHITE,"mm")
            label(600,106,f"xₙ₊₁ = xₙ − {rate:g} × 2xₙ",27,MUTED,"mm")
            px,py=pos(x)
            line([(px,380),(px,py)],GOLD,3)
        else:
            def pos(u,v):
                return 600+64*u,212-64*v
            for j in range(12,0,-1):
                ry=15*j
                rx=ry*math.sqrt(param)
                d.ellipse((600-rx,212-ry,600+rx,212+ry),outline=("#285575" if j%2 else "#318A94"),width=3)
            label(75,410,f"L(x, y) = x² / {int(param)} + y²",24,MUTED)
            dot(600,212,8,TEAL)
            px,py=pos(x,y)
        trail=[pos(u,v) for u,v,_ in path[:i+1]]
        if kind=="valley":
            line(trail+[(px,py)],GOLD,5)
        for u,v in trail:
            dot(u,v,8,GOLD)
        cursor(px,py)
        d.rounded_rectangle((1180,24,1686,412),24,fill=PANEL)
        label(1214,69,f"UPDATE   {i:02}   /   {int(count):02}",24,TEAL)
        label(1214,130,f"η = {rate:g}",40)
        label(1214,196,f"x = {a[0]:.3f}"+(f"    y = {a[1]:.3f}" if kind=="valley" else ""),25,MUTED)
        line([(1214,240),(1650,240)],GRID)
        label(1214,283,"LOSS AT UPDATE",23,MUTED)
        label(1214,351,f"{a[2]:.4f}",51,GOLD)
    elif kind=="oscillator":
        amp,cycles=values
        r=84*amp
        theta=math.tau*cycles*t
        x,y=235+r*math.cos(theta),215-r*math.sin(theta)
        grid(510,1640,47,383)
        d.ellipse((235-r,215-r,235+r,215+r),outline=BLUE,width=5)
        line([(42,215),(423,215)])
        line([(235,30),(235,399)])
        line([(235,215),(x,y)],BLUE,6)
        label(510,26,f"y = {amp:g} sin(θ)",26,TEAL)
        label(1640,26,f"θ = {theta*180/math.pi:.0f}°",25,GOLD,"rm")
        wave=[(510+j,215-r*math.sin(math.tau*cycles*j/1130)) for j in range(1131)]
        line(wave,"#345D77",4)
        end=510+1130*t
        line(wave[:int(1130*t)+1]+[(end,y)],TEAL,7)
        for j in range(int(x),int(end),17):
            line([(j,y),(j+7,y)],GOLD,3)
        cursor(x,y)
        cursor(end,y)
        label(1640,409,"angle →",22,MUTED,"rm")
    else:
        fa,fb,phase=values
        label(32,74,"A",35,TEAL)
        label(32,188,"B",35,BLUE)
        label(32,333,"A + B",30,GOLD)
        for base,color in [(74,TEAL),(188,BLUE),(333,GOLD)]:
            line([(175,base),(1450,base)])
        curves=[[],[],[]]
        for j in range(1275):
            u=j/1274-t
            a=math.sin(math.tau*fa*u)
            b=math.sin(math.tau*fb*u+math.radians(phase))
            for pts,h in zip(curves,[74-43*a,188-43*b,333-43*(a+b)]):
                pts.append((175+j,h))
        line([(812,18),(812,421)],MUTED)
        for pts,color,base in zip(curves,[TEAL,BLUE,GOLD],[74,188,333]):
            line(pts,color,6)
            x,y=pts[637]
            dot(x,y,11,color)
            label(1490,base,f"{(base-y)/43:+.2f}",32,color)
    return im


def poster(kind,values):
    stream=io.BytesIO()
    frame(kind,values,.65).save(stream,"PNG",compress_level=1)
    return stream.getvalue()
