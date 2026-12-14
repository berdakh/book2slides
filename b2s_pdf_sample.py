"""Small original PDF textbook and reviewed offline scripts for the desktop demo."""
from pathlib import Path

LESSONS = [
    ("Reading a sampled signal", "A window selects consecutive values from a longer recording.",
     "The first three samples are 2, 8 and 5. The final sample is outside the window.",
     "Which samples count?", "Take three consecutive values.",
     "Read the signal from left to right. Where does the window begin, and where does it end?",
     "Inside the first window", "The selected values are 2, 8 and 5.",
     "Follow the green points. The first value is two, the next is eight and the last is five. The gray point lies outside our window."),
    ("Energy in a window", "Squaring each sample gives its contribution to total energy.",
     "The squares of 2, 8 and 5 are 4, 64 and 25. Their sum is 93.",
     "What contributes most?", "Compare the squared sample values.",
     "Which sample would you expect to contribute most to the energy? Look at the largest amplitude first.",
     "Sum the squared values", "The window has an energy of 93.",
     "Read the last column of the table. Four plus sixty-four plus twenty-five gives ninety-three. The middle sample contributes the most."),
    ("Mean square amplitude", "Divide the energy by the number of samples in the window.",
     "The window contains 3 samples. Its energy is 93 and its mean square is 31.",
     "Why divide by window length?", "Compare energy per sample.",
     "A longer recording can have more total energy simply because it contains more samples. How could we account for that?",
     "Compute the mean square", "Divide 93 by 3 to obtain 31.",
     "Take the energy of ninety-three and divide it by three samples. The mean square is thirty-one. This gives the average squared amplitude.")]


def sample_pdf(path, image):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.lib.colors import HexColor
    c = Canvas(str(path),pagesize=(540,680),invariant=True)
    c.setTitle("Digital Signal Processing")
    navy,teal,muted = "#102D42","#00766B","#4A6075"
    def text(x,y,value,size=12,color=navy,font="Helvetica"):
        c.setFillColor(HexColor(color))
        c.setFont(font,size)
        c.drawString(x,y,value)
    for n,(title,lead,body,*_) in enumerate(LESSONS,1):
        c.bookmarkPage(str(n))
        c.addOutlineEntry(title,str(n))
        text(40,630,"DIGITAL SIGNAL PROCESSING",11,teal,"Helvetica-Bold")
        text(423,630,f"CHAPTER   0{n}",11,teal,"Helvetica-Bold")
        c.setStrokeColor(HexColor("#BDCFD7"))
        c.line(40,610,500,610)
        text(40,552,title,30,navy,"Times-Bold")
        text(40,510,lead,13)
        text(40,486,body,12)
        if n==1:
            c.drawImage(str(image),40,300,460,134)
            text(40,274,"Figure 1. The green points mark the first three samples.",12,teal,"Helvetica-Bold")
        elif n==2:
            c.setFillColor(HexColor("#E6F4F1"))
            c.rect(40,395,450,36,fill=1,stroke=0)
            c.setStrokeColor(HexColor("#7593A2"))
            c.grid([40,190,340,490],[287,323,359,395,431])
            for r,cells in enumerate([("Sample","Value","Squared value"),("First","2","4"),("Second","8","64"),("Third","5","25")]):
                for j,value in enumerate(cells):
                    text(52+150*j,408-r*36,value,13,navy,"Helvetica-Bold" if not r else "Helvetica")
            text(40,260,"Table 1. Energy contributions by sample.",12,teal,"Helvetica-Bold")
        else:
            text(106,362,"Mean square = 93 / 3 = 31",28,navy,"Times-Bold")
            text(40,292,"Equation 1. Average energy per sample.",12,teal,"Helvetica-Bold")
        c.line(40,206,500,206)
        text(40,174,"CHECK YOUR UNDERSTANDING",10,teal,"Helvetica-Bold")
        text(40,140,LESSONS[n-1][3],19,navy,"Times-Bold")
        text(40,52,"Book2Slides     /     Signal analysis",11,muted)
        text(480,52,str(n),12,teal,"Helvetica-Bold")
        c.showPage()
    c.save()


def fixture_pdf(blocks):
    pages = [(k,b) for k,b in blocks.items() if b["kind"]=="PDFPage"]
    if len(pages)==1 and 1<=pages[0][1]["start"]<=len(LESSONS):
        key,page = pages[0]
        title,lead,body,t1,b1,n1,t2,b2,n2 = LESSONS[page["start"]-1]
        if all(t in page["text"] for t in (title,lead,body)) and page["figures"]:
            return [dict(title=t1,body=b1,notes=n1,source_ids=list(blocks),visual=None,review=[]),
                    dict(title=t2,body=b2,notes=n2,source_ids=[key],visual=key+"-fig0",review=[])]
    raise ValueError("Offline PDF scripts require the original PDF sample and lesson groups.")
