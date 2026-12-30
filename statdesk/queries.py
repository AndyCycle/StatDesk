"""Targeted, versioned questions that must close before QC acceptance or issue."""
from datetime import date
from typing import Literal

from fastapi import APIRouter

from . import storage as store
from .access import DB, User, ProjectId, read_view, LEADS, STAFF, lock_project, member, require
from .coordination import Change, check, event, lookup, same, history
from .planning import open_batch

router=APIRouter()
ROLES={"data":"dm","safety":"pv","writing":"mw","schedule":"pm"}


class Question(Change):
    tid: int
    target: int
    topic: Literal["data","safety","writing","schedule"]
    due: date


class Resolution(Change):
    action: Literal["answer","further","resolve","handover"]
    impact: Literal["none","rerun"] | None = None
    target: int | None = None


def require_closed(db,tid):
    check(not db.execute("SELECT id FROM queries WHERE tid=? AND status<>'resolved'",(tid,)).fetchone(),
          "仍有部门核对单未关闭，请先处理并评估对输出的影响。")


def outstanding(db,pid):
    return {r["tid"] for r in db.execute("SELECT DISTINCT tid FROM queries WHERE pid=? AND status<>'resolved'",(pid,))}


def visible(db,pid,user):
    return [dict(r) for r in db.execute("""SELECT q.*,t.output,t.bid,u.name assignee,v.name author FROM queries q
                 JOIN tasks t ON q.tid=t.id JOIN users u ON q.target=u.id JOIN users v ON q.uid=v.id
                 WHERE q.pid=? AND (?=1 OR q.target=?) ORDER BY q.due,q.id""",
                 (pid,int(user["role"] in STAFF),user["id"]))]


@router.post("/queries",status_code=201)
def submit(project: ProjectId,body: Question,user: User,db: DB):
    require(user,*STAFF)
    lock_project(db,project,user)
    task=lookup(db,"tasks",project,body.tid)
    check(user["id"] in (task["owner"],task["reviewer"]) or user["role"] in LEADS,
          "请由任务主程、复核员或统计负责人发起核对。",403)
    same(task,body.rev)
    open_batch(db,project,task["bid"])
    check(task["status"]!="withdrawn","撤销的输出不能新增核对。")
    person=member(db,project,body.target,ROLES[body.topic])
    qid=db.execute("""INSERT INTO queries(pid,tid,uid,target,topic,due,created) VALUES(?,?,?,?,?,?,?) RETURNING id""",
          (project,task["id"],user["id"],body.target,body.topic,body.due.isoformat(),store.now())).fetchone()["id"]
    db.execute("UPDATE tasks SET rev=rev+1 WHERE id=?",(body.tid,))
    event(db,project,user,"query",qid,"发起核对",body.note)
    event(db,project,user,"task",body.tid,"等待部门核对",f"Q-{qid} · {person['name']} · {body.due}")
    return lookup(db,"queries",project,qid)


@router.get("/queries/{qid}",dependencies=[read_view])
def details(project: ProjectId,qid: int,user: User,db: DB):
    item=lookup(db,"queries",project,qid)
    check(user["role"] in STAFF or user["id"]==item["target"],"仅指定协作者与统计团队可查看。",403)
    return item | {"history":history(db,project,"query",qid)}


@router.post("/queries/{qid}")
def resolve(project: ProjectId,qid: int,body: Resolution,user: User,db: DB):
    lock_project(db,project,user)
    item=lookup(db,"queries",project,qid)
    if body.action=="answer":
        check(user["id"]==item["target"],"请由指定协作者回复。",403)
    else:
        require(user,*LEADS)
    same(item,body.rev)
    task=lookup(db,"tasks",project,item["tid"])
    open_batch(db,project,task["bid"])
    check(item["status"]!="resolved","核对已关闭。")
    note=body.note
    if body.action=="answer":
        check(item["status"]=="open","请等待统计负责人确认。")
        state,label="answered","回复核对"
    elif body.action=="handover":
        new=member(db,project,body.target,ROLES[item["topic"]])
        check(body.target!=item["target"],"请选择其他协作者。",422)
        db.execute("UPDATE queries SET target=? WHERE id=?",(body.target,qid))
        note=f"转交 {new['name']} · {note}"
        state,label="open","移交核对"
    else:
        check(item["status"]=="answered","收到回复后再评估影响。")
        if body.action=="further":
            state,label="open","请继续核对"
        else:
            check(body.impact,"请选择是否需要重新执行。",422)
            state="resolved"
            if body.impact=="rerun":
                check(task["status"]!="running","请先取消运行中作业，或等待作业完成。")
                db.execute("UPDATE tasks SET rid=NULL,status='invalidated' WHERE id=?",(task["id"],))
                label="关闭核对，须重跑"
            else:
                label="关闭核对，无需重跑"
    db.execute("UPDATE queries SET status=?,rev=rev+1 WHERE id=?",(state,qid))
    db.execute("UPDATE tasks SET rev=rev+1 WHERE id=?",(task["id"],))
    event(db,project,user,"query",qid,label,note)
    event(db,project,user,"task",task["id"],label,f"Q-{qid}")
    return lookup(db,"queries",project,qid)
