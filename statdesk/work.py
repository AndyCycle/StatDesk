"""Department intake and the role-specific project workspace."""
from datetime import date
import re
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import Field

from . import storage as store
from .agent import SAFETY_CASE
from .access import DB, User, ProjectId, read_view, LEADS, STAFF, PARTNERS, require, lock_project, member
from .coordination import Form, Change, Priority, check, event, history, lookup, project_updates, revision, same
from . import delivery, jobs, planning, quality, queries, schedule_import, transfers, triage

router=APIRouter(prefix="/api/projects/{pid}")
router.include_router(planning.router)
router.include_router(schedule_import.router)
router.include_router(transfers.router)
router.include_router(jobs.router)
router.include_router(quality.router)
router.include_router(delivery.router)
router.include_router(triage.router)
router.include_router(queries.router)


class Intake(Form):
    key: UUID | None = None
    title: str = Field(min_length=1,max_length=100)
    body: str = Field(min_length=1)
    priority: Priority = "normal"
    due: date
    tool: str = ""
    reference: str = Field("",max_length=160)


class Decision(Change):
    action: Literal["clarify","reply","decline","withdraw"]


@router.post("/requests",status_code=201)
def create_request(project: ProjectId, body: Intake, db: DB, user: User):
    check(not re.search(SAFETY_CASE,body.title+" "+body.body,re.I),
          "本平台不受理个例报告。请按机构流程使用专用安全性系统。",422)
    dept=user["role"] if user["role"] in PARTNERS else "stats"
    if body.tool:
        planning.check_method(dept,body.tool)
    lock_project(db,project,user)
    if body.key:
        identity=(project,user["id"],str(body.key))
        previous=db.execute("SELECT iid FROM intake_keys WHERE pid=? AND uid=? AND token=?",identity).fetchone()
        if previous:
            item=lookup(db,"intake",project,previous["iid"])
            check(item["uid"]==user["id"],"申请已移交，请刷新需求列表。",403)
            submitted=body.model_dump(mode="json",exclude={"key"})
            check(all(item[k]==v for k,v in submitted.items()),
                  "此表单已成功提交，内容和当前填写不一致。请刷新并核对原申请。")
            return item
    iid=db.execute("""INSERT INTO intake(pid,uid,department,title,body,priority,due,tool,reference,created)
        VALUES(?,?,?,?,?,?,?,?,?,?) RETURNING id""",(project,user["id"],dept,body.title,body.body,body.priority,
        body.due.isoformat(),body.tool,body.reference,store.now())).fetchone()["id"]
    if body.key:
        db.execute("INSERT INTO intake_keys(iid,pid,uid,token) VALUES(?,?,?,?)",(iid,*identity))
    event(db,project,user,"request",iid,"提交需求",body.title)
    return lookup(db,"intake",project,iid)


@router.get("/requests/{iid}",dependencies=[read_view])
def request_details(project: ProjectId, iid: int, db: DB, user: User):
    item=lookup(db,"intake",project,iid)
    check(user["role"] in STAFF or item["uid"]==user["id"],"仅需求提出人和统计团队能查看详细内容。",403)
    if user["role"] in LEADS:
        item["outputs"]=triage.draft_outputs(item["body"],item["department"])
    return item | {"history":history(db,project,"request",iid)}


@router.post("/requests/{iid}")
def decide(project: ProjectId, iid: int, body: Decision, db: DB, user: User):
    lock_project(db,project,user)
    item=lookup(db,"intake",project,iid)
    if body.action in ("reply","withdraw"):
        check(item["uid"]==user["id"],"请由原申请人操作。",403)
    else:
        require(user,*LEADS)
    same(item,body.rev)
    allowed,status,label={
        "clarify":(("new",),"clarify","请补充资料"),
        "reply":(("clarify",),"new","补充资料"),
        "decline":(("new","clarify"),"declined","退回申请"),
        "withdraw":(("new","clarify"),"withdrawn","撤销申请"),
    }[body.action]
    check(item["status"] in allowed,"该需求当前状态不支持此操作。")
    db.execute("UPDATE intake SET status=?,rev=rev+1 WHERE id=?",(status,iid))
    event(db,project,user,"request",iid,label,body.note)
    return lookup(db,"intake",project,iid)


class Delegation(Change):
    uid: int


@router.post("/requests/{iid}/delegate")
def delegate(project: ProjectId,iid: int,body: Delegation,db: DB,user: User):
    require(user,*LEADS)
    lock_project(db,project,user)
    item=lookup(db,"intake",project,iid)
    same(item,body.rev)
    check(item["uid"]!=body.uid and item["status"] not in ("declined","withdrawn"),"请选择有效需求与不同的接收人。")
    roles=STAFF if item["department"]=="stats" else (item["department"],)
    new=member(db,project,body.uid,*roles)
    previous=db.execute("SELECT name FROM users WHERE id=?",(item["uid"],)).fetchone()["name"]
    db.execute("UPDATE intake SET uid=?,rev=rev+1 WHERE id=?",(body.uid,iid))
    # An issued parcel is permanently tied to the original recipient.
    db.execute("""UPDATE tasks SET rev=rev+1 WHERE iid=? AND bid IN
                  (SELECT id FROM batches WHERE status='open')""",(iid,))
    event(db,project,user,"request",iid,"移交申请与后续交付",f"{previous} → {new['name']} · {body.note}")
    return lookup(db,"intake",project,iid)


@router.get("/work/version",dependencies=[read_view])
def changes(project: ProjectId, db: DB,user: User):
    return {"revision":revision(db,project),"uid":user["id"],"inbox":project_updates(db,user)[1]}


@router.get("/work",dependencies=[read_view])
def work(project: ProjectId, db: DB, user: User):
    version=revision(db,project)
    staff=user["role"] in STAFF
    manager=user["role"]=="pm"
    items=[]
    for row in db.execute("""SELECT i.*,u.name author FROM intake i JOIN users u ON u.id=i.uid
            WHERE i.pid=? AND (?=1 OR i.uid=?) ORDER BY i.id DESC""",
            (project,int(staff or manager),user["id"])):
        item=dict(row)
        if not staff and item["uid"]!=user["id"]:
            for key in ("body","reference"):
                del item[key]
        items.append(item)
    plan=planning.work_plan(db,project,user)
    data=transfers.data_view(db,project,user,plan)
    return {"revision":version,"requests":items,"transfers":data,"jobs":jobs.job_list(db,project,user),
            "handoffs":delivery.handoffs(db,project,user),"queries":queries.visible(db,project,user),**plan}
