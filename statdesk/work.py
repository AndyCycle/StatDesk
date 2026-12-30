"""Department intake and the role-specific project workspace."""
from typing import Literal

from fastapi import APIRouter

from .access import DB, User, ProjectId, read_view, LEADS, STAFF, require, lock_project, member
from .coordination import Change, check, event, history, lookup, project_updates, revision, same
from . import activity, delivery, intake, jobs, planning, quality, queries, schedule_import, transfers, triage

router=APIRouter(prefix="/api/projects/{pid}")
router.include_router(activity.router)
router.include_router(intake.router)
router.include_router(planning.router)
router.include_router(schedule_import.router)
router.include_router(transfers.router)
router.include_router(jobs.router)
router.include_router(quality.router)
router.include_router(delivery.router)
router.include_router(triage.router)
router.include_router(queries.router)


class Decision(Change):
    action: Literal["clarify","reply","decline","withdraw"]


@router.get("/requests/{iid}",dependencies=[read_view])
def request_details(project: ProjectId, iid: int, db: DB, user: User):
    item=lookup(db,"intake",project,iid)
    check(user["role"] in STAFF or item["uid"]==user["id"],"仅需求提出人和统计团队能查看详细内容。",403)
    link=db.execute("SELECT external_id FROM intake_links WHERE iid=?",(iid,)).fetchone()
    if link:
        item["external_id"]=link["external_id"]
    past=history(db,project,"request",iid)
    if user["role"] in LEADS:
        item.update(triage.request_draft(item,past))
    return item | {"history":past}


@router.post("/requests/{iid}")
def decide(project: ProjectId, iid: int, body: Decision, db: DB, user: User):
    lock_project(db,project,user)
    item=lookup(db,"intake",project,iid)
    if body.action in ("reply","withdraw"):
        check(item["uid"]==user["id"],"请由原申请人操作。",403)
        if body.action=="reply":
            intake.check_scope(body.note)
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
    return {"revision":revision(db,project),"uid":user["id"],"inbox":project_updates(db,user)[1],
            "read":activity.cursor(db,project,user)}


@router.get("/work",dependencies=[read_view])
def work(project: ProjectId, db: DB, user: User):
    version=revision(db,project)
    staff=user["role"] in STAFF
    manager=user["role"]=="pm"
    items=[]
    for row in db.execute("""SELECT i.*,u.name author,l.external_id FROM intake i JOIN users u ON u.id=i.uid
            LEFT JOIN intake_links l ON l.iid=i.id
            WHERE i.pid=? AND (?=1 OR i.uid=?) ORDER BY i.id DESC""",
            (project,int(staff or manager),user["id"])):
        item=dict(row)
        if not staff and item["uid"]!=user["id"]:
            for key in ("body","reference","external_id"):
                del item[key]
        items.append(item)
    plan=planning.work_plan(db,project,user)
    data=transfers.data_view(db,project,user,plan)
    return {"revision":version,"requests":items,"activity":activity.summary(db,project,user),
            "transfers":data,"jobs":jobs.job_list(db,project,user),
            "handoffs":delivery.handoffs(db,project,user),"queries":queries.visible(db,project,user),**plan}
