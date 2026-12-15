"""Offline quiz packaging for Canvas QTI 1.2 and plain flashcard import."""
import csv
from html import escape
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED
from b2s_plan import encode


def qti(path,title,questions):
    def add(parent,name,text=None,**attrs):
        child=ET.SubElement(parent,name,attrs)
        child.text=text
        return child

    def material(parent,text):
        add(add(parent,"material"),"mattext",text,texttype="text/plain")

    manifest=ET.Element("manifest",identifier="book2slides",xmlns="http://www.imsglobal.org/xsd/imscp_v1p1")
    add(manifest,"organizations")
    resource=add(add(manifest,"resources"),"resource",identifier="quiz",
                 type="imsqti_xmlv1p2",href="quiz.xml")
    add(resource,"file",href="quiz.xml")
    root=ET.Element("questestinterop",xmlns="http://www.imsglobal.org/xsd/ims_qtiasiv1p2")
    section=add(add(root,"assessment",ident="quiz",title=title),"section",ident="root_section")
    for i,q in enumerate(questions,1):
        item=add(section,"item",ident=f"q{i}",title=f"Question {i}")
        meta=add(add(item,"itemmetadata"),"qtimetadata")
        for key,value in [("question_type","multiple_choice_question"),("points_possible","1")]:
            field=add(meta,"qtimetadatafield")
            add(field,"fieldlabel",key)
            add(field,"fieldentry",value)
        presentation=add(item,"presentation")
        material(presentation,q["question"])
        choices=add(add(presentation,"response_lid",ident="response1",rcardinality="Single"),"render_choice")
        for j,choice in enumerate(q["choices"],1):
            material(add(choices,"response_label",ident=f"a{j}"),choice)
        processing=add(item,"resprocessing")
        add(add(processing,"outcomes"),"decvar",varname="SCORE",vartype="Decimal",minvalue="0",maxvalue="100")
        condition=add(processing,"respcondition",**{"continue":"No"})
        add(add(condition,"conditionvar"),"varequal","a"+str(q["answer"]),respident="response1")
        add(condition,"setvar","100",varname="SCORE",action="Set")
    with ZipFile(path,"w",ZIP_DEFLATED) as archive:
        for name,node in [("imsmanifest.xml",manifest),("quiz.xml",root)]:
            archive.writestr(name,ET.tostring(node,encoding="utf-8",xml_declaration=True))


def write(folder,title,results,ids):
    practice=results["practice"]
    qti(folder/"canvas-quiz.zip",title,practice["questions"])
    with (folder/"flashcards.csv").open("w",newline="",encoding="utf8") as file:
        writer=csv.writer(file)
        for card in practice["cards"]:
            writer.writerow([("'"+v if v.lstrip().startswith(("=","+","-","@")) else v)
                             for v in (card["front"],card["back"])])
    guide=['<!doctype html><meta charset="utf-8"><style>body{max-width:720px;margin:5% auto;font:18px/1.6 sans-serif;color:#17334b}h2,summary{color:#007864}p{white-space:pre-wrap}</style>',
           "<h1>"+escape(title)+"</h1><p>"+escape(practice["guide"])+"</p><h2>Practice</h2>"]
    for q in practice["questions"]:
        guide.append("<b>"+escape(q["question"])+"</b><ol>"+"".join("<li>"+escape(c)+"</li>" for c in q["choices"])+
                     "</ol><details><summary>Check answer</summary>"+str(q["answer"])+" · "+escape(q["explanation"])+"</details><hr>")
    (folder/"study-guide.html").write_text("\n".join(guide),encoding="utf8")
    (folder/"agent-review.json").write_text(encode(dict(results=results,passage_ids=ids)),encoding="utf8")
