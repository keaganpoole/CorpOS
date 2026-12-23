"""Review reports derived from the exact encrypted saved demo version."""
from collections import Counter
from html import escape
from io import BytesIO
import json
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, KeepTogether

from .audit import StampedQuery
from .authorization import current_tenant
from .demo_snapshots import open_payload
from .envelope import Envelope

DAYS=("Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday")
MISSING="Not supplied"


def text_value(value):
    if value is None or value=="" or value==[] or value=={}:
        return MISSING
    if isinstance(value,bool): return "Yes" if value else "No"
    if isinstance(value,(list,tuple)):
        return ", ".join(text_value(v) for v in value)
    if isinstance(value,dict):
        return "\n".join(f"{k.replace('_',' ').title()}: {text_value(v)}" for k,v in value.items())
    return str(value)


def source_url(value):
    try:
        url=urlsplit(value or "")
        return value if url.scheme in ("http","https") and url.hostname and not url.username and not url.password else None
    except ValueError:
        return None


def clock(value):
    if not isinstance(value,(int,float)): return text_value(value)
    minutes=round(value*60)
    return f"{minutes//60:02d}:{minutes%60:02d}"


def schedule(raw):
    if isinstance(raw,str):
        try: raw=json.loads(raw)
        except ValueError: return raw
    if not isinstance(raw,dict) or not raw: return MISSING
    days=raw.get("days",raw)
    lines=[]
    for day in DAYS:
        row=next((v for k,v in days.items() if k.casefold()==day.casefold()),None)
        if not isinstance(row,dict):
            lines.append(f"{day}: {MISSING}")
        elif row.get("enabled") is False:
            lines.append(f"{day}: Closed")
        elif isinstance(row.get("layers"),dict):
            layers=[]
            for key,shift in row["layers"].items():
                if isinstance(shift,dict):
                    display=("Closed" if not shift.get("enabled") else f"{clock(shift.get('start'))}–{clock(shift.get('end'))}")
                    layers.append(f"{key.replace('_',' ').title()}: {display}")
            lines.append(f"{day}: "+(", ".join(layers) or MISSING))
        else:
            lines.append(f"{day}: {clock(row.get('open',row.get('start')))}–{clock(row.get('close',row.get('end')))}")
    return "\n".join(lines)


def price(row):
    kind=row.get("price_type")
    low,high=row.get("price_min"),row.get("price_max")
    unit=row.get("unit")
    if kind=="free": value="Free"
    elif kind=="quote": value="Contact for quote"
    elif low is None: value=MISSING
    elif kind=="range": value=f"${low}–${high if high is not None else '?'}"
    elif kind=="starting_at": value=f"From ${low}"
    else: value=f"${low}"
    return f"{value} / {unit}" if unit else value


def report_model(snapshot, metadata):
    """Shared webpage and PDF document model; deliberately excludes stored contacts and transcripts."""
    config=snapshot.get("config",{})
    draft=snapshot.get("draft",{})
    catalog=draft.get("catalog",{})
    research=draft.get("report",{})
    profile=config.get("profile",catalog.get("profile",{}))
    baseline=snapshot.get("baseline",{})
    receiver=snapshot.get("receptionist",{}); hires=snapshot.get("receptionist_hires",{})
    design=receiver.get("design",{})
    sections=[]
    def section(key,title):
        result={"id":key,"title":title,"rows":[]}
        sections.append(result)
        return result["rows"]
    def add(rows,label,value,tag=None,sources=None,media=None):
        row=dict(label=label,value=text_value(value))
        if tag: row["tag"]=text_value(tag)
        if sources: row["sources"]=sources
        if media: row["media"]=media
        rows.append(row)
    overview=section("overview","Business overview")
    for key,label in (("name","Business"),("industry","Industry"),("website","Website"),("phone","Phone"),("email","Email"),
                      ("address","Address"),("city","City"),("state","State"),("zip","Postal code"),
                      ("business_timezone","Timezone"),("about_us","About the business"),("policies","Policies"),("faq","FAQs")):
        add(overview,label,profile.get(key))
    hours=section("hours","Business hours and schedules")
    add(hours,"Weekly hours",schedule(profile.get("business_hours")))
    add(hours,"Prepared calendar closures",catalog.get("closed_dates"))
    services=section("services","Services and pricing")
    for row in config.get("services",catalog.get("services",[])):
        details=[price(row),row.get("category"),row.get("description"),"Inactive" if row.get("is_active") is False else "Active"]
        add(services,row.get("name") or "Unnamed service","\n".join(str(v) for v in details if v))
    if not services: add(services,"Services",None)
    staff=section("staff","Staff and availability")
    for row in config.get("staff",catalog.get("staff",[])):
        add(staff,row.get("full_name") or "Unnamed staff member",
            "\n".join([text_value(row.get("role")),f"Type: {text_value(row.get('staff_type'))}",
                       f"Status: {'Inactive' if row.get('is_active') is False else 'Active'}",
                       f"Knowledge: {text_value(row.get('knowledge'))}",f"Phone: {text_value(row.get('phone'))}",
                       f"Email: {text_value(row.get('email'))}",f"Working hours:\n{schedule(row.get('working_hours'))}",
                       f"Escalation hours:\n{schedule(row.get('escalation_hours'))}"]))
    receptionists=section("receptionists","Receptionists")
    assets=snapshot.get("assets",{})
    premade=hires.get("catalog",{})
    custom=hires.get("custom",{})
    for label,hire,default in (("Catalog receptionist",premade,False),("Custom Audition receptionist",custom,True)):
        name=hire.get("name") or (design.get("name") if default else f"Catalog {receiver.get('design',{}).get('catalog_key',MISSING)}")
        details=[name, "Default · inbound, outbound and Intercom" if default else "Hired · available to switch to"]
        if default:
            details.extend(f"{k.replace('_',' ').title()}: {text_value(design.get(k))}" for k in ("age","gender","traits","personality","appearance","voice_description"))
            if receiver.get("provider_description") and receiver["provider_description"]!=design.get("voice_description"):
                details.append(f"Generated voice description: {receiver['provider_description']}")
        else: details.append(f"Selection reason: {text_value(design.get('catalog_reason'))}")
        media={k:v for k,v in {"portrait":source_url(hire.get("portrait") or (assets.get("portrait") if default else None)),
                "preview":source_url(hire.get("preview") or (assets.get("preview") if default else assets.get("catalog_preview")))}.items() if v}
        add(receptionists,label,"\n".join(details),"Fictional custom design" if default else "Existing catalog",media=media)
    activity=section("activity","Prepared CRM and calendar")
    add(activity,"Saved starting point","Dates and counts describe this saved version. Restoring a demo refreshes its dated fictional history.","Industry preset")
    people=baseline.get("people",{})
    appts=baseline.get("appointments",[])
    calls=baseline.get("call_logs",[])
    add(activity,"Reference date",baseline.get("as_of"),"Template")
    add(activity,"Fictional People",len(people),"Fictional")
    add(activity,"CRM custom fields",[r.get("label") for r in config.get("people_schema",[]) if r.get("label")],"Industry preset")
    add(activity,"Appointments",len(appts),"Fictional")
    add(activity,"Appointment outcomes",dict(Counter(r.get("status",MISSING) for r in appts)),"Fictional")
    if appts:
        dates=sorted(str(r["date"]) for r in appts if r.get("date"))
        if dates: add(activity,"Appointment date range",f"{dates[0]} to {dates[-1]}","Fictional")
    add(activity,"Call transcripts",len(calls),"Fictional · no audio")
    add(activity,"Call outcomes",dict(Counter(r.get("outcome",MISSING) for r in calls)),"Fictional")
    add(activity,"Call directions",dict(Counter(r.get("direction",MISSING) for r in calls)),"Fictional")
    drops=section("drop-ins","Calendar Drop-ins")
    for row in config.get("drop_ins",baseline.get("drop_ins",[])):
        add(drops,row.get("name") or "Drop-in",f"{text_value(row.get('purpose'))} · {text_value(row.get('available_on_status'))}\n{text_value(row.get('prompt'))}","Industry preset / edited configuration")
    if not drops: add(drops,"Drop-ins",None)
    attention=section("review","Review and limitations")
    for key in research.get("missing",[]): add(attention,"Missing research",key,"Review required")
    for value in research.get("coverage",{}).get("limitations",[]): add(attention,"Research limitation",value,"Review required")
    for q in research.get("questions",[]):
        if q.get("kind")!="conflict": add(attention,q.get("kind","Research question").replace("_"," ").title(),q.get("message") or q.get("fields") or q.get("services") or q.get("url"),"Research question")
    for value in catalog.get("warnings",[])+baseline.get("warnings",[]): add(attention,"Preparation warning",value,"Review required")
    for value in catalog.get("fictional_fields",[]): add(attention,"Invented detail",value,"Fictional")
    for row in catalog.get("defaults",[]): add(attention,f"{row.get('entity') or row.get('area')} · {row.get('field')}",row.get("value"),"Fictional default")
    for row in catalog.get("manual_changes",[]): add(attention,f"{row.get('entity') or row.get('area')} · {row.get('field')}",row.get("value"),"Manual · unverified")
    if not attention: add(attention,"Research review","No recorded gaps or warnings.")
    facts=section("evidence","Field evidence and corrections")
    selected={}
    for row in catalog.get("evidence",[]):
        if row.get("fact") is not None:
            selected.setdefault(row["fact"],[]).append(row)
    for index,fact in enumerate(research.get("facts",[])):
        label=" · ".join(str(x).replace("_"," ") for x in (fact.get("area"),fact.get("entity"),fact.get("variant"),fact.get("field")) if x)
        matches=selected.get(index,[])
        lines=[]
        sources=[]
        for opt in fact.get("options",[]):
            chosen=any(match.get("value")==opt.get("value") for match in matches)
            lines.append(f"{'Selected' if chosen else 'Observed option'}: {text_value(opt.get('value'))}")
            for src in opt.get("sources",[]):
                link=source_url(src.get("url"))
                item={"origin":text_value(src.get("origin")),"url":link,"observed_at":src.get("observed_at")}
                if item not in sources: sources.append(item)
        tag=(" / ".join(sorted({v for match in matches for v in match.get("origins",[])})) if matches else
             "Unresolved disagreement" if fact.get("status")=="conflict" else text_value(fact.get("status")))
        add(facts,label,"\n".join(lines),tag,sources)
    for row in catalog.get("evidence",[]):
        if row.get("fact") is not None: continue
        add(facts," · ".join(str(x).replace("_"," ") for x in (row.get("area"),row.get("entity"),row.get("field")) if x),
            row.get("value")," / ".join(row.get("origins",[])))
    if not facts: add(facts,"Sources","No research evidence is stored.")
    return dict(**{k:v for k,v in metadata.items() if k!="payload"},
                name=profile.get("name") or "Prepared demo",template=snapshot.get("template"),sections=sections)


def pdf_document(report):
    """Render the same report rows as the webpage, with flowing multi-page text."""
    buffer=BytesIO()
    styles={
        "title":ParagraphStyle("title",fontName="Helvetica-Bold",fontSize=23,leading=28,textColor=colors.HexColor("#111827"),spaceAfter=10),
        "section":ParagraphStyle("section",fontName="Helvetica-Bold",fontSize=15,leading=19,textColor=colors.HexColor("#0F766E"),spaceBefore=16,spaceAfter=7,keepWithNext=True),
        "label":ParagraphStyle("label",fontName="Helvetica-Bold",fontSize=10,leading=13,textColor=colors.HexColor("#111827"),spaceBefore=6,keepWithNext=True),
        "body":ParagraphStyle("body",fontName="Helvetica",fontSize=10,leading=14,textColor=colors.HexColor("#374151"),spaceAfter=5),
        "small":ParagraphStyle("small",fontName="Helvetica",fontSize=8,leading=11,textColor=colors.HexColor("#475569"),spaceAfter=4,wordWrap="CJK"),
    }
    def line(v,style):
        return Paragraph(escape(text_value(v)).replace("\n","<br/>"),styles[style])
    story=[line(report["name"],"title"),line(f"Preparation report · Version {report['version']} · {report['approval_state'].title()}","body"),
           line(f"Saved {report.get('saved_at')} · Demo ID {report.get('snapshot_id')}","small")]
    if report.get("approved_at"): story.append(line(f"Approved {report['approved_at']}","small"))
    for section in report["sections"]:
        story.append(line(section["title"],"section"))
        for row in section["rows"]:
            entry=[line(row["label"]+(" · "+row["tag"] if row.get("tag") else ""),"label"),line(row["value"],"body")]
            for src in row.get("sources",[]):
                source=f"{src['origin']} · {src.get('url') or 'No public URL'}"
                if src.get("observed_at"): source+=f" · {src['observed_at']}"
                if src.get("url"):
                    url=escape(src["url"],quote=True)
                    entry.append(Paragraph(f'<link href="{url}" color="#0F766E">{escape(source)}</link>',styles["small"]))
                else:
                    entry.append(line(source,"small"))
            for name,url in row.get("media",{}).items():
                entry.append(line(f"{name.title()} · {url}","small"))
            # Keep compact evidence entries and their source URLs on the same
            # page. Long descriptions and unusually large source sets can flow.
            if len(row["value"])<1000 and len(entry)<=8:
                story.append(KeepTogether(entry))
            else:
                story.extend(entry)
        story.append(Spacer(1,6))
    def footer(canvas,doc):
        canvas.setFont("Helvetica",8)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawString(44,27,"NODEMERE  •  DEMO PREPARATION")
        canvas.drawRightString(letter[0]-44,27,f"Version {report['version']}  |  {doc.page}")
    SimpleDocTemplate(buffer,pagesize=letter,leftMargin=44,rightMargin=44,topMargin=38,bottomMargin=45,
                      title=f"Nodemere preparation report – {report['name']}").build(story,onFirstPage=footer,onLaterPages=footer)
    return buffer.getvalue()


class Approval(BaseModel):
    model_config=ConfigDict(extra="forbid")
    version:int=Field(ge=1)
    reviewed_information:Literal[True]
    evaluated_receptionists:Literal[True]
    tested_demo:Literal[True]


def read_report(store, operation, target=None, version=None, attestation=None):
    tenant=current_tenant.get()
    if not tenant or tenant.service:
        raise HTTPException(403,"Demo report access required.")
    try:
        result=StampedQuery(store.rpc("nodemere_demo_report",dict(actor=tenant.actor_id,operation=operation,
            target=str(target) if target else None,expected_version=version,attestation=attestation))).execute().data
    except Exception:
        raise HTTPException(503,"The report could not be verified.") from None
    if result is None:
        raise HTTPException(409,"The saved report or review state changed, or you do not have access. Refresh Locker.")
    return result


def build_router(store):
    router=APIRouter(prefix="/api/demo/reports")
    def model(target,version,operation="read",attestation=None):
        meta=read_report(store,operation,target,version,attestation)
        snapshot=open_payload(Envelope(store.database),meta["payload"],meta["business_id"],meta["snapshot_id"])
        return report_model(snapshot,meta)
    @router.get("/current")
    def current(response:Response):
        response.headers["Cache-Control"]="private, no-store"
        return model(None,None)
    @router.get("/{report_id}")
    def report(report_id:UUID,response:Response,version:int=Query(ge=1)):
        response.headers["Cache-Control"]="private, no-store"
        return model(report_id,version)
    @router.get("/{report_id}/pdf")
    def pdf(report_id:UUID,version:int=Query(ge=1)):
        body=pdf_document(model(report_id,version))
        return Response(body,media_type="application/pdf",headers={"Cache-Control":"private, no-store",
            "Content-Disposition":f'attachment; filename="nodemere-demo-{report_id}-v{version}.pdf"'})
    @router.post("/{report_id}/approve")
    def approve(report_id:UUID,command:Approval,response:Response):
        response.headers["Cache-Control"]="private, no-store"
        return model(report_id,command.version,"approve",command.model_dump(exclude={"version"}))
    return router
