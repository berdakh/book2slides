"""Small, transparent numerical models for AI lessons. All weights are illustrative."""
import math
from functools import lru_cache
from PIL import Image,ImageDraw,ImageFont

TOKEN=("Focus token",1,3,2,0)
TEMP=("Temperature",.2,3,1,1)
SCENES={
    "tokens":("Tokenization","Toy word vocabulary · Repeated words reuse the same integer ID.",
              (("First ID",1,90,10,0),)),
    "embedding":("Embedding lookup","Illustrative vectors · An ID selects a row. Distance between IDs has no semantic meaning.",
                 (("Vector scale",.5,2,1,1),)),
    "position":("Positional encoding","Sinusoidal example · Add the position signal to the token embedding.",
                (("First position",0,8,0,0),)),
    "transformer":("Transformer block","Pre-norm decoder · Each sublayer adds its result back to the residual stream.",
                   (("Blocks",1,4,2,0),)),
    "projection":("Query, key and value","Toy projections · The same input produces three vectors using different learned matrices.",
                  (TOKEN,)),
    "heads":("Multi-head attention","Two toy heads · Each normalizes its own scores. Concatenate outputs, then project.",
             (TOKEN,TEMP)),
    "matmul":("Matrix multiplication","Row by column · Multiply paired entries, then add to get one output cell.",
              (("Top left of A",-5,5,2,0),("Bottom right of B",-5,5,3,0))),
    "backprop":("Backpropagation","One weight · Propagate the loss derivative backward, then take a gradient step.",
                (("Input x",1,4,2,0),("Weight w",.1,2,1.5,1),("Learning rate",.01,.1,.05,2))),
    "generate":("Next-token generation","Toy decoder · Append the most probable token and use the longer prefix for the next step.",
                (TEMP,)),
    "derive":("Softmax derivation","Subtracting the maximum preserves softmax ratios and keeps exponentials bounded.",
              (("First logit",-3,3,1,0),("Second logit",-3,3,2,0),("Third logit",-3,3,0,0))),
}
PATTERNS={
 "tokens":r"tokeni[sz](?:e|ation|er|ing)|vocabulary construction",
 "embedding":r"(?:word|token) embeddings?|embedding (?:lookup|matrix)",
 "position":r"positional? (?:encoding|embeddings?)",
 "transformer":r"transformers?|decoder block",
 "projection":r"qkv|quer(?:y|ies),? keys? (?:and )?values?|query projections?",
 "heads":r"multi[- ]head (?:self[- ])?attention",
 "matmul":r"matrix (?:multiplication|product)|matmul",
 "backprop":r"back[- ]?propagation|backward pass",
 "generate":r"autoregressive (?:text )?(?:generation|decoding)|next[- ]token prediction",
 "derive":r"softmax"}
WORDS=("cats","chase","mice")
VECTORS=((.8,.3),(-.2,.9),(.7,.4))
MATRICES=(((1,0),(0,1)),((0,1),(1,0)),((1,1),(1,-1)))


def probabilities(scores,temperature=1):
    exp=[math.exp((s-max(scores))/temperature) for s in scores]
    return [v/sum(exp) for v in exp]


def project(vector,matrix):
    return tuple(sum(x*y for x,y in zip(vector,column)) for column in zip(*matrix))


def attention(index,temp):
    result=[]
    for W in MATRICES[:2]:
        q=project(VECTORS[index],W)
        scores=[sum(x*y for x,y in zip(q,k))/math.sqrt(2) for k in VECTORS]
        p=probabilities(scores,temp)
        result.append((p,sum(a*b for a,b in zip(p,[1,4,2]))))
    return result


def backward(x,w,eta):
    y=x*w
    residual=y-1
    grad=residual*x
    return y,residual**2/2,residual,grad,w-eta*grad


def stages(kind,v):
    if kind=="transformer":
        return int(v[0])*4
    return dict(tokens=6,embedding=3,position=3,projection=3,heads=3,matmul=4,
                backprop=5,generate=3,derive=4)[kind]


def pair(row):
    return "[ "+"   ".join(f"{x:.2f}" for x in row)+" ]"


@lru_cache(maxsize=32)
def font(size):
    return ImageFont.truetype("DejaVuSans-Bold.ttf",size)


def render(kind,v,t,question=False):
    bg,panel,edge="#0B2035","#142F49","#2D526B"
    white,muted,teal,gold,blue="#F5FAFF","#A8C4DC","#4CE3CE","#FFC364","#ACAFFF"
    im=Image.new("RGB",(1712,436),bg)
    d=ImageDraw.Draw(im)
    count=stages(kind,v)
    z=min(count-1e-8,count*t)
    step=int(z)
    u=min(1,(z-step)*1.65)
    u=u*u*(3-2*u)
    def text(x,y,s,size=29,color=white,center=False):
        s=str(s)
        d.text((x,y),s,fill=color,font=font(size),anchor="mm" if center else "lm")
    def card(x,y,w,h,accent=None,fill=panel):
        d.rounded_rectangle((x,y,x+w,y+h),radius=16,fill=fill,outline=accent or edge,width=4 if accent else 2)
    def center(x,y,s,size=30,color=white):
        text(x,y,s,size,color,True)
    def link(x,y,x2,y2,active=True,color=gold):
        d.line((x,y,x2,y2),fill=color if active else edge,width=4)
        if active:
            a=x+(x2-x)*u
            b=y+(y2-y)*u
            d.ellipse((a-10,b-10,a+10,b+10),fill=color)
    def bar(x,y,w,p,color):
        d.rounded_rectangle((x,y,x+w,y+18),8,fill=edge)
        if w*p>1:
            d.rounded_rectangle((x,y,x+w*p,y+18),8,fill=color)
    def cell(x,y,w,h,label,active=False,color=gold,size=32):
        card(x,y,w,h,color if active else None)
        center(x+w/2,y+h/2,label,size,color if active else white)
    d.rectangle((0,428,round(t*1711),435),fill=teal)
    if kind=="tokens":
        words=(*WORDS,"mice","chase","cats")
        text(48,47,"INPUT    /    lowercase words",25,teal)
        text(48,374,"WORD IDs",24,muted)
        text(1260,47,"VOCABULARY",25,teal)
        for i,word in enumerate(words):
            x=40+i*195
            cell(x,102,177,91,word,i==step)
            if i<=step:
                link(x+88,194,x+88,247,i==step)
                cell(x,250,177,85,int(v[0])+WORDS.index(word),i==step,teal,37)
        for i,word in enumerate(WORDS):
            if i<=step:
                cell(1250,92+99*i,400,81,f"{word}    →    {int(v[0])+i}",word==words[step])
    elif kind in ("embedding","position"):
        rows=VECTORS if kind=="position" else [tuple(a*v[0] for a in row) for row in VECTORS]
        if kind=="embedding":
            text(53,48,"TOKEN ID",24,muted)
            text(458,48,"EMBEDDING TABLE",24,teal)
            text(1095,48,"TWO DIMENSIONS",24,muted)
            for x in range(1060,1641,58):
                d.line((x,88,x,376),edge,2)
            for y in range(88,377,48):
                d.line((1060,y,1640,y),edge,2)
            for i,(a,b) in enumerate(rows):
                y=90+103*i
                cell(51,y,290,82,f"{WORDS[i]}   ·   {10+i}",step==i)
                link(342,y+41,435,y+41,step==i)
                cell(438,y,458,82,pair((a,b)),step==i,teal)
                if i<=step:
                    f=u if i==step else 1
                    px,py=1190+175*a*f,376-144*b*f
                    d.ellipse((px-11,py-11,px+11,py+11),fill=gold if i==step else teal)
                    text(px+17,py+(23 if i==0 else -23),WORDS[i],23)
        else:
            for x,title in zip((52,335,831,1330),("TOKEN","EMBEDDING","[ sin p, cos p ]","SUM")):
                text(x,45,title,24,teal)
            for i,(a,b) in enumerate(rows):
                p=int(v[0])+i
                s,c=math.sin(p),math.cos(p)
                y=85+106*i
                cell(42,y,256,83,f"{WORDS[i]} · {p}",i==step,size=27)
                cell(318,y,374,83,pair((a,b)),i==step,teal)
                center(749,y+41,"+",39,muted)
                cell(803,y,375,83,pair((s,c)),i==step,blue)
                link(1180,y+41,1282,y+41,i==step)
                if i<step or (i==step and u>.55):
                    cell(1286,y,382,83,pair((a+s,b+c)),i==step)
    elif kind=="transformer":
        text(50,48,f"DECODER    /    BLOCK  {step//4+1}  OF  {int(v[0])}",26,teal)
        text(1130,48,"RESIDUAL CONNECTIONS",23,muted)
        for i,(title,sub) in enumerate([("Norm","scale inputs"),("Attention","mix past tokens"),("Norm","scale inputs"),("Feed-forward","transform each token")]):
            x=48+i*415
            active=i==step%4
            card(x,175,330,135,gold if active else None)
            center(x+165,218,title,33,white)
            center(x+165,270,sub,23,teal)
            link(x+330,242,x+410,242,active)
        for x in (30,860):
            d.line([(x,242),(x,113),(x+785,113),(x+785,212)],blue,4)
            center(x+785,242,"+",40,blue)
        center(856,370,("Normalize the input","Apply a causal mask, then add the skip connection","Normalize the updated state","Apply the same network at each position, then add the skip connection")[step%4],27,gold)
    elif kind=="projection":
        i=int(v[0])-1
        text(57,52,"INPUT VECTOR",24,teal)
        cell(52,116,410,94,WORDS[i],True)
        cell(52,229,410,94,pair(VECTORS[i]),True,teal)
        for j,(name,W) in enumerate(zip(("QUERY","KEY","VALUE"),MATRICES)):
            y=36+129*j
            color=(teal,blue,gold)[j]
            link(464,216,673,y+50,step==j,color)
            card(678,y,436,101,color if step==j else None)
            text(710,y+50,name,29,color)
            for r,row in enumerate(W):
                center(1010,y+29+43*r,f"{row[0]}     {row[1]}",26)
            link(1115,y+50,1247,y+50,j==step,color)
            if j<=step:
                cell(1250,y,407,101,pair(project(VECTORS[i],W)),j==step,color)
    elif kind=="heads":
        idx=int(v[0])-1
        heads=attention(idx,v[1])
        for j,(p,out) in enumerate(heads):
            x=39+j*559
            color=(teal,blue)[j]
            card(x,31,524,358,color if j==step else None)
            text(x+27,79,f"HEAD {j+1}   /   {WORDS[idx]}",28,color)
            for i,w in enumerate(p):
                y=149+i*65
                text(x+26,y,WORDS[i],26)
                bar(x+139,y-9,235,w*(u if j==step else 1 if j<step else 0),color)
                text(x+393,y,f"{w:.1%}",24,color)
            text(x+26,346,f"Weighted value    {out:.3f}",26)
        text(1180,79,"CONCATENATE",24,muted)
        cell(1170,121,507,91,pair([h[1] for h in heads]),step==2)
        link(1423,214,1423,273,step==2)
        cell(1170,275,507,91,"Output projection",step==2,teal)
    elif kind=="matmul":
        A=((int(v[0]),1),(3,2))
        B=((1,2),(4,int(v[1])))
        C=[project(row,B) for row in A]
        r,c=divmod(step,2)
        for j,(x,M,name) in enumerate(((120,A,"A   /   ROW"),(690,B,"B   /   COLUMN"),(1260,C,"C   /   PRODUCT"))):
            center(x+165,50,name,26,(teal,blue,gold)[j])
            for i in range(2):
                for k in range(2):
                    shown=j<2 or (not question and 2*i+k<=step)
                    cell(x+k*172,94+i*109,156,94,M[i][k] if shown else "·",
                         (i==r,k==c,(i,k)==(r,c))[j],(teal,blue,gold)[j],39)
        center(569,194,"×",55,muted)
        center(1136,194,"=",55,muted)
        center(856,366,"Which products should we add?" if question else f"({A[r][0]} × {B[0][c]})  +  ({A[r][1]} × {B[1][c]})   =   {C[r][c]}",37,gold)
    elif kind=="backprop":
        x,w,eta=v
        y,loss,res,grad,new=backward(x,w,eta)
        text(52,49,"FORWARD    /    TARGET = 1",24,teal)
        for i,s in enumerate([f"x = {x:g}    w = {w:g}",f"ŷ = wx = {y:.2f}",f"L = ½(ŷ − 1)² = {loss:.2f}"]):
            if question and i:
                s="Prediction ?" if i==1 else "Loss ?"
            if i: link(537+(i-1)*573,136,624+(i-1)*573,136,step==i-1,teal)
            cell(52+573*i,90,483,92,s,step<=1 and i==step+1,teal)
        text(52,239,"BACKWARD    /    CHAIN RULE",24,blue)
        for i,s in enumerate([f"w − {eta:g} × g = {new:.3f}",f"g = (ŷ − 1)x = {grad:.2f}",f"∂L / ∂ŷ = {res:.2f}"]):
            if i: link(624+(i-1)*573,330,537+(i-1)*573,330,step==4-i,blue)
            if step>=4-i:
                cell(52+573*i,285,483,92,s,step==4-i,gold)
    elif kind=="generate":
        choices=[("chase","sleep","run"),("mice","toys","birds"),("today","outside","again")]
        prefix=["cats"]+[r[0] for r in choices[:step]]
        text(54,50,"CURRENT PREFIX",25,teal)
        for i,word in enumerate(prefix):
            cell(48+i*233,98,208,85,word,i==step,teal)
        text(53,248,"GREEDY CHOICE    /    APPEND",24,muted)
        cell(50,285,421,94,"+  "+choices[step][0],True)
        link(475,332,868,332)
        card(982,31,684,364)
        text(1022,76,"NEXT TOKEN    /    TOY LOGITS",24,blue)
        for i,p in enumerate(probabilities((3,1.8,1),v[0])):
            y=150+84*i
            text(1022,y,choices[step][i],29)
            bar(1197,y-9,302,p*u,gold if i==0 else blue)
            text(1520,y,f"{p:.1%}",26)
    else:
        ex=[math.exp(x-max(v)) for x in v]
        rows=[("Logits",list(map(int,v))),("Subtract max",[int(x-max(v)) for x in v]),
              ("Exponentiate",[f"{x:.3f}" for x in ex]),("Divide by sum",[f"{p:.1%}" for p in probabilities(v)])]
        for i,(title,nums) in enumerate(rows):
            y=36+i*97
            text(60,y+38,title,29,gold if i==step else muted)
            for j,num in enumerate(nums):
                cell(510+j*385,y,350,76,num if i<=step else "·",i==step,teal if i<3 else gold)
    return im

HINTS={
 "tokens":"Build a word vocabulary from left to right. Ignore case and punctuation.",
 "embedding":"Watch three lookup rows become points. Change the scale to stretch the coordinates.",
 "position":"Compare the same words at different starting positions using two sinusoidal coordinates.",
 "transformer":"Trace the attention and feed-forward sublayers. The upper paths carry residuals.",
 "projection":"Choose 1 for cats, 2 for chase or 3 for mice. Multiply the row vector by each matrix.",
 "heads":"Choose 1 for cats, 2 for chase or 3 for mice. Compare two unmasked heads using values 1, 4 and 2.",
 "matmul":"Match the highlighted row with the highlighted column to calculate one cell at a time.",
 "backprop":"Fit a one-weight model to a target of one. Follow the chain rule back to the parameter.",
 "generate":"Try different temperatures. Greedy decoding keeps the same winner as confidence changes.",
 "derive":"Change any logit and follow the four steps of numerically stable softmax."}
