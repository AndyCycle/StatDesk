"""Controlled batch definitions, output assignments and schedule changes."""
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter
from pydantic import Field

from . import VERSION, coverage, storage as store
from .access import DB, User, ProjectId, read_view, LEADS, STAFF, REQUEST_LIMITS, require, member, lock_project
from .coordination import Form, Change, Priority, check, event, history, lookup, same
from .data import encode
from .plan import OUTPUTS

router=APIRouter()
Identifier=Annotated[str,Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,39}$")]
PROGRAMMERS=(*LEADS,"analyst")
REVIEWERS=(*LEADS,"reviewer")
NO_DATA=("sap","size")


class Basis(Form):
    source: str = Field(min_length=1,max_length=160)
    shell: str = Field(min_length=1,max_length=100)
    cutoff: date


class Batch(Basis):
    code: Identifier
    require_scope: bool = False
    require_numeric: bool = False
    separate_signer: bool = False


class ExpectedOutput(Form):
    iid: int
    request_rev: int = Field(ge=1)
    output: Identifier
    tool: str


class ConfirmedScope(Change):
    items: list[ExpectedOutput] = Field(min_length=1,max_length=1000)
    versions: dict[str,int]


class Assignment(Form):
    bid: int
    batch_rev: int = Field(ge=1)
    iid: int
    rev: int = Field(ge=1)
    output: Identifier
    title: str = Field(min_length=1,max_length=100)
    tool: str
    population: str = Field("",max_length=60)
    primary: Identifier | None = None
    secondary: Identifier | None = None
    owner: int
    reviewer: int
    due: date
    priority: Priority


class Progress(Change):
    action: Literal["start","block","resume","schedule","reassign","withdraw","reopen"]
    due: date | None = None
    priority: Priority | None = None
    owner: int | None = None
    reviewer: int | None = None


def open_batch(db,pid,bid):
    batch=lookup(db,"batches",pid,bid)
    check(batch["status"]=="open","此批次已冻结。请先核实交付情况，再由统计负责人召回或新建批次。")
    return batch


def participants(db,pid,owner,reviewer):
    check(owner and reviewer and owner!=reviewer,"主程和独立复核须由两位不同的成员担任。",422)
    return member(db,pid,owner,*PROGRAMMERS),member(db,pid,reviewer,*REVIEWERS)


def roster(db,pid):
    return [dict(row) for row in db.execute("""SELECT id,name,role FROM users WHERE enabled=1
           AND (role='admin' OR id IN (SELECT uid FROM members WHERE pid=?)) ORDER BY name""",(pid,))]


# Reassignment changes future work. A frozen delivery belongs to its actual recipient
# until recall reopens the batch. At most one active handoff exists for each task.
TASK_RECIPIENTS="""SELECT t.*,coalesce(h.uid,i.uid) applicant,i.department,b.status batch_status
    FROM tasks t JOIN intake i ON i.id=t.iid JOIN batches b ON b.id=t.bid
    LEFT JOIN handoffs h ON b.status='released' AND h.tid=t.id AND h.status NOT IN ('recalled','retired')"""


def work_plan(db,pid,user):
    staff=user["role"] in STAFF
    pm=user["role"]=="pm"
    people=roster(db,pid) if staff or pm else []
    enabled={p["id"] for p in people}
    batches=[dict(b) for b in db.execute("SELECT * FROM batches WHERE pid=? ORDER BY id DESC",(pid,))]
    tasks=[]
    for row in db.execute(f"""SELECT t.*,r.version run_version FROM ({TASK_RECIPIENTS}) t
            LEFT JOIN runs r ON r.id=t.rid WHERE t.pid=? AND (?=1 OR t.applicant=?) ORDER BY t.due,t.id""",
            (pid,int(staff or pm),user["id"])):
        t=dict(row)
        version=t.pop("run_version")
        t["needs_rerun"]=t.pop("batch_status")=="open" and version is not None and version!=VERSION
        if staff or pm:
            t["unassigned"]=[k for k in ("owner","reviewer","applicant") if t[k] not in enabled]
        if not staff:
            for k in ("population","input_key","event_key","rid"):
                del t[k]
        tasks.append(t)
    if not (staff or pm or user["role"]=="dm"):
        batches=[b for b in batches if b["id"] in {t["bid"] for t in tasks}]
    scopes={}
    if staff or pm:
        saved=coverage.latest(db,pid)
        replies=coverage.supplements(db,pid) if saved else {}
        scopes={b["id"]:coverage.compare(saved[b["id"]],b,tasks,replies) for b in batches if b["id"] in saved}
    if not staff:
        batches=[{k:b[k] for k in ("id","code","cutoff","rev","status")} for b in batches]
    for b in batches:
        if b["id"] in scopes:
            b["scope"]=scopes[b["id"]]
    return {"people":people,"batches":batches,"tasks":tasks}


@router.post("/batches",status_code=201)
def create_batch(project: ProjectId, body: Batch, db: DB, user: User):
    require(user,*LEADS)
    lock_project(db,project,user)
    row=db.execute("""INSERT INTO batches(pid,code,source,shell,cutoff,created,require_numeric,separate_signer)
           VALUES(?,?,?,?,?,?,?,?)
           ON CONFLICT DO NOTHING RETURNING id""",
           (project,body.code.upper(),body.source,body.shell,body.cutoff.isoformat(),store.now(),
            int(body.require_numeric),int(body.separate_signer))).fetchone()
    check(row,"项目内该批次编号已存在，请核对交付轮次。")
    numeric="数值核对必需" if body.require_numeric else "数值核对按计划"
    signer="签发独立于主程及复核" if body.separate_signer else "签发独立于主程"
    scope=" · 交付范围清单必需" if body.require_scope else ""
    eid=event(db,project,user,"batch",row["id"],"建立批次",
              f"{body.code} · {body.source} · {body.shell} · {body.cutoff} · {numeric} · {signer}{scope}")
    if body.require_scope:
        db.execute("""INSERT INTO batch_scopes(eid,pid,bid,source,shell,cutoff,items) VALUES(?,?,?,?,?,?,NULL)""",
                   (eid,project,row["id"],body.source,body.shell,body.cutoff.isoformat()))
    return lookup(db,"batches",project,row["id"])


def active_request(db,project,iid):
    item=lookup(db,"intake",project,iid)
    check(item["status"] in ("new","accepted"),"请先完成申请澄清，或选择有效的需求。")
    member(db,project,item["uid"])
    return item


def check_method(department,tool):
    check(tool in OUTPUTS,"请选择支持的 SAS 流程。",422)
    check(REQUEST_LIMITS.get(department,tool)==tool,
          "数据管理仅接收结构质控，安全性仅接收不良事件汇总。请核实需求来源与接收范围。",422)


def batch_tasks(db,pid,bid,versions):
    tasks=db.execute("""SELECT t.*,i.uid applicant,i.department FROM tasks t JOIN intake i ON i.id=t.iid
                       WHERE t.pid=? AND t.bid=? ORDER BY t.output""",(pid,bid)).fetchall()
    check({str(t["id"]):t["rev"] for t in tasks}==versions,"清单已变化，请核对最新输出及版本。")
    return tasks


@router.post("/batches/{bid}/scope")
def confirm_scope(project:ProjectId,bid:int,body:ConfirmedScope,db:DB,user:User):
    require(user,*LEADS)
    lock_project(db,project,user)
    batch=open_batch(db,project,bid)
    same(batch,body.rev)
    tasks=batch_tasks(db,project,bid,body.versions)
    requests,outputs={},{}
    for entry in body.items:
        if entry.iid not in requests:
            requests[entry.iid]=active_request(db,project,entry.iid)
        req=requests[entry.iid]
        same(req,entry.request_rev)
        check_method(req["department"],entry.tool)
        code=entry.output.upper()
        check(code not in outputs,f"交付范围清单中 {code} 重复。",422)
        outputs[code]={"output":code,"iid":entry.iid,"tool":entry.tool,"recipient":req["uid"]}
    items=encode(list(outputs.values()))
    eid=event(db,project,user,"batch",bid,"确认交付范围",f"{len(outputs)} 项 · {body.note}")
    db.execute("""INSERT INTO batch_scopes(eid,pid,bid,source,shell,cutoff,items) VALUES(?,?,?,?,?,?,?)""",
               (eid,project,bid,batch["source"],batch["shell"],batch["cutoff"],items))
    db.execute("UPDATE batches SET rev=rev+1 WHERE id=?",(bid,))
    return coverage.compare(coverage.latest(db,project,bid)[bid],batch,tasks,{})


def validate_output(db,project,body,item):
    owner,reviewer=participants(db,project,body.owner,body.reviewer)
    check_method(item["department"],body.tool)
    primary=(body.primary or "").upper()
    secondary=(body.secondary or "").upper()
    check(bool(primary)==(body.tool not in NO_DATA) and bool(secondary)==(body.tool=="ae")
          and (not primary or (body.population and primary!=secondary)),
          "请按分析类型定义分析人群与输入表。安全性汇总需要不同的受试者表和事件表。",422)
    return owner["name"],reviewer["name"],primary,secondary


def add_output(db,project,user,body,values):
    owner,reviewer,primary,secondary=values
    row=db.execute("""INSERT INTO tasks(pid,bid,iid,output,title,tool,population,input_key,event_key,
              owner,reviewer,due,priority,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
              ON CONFLICT DO NOTHING RETURNING id""",
              (project,body.bid,body.iid,body.output.upper(),body.title,body.tool,body.population,primary,
               secondary,body.owner,body.reviewer,body.due.isoformat(),body.priority,store.now())).fetchone()
    check(row,"本批次中已登记此输出编号。修订时请在原任务内创建新版。")
    event(db,project,user,"request",body.iid,"已安排输出",f"{body.output} · {body.due}")
    event(db,project,user,"task",row["id"],"分派任务",
          f"{body.output} · {owner} / {reviewer} · {body.due}")
    return row["id"]


def accept_request(db,iid,bid):
    db.execute("UPDATE intake SET status='accepted',rev=rev+1 WHERE id=?",(iid,))
    db.execute("UPDATE batches SET rev=rev+1 WHERE id=?",(bid,))


@router.post("/tasks",status_code=201)
def assign(project: ProjectId, body: Assignment, db: DB, user: User):
    require(user,*LEADS)
    lock_project(db,project,user)
    same(open_batch(db,project,body.bid),body.batch_rev)
    item=active_request(db,project,body.iid)
    same(item,body.rev)
    tid=add_output(db,project,user,body,validate_output(db,project,body,item))
    accept_request(db,body.iid,body.bid)
    return lookup(db,"tasks",project,tid)


@router.get("/tasks/{tid}",dependencies=[read_view])
def task_details(project: ProjectId, tid: int, db: DB, user: User):
    from . import numeric
    require(user,*STAFF)
    reviews=[dict(r) for r in db.execute("SELECT * FROM quality WHERE pid=? AND tid=? ORDER BY rid DESC",
                                        (project,tid))]
    comparisons=[numeric.details(r) for r in db.execute(
        "SELECT * FROM numeric_checks WHERE pid=? AND tid=? ORDER BY id DESC",(project,tid))]
    return lookup(db,"tasks",project,tid) | {"history":history(db,project,"task",tid),"reviews":reviews,
                                             "numeric":comparisons}


@router.post("/tasks/{tid}")
def update_task(project: ProjectId, tid: int, body: Progress, db: DB, user: User):
    lock_project(db,project,user)
    t=lookup(db,"tasks",project,tid)
    action=body.action
    if action=="schedule":
        require(user,"pm",*LEADS)
    elif action in ("withdraw","reassign","reopen") or t["owner"]!=user["id"]:
        require(user,*LEADS)
    same(t,body.rev)
    open_batch(db,project,t["bid"])
    state=t["status"]
    note=body.note
    if action=="schedule":
        check(state!="withdrawn","已撤销的任务不能调整排期。")
        check(body.due and body.priority,"请填写计划日期与优先级。",422)
        note=f"{t['due']} → {body.due} · {t['priority']} → {body.priority} · {note}"
        db.execute("UPDATE tasks SET due=?,priority=? WHERE id=?",(body.due.isoformat(),body.priority,tid))
        label="调整排期"
    elif action=="reassign":
        check(state not in ("withdrawn","running"),"请先处理在途作业或恢复任务。")
        owner,reviewer=participants(db,project,body.owner,body.reviewer)
        note=f"主程 {owner['name']} / 复核 {reviewer['name']} · {note}"
        db.execute("UPDATE tasks SET owner=?,reviewer=?,rid=NULL WHERE id=?",(body.owner,body.reviewer,tid))
        state,label="assigned","重新指派，原结果退出交付"
    else:
        allowed,state,label={
          "start":(("assigned","returned","invalidated"),"working","开始编程"),
          "block":(("assigned","working","returned","invalidated"),"blocked","登记阻塞"),
          "resume":(("blocked",),"working","解除阻塞"),
          "withdraw":(("assigned","working","blocked","returned","invalidated","draft","review","approved"),"withdrawn","撤销输出"),
          "reopen":(("withdrawn","approved","review","draft"),"working","重开输出"),
        }[action]
        check(t["status"] in allowed,"当前任务状态不支持该操作。")
        if action=="withdraw":
            check(not db.execute("SELECT 1 FROM queries WHERE tid=? AND status<>'resolved'",(tid,)).fetchone(),
                  "请先关闭关联的核对单，再撤销输出。")
        if action in ("withdraw","reopen"):
            db.execute("UPDATE tasks SET rid=NULL WHERE id=?",(tid,))
            event(db,project,user,"request",t["iid"],label,t["output"])
    db.execute("UPDATE tasks SET status=?,rev=rev+1 WHERE id=?",(state,tid))
    eid=event(db,project,user,"task",tid,label,note)
    if action=="schedule":
        db.execute("""INSERT INTO event_details(eid,old_due,new_due,old_priority,new_priority)
                    VALUES(?,?,?,?,?)""",(eid,t["due"],body.due.isoformat(),t["priority"],body.priority))
    current=lookup(db,"tasks",project,tid)
    if user["role"]=="pm":
        return {k:current[k] for k in ("id","rev","status","due","priority")}
    return current
