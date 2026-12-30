"""Workload and deadlines use the delivery register, never counts of SAS runs."""
from datetime import date, timedelta
import io
import re

from fastapi import APIRouter, Request

from . import coverage, storage as store
from .access import DB, User, ProjectId, LEADS, STAFF, lock_project, read_view, require
from .agent import TOOLS
from .coordination import project_updates, revision
from .delivery import handoffs
from .operations import attachment
from .planning import work_plan
from .queries import outstanding,visible

router=APIRouter(dependencies=[read_view])
STATUS={"assigned":"待开始","working":"编程中","running":"SAS 队列","blocked":"受阻","invalidated":"需重跑",
        "returned":"退回修改","draft":"待提交","review":"待复核","approved":"复核通过","withdrawn":"已撤销"}
PRIORITY={"urgent":"紧急","high":"高","normal":"常规","low":"低"}
TODAY=r"(?:今天|今日).{0,8}(?:到期|应(?:该)?交|计划交付)|\bdue today\b"
MISSED=r"应(?:该)?交.*(?:未交|没交|未发出|没发出)|(?:到期|逾期).*未(?:交付|发出)|past due.*not (?:issued|delivered)"
LATE_DELIVERY=r"未按(?:期|时)(?:发给|交付|发出|发送|提交|交给)"
UNISSUED=LATE_DELIVERY+r"|未(?:交付|发出)|还没(?:交付|发出)|\boutstanding (?:deliverables?|outputs?|tables?)\b|not (?:yet )?(?:issued|delivered|released)"
LATE=LATE_DELIVERY+r"|逾期|超期|延期|过期|overdue|past due|delayed|behind schedule"
UNSIGNED=r"待签收|尚未签收|未签收|awaiting (?:acknowledg[e]?ment|receipt)"
REVIEW=r"待复核|待审核|pending review"
BLOCKED=r"受阻|阻塞|blocked"
RECIPIENTS={"mw":"医学写作","dm":"数据管理","pv":"安全性","pm":"项目管理"}


def dependencies(db,pid):
    needed=db.execute("""SELECT t.id,t.bid,t.input_key,t.event_key FROM tasks t WHERE t.pid=?
                         AND t.status<>'withdrawn' AND t.input_key<>''""",(pid,))
    stamps={(x["bid"],x["alias"]):x["status"] for x in db.execute("""SELECT bid,alias,status FROM transfers
            WHERE pid=? AND status IN ('active','pending') ORDER BY id""",(pid,))}
    risks={}
    for row in needed:
        states={stamps.get((row["bid"],alias)) for alias in (row["input_key"],row["event_key"]) if alias}
        risks[row["id"]]=(["待交接数据"] if None in states else [])+(["待验收数据"] if "pending" in states else [])
    return risks


def progress(db,pid,user):
    version=revision(db,pid)
    plan=work_plan(db,pid,user)
    sent=handoffs(db,pid,user)
    latest={h["tid"]:h["status"] for h in reversed(sent)}
    today=date.today().isoformat()
    people={p["id"]:p["name"] for p in plan["people"]}
    tasks=[]
    counts=[]
    for b in plan["batches"]:
        rows=[t for t in plan["tasks"] if t["bid"]==b["id"]]
        active=[t for t in rows if t["status"]!="withdrawn"]
        linked=[h for h in sent if h["bid"]==b["id"] and h["status"] not in ("recalled","retired")]
        counts.append({"id":b["id"],"code":b["code"],"planned":len(active),"withdrawn":len(rows)-len(active),
                       "compiled":sum(t["status"] in ("draft","review","approved") and not t["needs_rerun"] for t in active),
                       "approved":sum(t["status"]=="approved" and not t["needs_rerun"] for t in active),"issued":len(linked),
                       "accepted":sum(h["status"]=="acknowledged" for h in linked),
                       "issues":sum(h["status"]=="disputed" for h in linked)})
        if "scope" in b:
            counts[-1]["scope_issues"]=coverage.issues(b["scope"])
            if not b["scope"]["pending"]:
                counts[-1]["expected"]=len(b["scope"]["items"])
        for t in rows:
            record={k:t[k] for k in ("id","iid","output","title","status","priority","due","rev","unassigned","tool","department")}
            record["handoff"]=latest.get(t["id"])
            if t["needs_rerun"]:
                record.update(status="invalidated",needs_rerun=True)
            tasks.append({**record,"batch":b["code"],"owner":people.get(t["owner"],"待交接"),
                          "reviewer":people.get(t["reviewer"],"待交接")})
    active=[t for t in tasks if t["status"]!="withdrawn"]
    holds=outstanding(db,pid)
    missing=dependencies(db,pid)
    disputed={h["tid"] for h in sent if h["status"]=="disputed"}
    for t in tasks:
        risks=missing.get(t["id"],[])
        t["risks"]=risks
        if t["status"]=="withdrawn":
            continue
        if t["unassigned"]:
            risks.append("人员待交接")
        if t["status"] in ("blocked","returned","invalidated"):
            risks.append("升级后需重跑" if t.get("needs_rerun") else STATUS[t["status"]])
        if t["id"] in holds:
            risks.append("部门核对中")
        if t["id"] in disputed:
            risks.append("交付有异议")
    return {"date":today,"revision":version,"batches":counts,"tasks":tasks,
            "blocked":[t["id"] for t in active if t["risks"]],
            "overdue":[t["id"] for t in active if t["status"]!="approved" and t["due"]<today]}


def status_answer(db,pid,user,text,outputs,methods):
    """Resolve operational questions from the authorized register. Never call an LLM with task data."""
    full=user["role"] in (*STAFF,"pm")
    today=date.today()
    multiple=user["role"] in (*LEADS,"pm") and re.search(
        r"各项目|所有项目|跨项目|全部项目|[多两二]个项目|(?:across|all) (?:the |my |all )?(?:projects|studies)",text,re.I)
    if multiple:
        rows=[]
        for project in project_updates(db,user)[0]:
            observed=progress(db,project["id"],user)
            rows.extend(t|{"project":project["code"],"revision":observed["revision"]} for t in observed["tasks"])
    elif full:
        rows=progress(db,pid,user)["tasks"]
    else:
        latest={h["tid"]:h["status"] for h in reversed(handoffs(db,pid,user))}
        plan=work_plan(db,pid,user)
        codes={b["id"]:b["code"] for b in plan["batches"]}
        rows=[{k:t[k] for k in ("id","output","title","iid","tool","due","priority","rev","department")}|
              {"batch":codes[t["bid"]],"status":"invalidated" if t["needs_rerun"] else t["status"]}
              for t in plan["tasks"]]
    conditions=[]
    filters=[]
    recipients=[role for role,label in RECIPIENTS.items()
                if re.search(rf"(?:发给|发送给|交给|交付给|送至|deliver(?:ed)? to)\s*(?:{label}|{role}(?![a-z]))",text,re.I)]
    if recipients:
        filters.append("接收部门 "+"、".join(RECIPIENTS[k] for k in recipients))
        conditions.append(lambda r:r["department"] in recipients)
    references={int(v) for v in re.findall(r"(?<![a-z0-9])REQ-(\d{1,10})(?!\d)",text,re.I)}
    if references:
        filters.append("、".join(f"REQ-{v}" for v in sorted(references)))
        conditions.append(lambda r:r["iid"] in references)
    if outputs:
        filters.append("、".join(outputs))
        conditions.append(lambda r:r["output"] in outputs)
    elif methods:
        filters.append("、".join(TOOLS[k] for k in methods))
        conditions.append(lambda r:r["tool"] in methods)
    monday=today-timedelta(days=today.weekday())
    last_week=re.search(r"上周(?!交给|提交|提出|申请)|last week",text,re.I)
    if re.search(r"本周|这周|this week",text,re.I):
        start,end=monday,monday+timedelta(days=6)
    elif re.search(r"下周|下个星期|next week",text,re.I):
        start,end=monday+timedelta(days=7),monday+timedelta(days=13)
    elif last_week:
        start,end=monday-timedelta(days=7),monday-timedelta(days=1)
    elif re.search(r"未来\s*[7七]\s*天|接下来\s*[7七]\s*天|next (?:7|seven) days",text,re.I):
        start,end=today,today+timedelta(days=6)
    elif re.search(TODAY,text,re.I):
        start=end=today
    else:
        start=end=None
    missed=re.search(MISSED,text,re.I)
    unissued=re.search(UNISSUED,text,re.I)
    late=re.search(LATE+r"|\blate\b",text,re.I)
    blocked=re.search(BLOCKED,text,re.I)
    def has_block(row):
        return bool(row["risks"]) if full else row["status"]=="blocked"
    block_filter="有阻塞或风险" if full else "状态为受阻"
    union=False
    if late and blocked and not (missed or unissued):
        first,second=sorted([late,blocked],key=lambda m:m.start())
        union=text[first.end():second.start()].strip().lower() in ("和","或","、","及","与","以及","or")
    def in_window(row):
        return start.isoformat()<=row["due"]<=end.isoformat()
    def overdue(row):
        prior=(monday-timedelta(days=7)).isoformat()<=row["due"]<monday.isoformat()
        return (prior if last_week else row["due"]<today.isoformat()) and row["status"]!="approved"
    if union:
        if start:
            filters.append(f"计划日期 {start} 至 {end}")
            conditions.append(in_window)
        filters.append("逾期未复核通过，或"+block_filter)
        conditions.append(lambda r:overdue(r) or has_block(r))
    elif start and late and not missed and re.search(r"到期.{0,6}(?:及|和|或|与|以及|还有)|(?:及|和|或|与).{0,6}到期|and overdue|overdue (?:and|or)",text,re.I):
        filters.append(f"计划日期 {start} 至 {end}，或"+("上周" if last_week else "早于今天")+"且未复核通过")
        conditions.append(lambda r:in_window(r) or overdue(r))
    else:
        if start:
            filters.append(f"计划日期 {start} 至 {end}")
            conditions.append(in_window)
        if late and not (missed or unissued):
            filters.append("早于今天且未复核通过")
            conditions.append(overdue)
    if missed or unissued:
        conditions.append(lambda r:r["handoff"] not in ("sent","acknowledged","disputed"))
        if late:
            filters.append("早于今天且尚未发出")
            conditions.append(lambda r:r["due"]<today.isoformat())
        elif missed:
            filters.append("已到期未发出")
            conditions.append(lambda r:r["due"]<=today.isoformat())
        else:
            filters.append("尚未发出")
    if re.search(UNSIGNED,text,re.I):
        filters.append("已发出待签收")
        conditions.append(lambda r:r["handoff"]=="sent")
    if blocked and not union:
        filters.append(block_filter)
        conditions.append(has_block)
    if re.search(REVIEW,text,re.I):
        filters.append("待复核")
        conditions.append(lambda r:r["status"]=="review")
    selected=[]
    for r in rows:
        if not full:
            r["handoff"]=latest.get(r["id"])
        if r["status"]!="withdrawn" and all(test(r) for test in conditions):
            selected.append(r)
    scope="portfolio" if multiple else "project" if full else "own"
    return {"date":today.isoformat(),"revision":revision(db,pid),"scope":scope,
            "filters":filters,"tasks":sorted(selected,key=lambda r:(r["due"],r["id"]))}


@router.get("/api/projects/{pid}/brief")
def brief(project: ProjectId,db: DB,user: User):
    require(user,*STAFF,"pm")
    return progress(db,project,user)


@router.get("/api/projects/{pid}/brief.xlsx")
def spreadsheet(project: ProjectId,db: DB,user: User,request: Request):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    require(user,*STAFF,"pm")
    data=progress(db,project,user)
    code=store.project_for(db,user,project)["code"]
    db.commit()
    wb=Workbook()
    wb.remove(wb.active)

    def sheet(title,headers,rows,widths):
        ws=wb.create_sheet(title)
        ws.freeze_panes="B2"
        ws.print_title_rows="1:1"
        ws.sheet_properties.pageSetUpPr.fitToPage=True
        ws.page_setup.orientation="landscape"
        ws.page_setup.fitToWidth,ws.page_setup.fitToHeight=1,0
        if request.app.state.training:
            headers[0]+="（仅限演练）"
        for i,row in enumerate([headers,*rows],1):
            for j,value in enumerate(row,1):
                c=ws.cell(i,j,value)
                if isinstance(value,str):
                    c.data_type="s"
                c.alignment=Alignment(vertical="center",wrap_text=True)
                c.font=Font(name="Microsoft YaHei",size=10,bold=i==1,color="FFFFFF" if i==1 else "163446")
                c.fill=PatternFill("solid",fgColor="14685D" if i==1 else "EDF6F4" if i%2==0 else "FFFFFF")
            ws.row_dimensions[i].height=32
        for j,width in enumerate(widths,1):
            ws.column_dimensions[get_column_letter(j)].width=width
        ws.auto_filter.ref=ws.dimensions
        ws.oddFooter.left.text=f"{code} / {data['date']} / v{data['revision']}"
        ws.oddFooter.right.text="&P / &N"

    sheet("批次进度",["批次","计划","撤销","已编程","已复核","已发出","已签收","有异议","应交","范围差异数"],
          [[r[k] for k in ("code","planned","withdrawn","compiled","approved","issued","accepted","issues")]+
           [r.get("expected","未确认"),len(r["scope_issues"]) if "scope_issues" in r else "未比对"]
           for r in data["batches"]],[24,12,12,12,12,12,12,12,14,16])
    sheet("交付清单",["批次","需求","编号","输出","主程","复核","状态","计划日期","优先级","风险","版本"],
          [[t["batch"],t["iid"],t["output"],t["title"],t["owner"],t["reviewer"],STATUS[t["status"]],t["due"],
            PRIORITY[t["priority"]]," · ".join(t["risks"]+(["超期"] if t["id"] in data["overdue"] else [])),
            t["rev"]] for t in data["tasks"]],[18,10,16,42,18,18,14,18,12,36,10])
    if any("scope_issues" in b for b in data["batches"]):
        sheet("范围核对",["批次","需处理的差异"],[[b["code"],x] for b in data["batches"]
              for x in b.get("scope_issues",[])],[24,64])
    out=io.BytesIO()
    wb.save(out)
    lock_project(db,project,user)
    store.audit(db,project,user["id"],"导出进度简报",f"v{data['revision']}")
    return attachment(out.getvalue(),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                      f"{code}_Progress_{data['date']}_v{data['revision']}.xlsx")


@router.get("/api/portfolio")
def portfolio(db: DB,user: User):
    require(user,*LEADS,"pm")
    today=date.today()
    horizon=(today+timedelta(days=6)).isoformat()
    projects=[]
    members={}
    for project in project_updates(db,user)[0]:
        data=progress(db,project["id"],user)
        todo=[t for t in data["tasks"] if t["status"] not in ("approved","withdrawn")]
        projects.append({"id":project["id"],"code":project["code"],"revision":data["revision"],
                         "due":min((t["due"] for t in todo),default=""),"open":len(todo),
                         "overdue":len(data["overdue"]),"blocked":len(data["blocked"]),
                         "planned":sum(b["planned"] for b in data["batches"]),
                         "accepted":sum(b["accepted"] for b in data["batches"])})
        for t in todo:
            for field,category in (("owner","primary"),("reviewer","review")):
                if field in t["unassigned"] or (field=="owner" and t["status"]=="review"):
                    continue
                name=t[field]
                m=members.setdefault(name,dict(name=name,primary=0,review=0,ready=0,soon=0,overdue=0))
                m[category]+=1
                m["ready"]+=int(t["status"]=="review")
                m["soon"]+=int(data["date"]<=t["due"]<=horizon)
                m["overdue"]+=int(t["due"]<data["date"])
    return {"date":today,"through":horizon,"projects":projects,
            "people":sorted(members.values(),key=lambda m:(-m["overdue"],-m["soon"],m["name"]))}


@router.get("/api/inbox")
def inbox(db: DB,user: User):
    uid,role=user["id"],user["role"]
    projects,version=project_updates(db,user)
    items=[]
    for project in projects:
        pid=project["id"]

        def add(entity,target,label,title,due=""):
            items.append({"pid":pid,"code":project["code"],"entity":entity,"target":target,"label":label,
                          "title":title,"due":due})

        for r in db.execute("""SELECT id,title,due,status FROM intake WHERE pid=?
                     AND ((status='clarify' AND uid=?) OR (status='new' AND ?=1))""",(pid,uid,int(role in LEADS))):
            add("request",r["id"],"补充资料" if r["status"]=="clarify" else "受理需求",r["title"],r["due"])
        if role in STAFF or role=="pm":
            plan=work_plan(db,pid,user)
            for t in plan["tasks"]:
                if t["status"]=="withdrawn":
                    continue
                label=None
                if role in (*LEADS,"pm") and t["unassigned"]:
                    label="需要交接"
                elif t["needs_rerun"]:
                    if role in LEADS or (t["owner"]==uid and t["status"] in ("returned","draft")):
                        label="升级后需重跑"
                elif t["reviewer"]==uid and t["status"]=="review":
                    label="独立复核"
                elif t["status"]=="blocked" and role in (*LEADS,"pm"):
                    label="协调阻塞"
                elif t["owner"]==uid and t["status"] not in ("review","running","approved"):
                    label=STATUS[t["status"]]
                if label:
                    add("task",t["id"],label,t["output"]+" · "+t["title"],t["due"])
            if role in LEADS:
                for b in plan["batches"]:
                    if b["status"]=="open" and coverage.issues(b.get("scope")):
                        add("batch",b["id"],"核对交付范围",b["code"])
                        continue
                    active=[t for t in plan["tasks"] if t["bid"]==b["id"] and t["status"]!="withdrawn"]
                    if (b["status"]=="open" and active and
                        all(t["status"]=="approved" and not t["needs_rerun"] and not t["unassigned"] and t["owner"]!=uid
                            and (not b["separate_signer"] or t["reviewer"]!=uid) for t in active)
                        and not db.execute("""SELECT 1 FROM transfers WHERE bid=? AND status='pending'
                          UNION ALL SELECT 1 FROM queries q JOIN tasks t ON t.id=q.tid
                                    WHERE t.bid=? AND q.status<>'resolved'
                          UNION ALL SELECT 1 FROM handoffs WHERE bid=? AND status='recalled'""",(b["id"],)*3).fetchone()):
                        add("batch",b["id"],"核对签发",b["code"])
        if role in LEADS:
            for r in db.execute("""SELECT id,alias,reference FROM transfers
                    WHERE pid=? AND status='pending' AND uid<>?""",(pid,uid)):
                add("transfer",r["id"],"验收数据",r["alias"]+" · "+r["reference"])
        for q in visible(db,pid,user):
            if q["status"]=="open" and q["target"]==uid:
                add("query",q["id"],"待回复核对",q["output"],q["due"])
            elif role in LEADS and q["status"]=="answered":
                add("query",q["id"],"评估核对影响",q["output"],q["due"])
        for h in handoffs(db,pid,user):
            if h["status"]=="recalled" and role in LEADS and h["uid"]!=uid:
                add("handoff",h["id"],"跟踪停用",h["batch"]+" · "+h["output"])
            if h["status"]=="disputed" and role in LEADS and h["uid"]!=uid:
                add("handoff",h["id"],"处理异议",h["output"])
            if h["uid"]==uid and h["status"] in ("sent","recalled"):
                add("handoff",h["id"],"待签收" if h["status"]=="sent" else "停止使用",h["output"])
    items.sort(key=lambda i:(i["label"]!="停止使用",i["due"] or "9999",i["code"]))
    return {"items":items,"revision":version}
