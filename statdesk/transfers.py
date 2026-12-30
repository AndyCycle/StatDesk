"""Controlled transfer of immutable SAS input snapshots into a delivery batch."""
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Query
from pydantic import Field

from . import storage as store
from .access import DB, User, ProjectId, read_view, Scope, LEADS, STAFF, lock_project, require
from .coordination import Form, Change, check, event, lookup, same, history
from .planning import Basis, Identifier, PROGRAMMERS, open_batch
from .operations import import_table

router=APIRouter()


class Proposal(Form):
    rev: int = Field(ge=1)
    alias: Identifier
    reference: str = Field(min_length=1,max_length=120)


class Upload(Proposal):
    name: str = Field(pattern=r"^[^\\/\x00-\x1f]{1,160}$")


class Link(Proposal):
    fid: int


class Disposition(Change):
    action: Literal["accept","reject"]


class Amendment(Basis,Change):
    pass


def snapshots(db,pid):
    return [dict(r) for r in db.execute("""SELECT t.*,u.name sender,f.name filename FROM transfers t
            JOIN users u ON t.uid=u.id JOIN files f ON t.fid=f.id WHERE t.pid=? ORDER BY t.id DESC""",(pid,))]


def check_snapshot(db,item):
    file=store.get_file(db,item["pid"],item["fid"],"table")
    check(file["sha"]==item["sha"] and store.sha(file["content"].encode())==item["snapshot_sha"],
          f"传输 #{item['id']} 的文件或规范化快照校验失败。请暂停使用并核实原始档案。")


def dependencies(task,rows):
    keys=(task["input_key"],task["event_key"])
    linked=[r for r in rows if r["bid"]==task["bid"] and r["alias"] in keys]
    return {"inputs":{r["alias"]:r["fid"] for r in linked if r["status"]=="active"},
            "pending":[r["alias"] for r in linked if r["status"]=="pending"]}


def data_view(db,pid,user,plan):
    role=user["role"]
    if role not in (*STAFF,"dm","pm"):
        return []
    rows=snapshots(db,pid)
    if role in STAFF:
        for t in plan["tasks"]:
            t.update(dependencies(t,rows))
        return rows
    if role=="pm":
        return [{k:r[k] for k in ("id","bid","alias","created","status")} for r in rows]
    return [r for r in rows if r["uid"]==user["id"]]


def invalidate(db,pid,bid,user,note,alias=None):
    tasks=db.execute("SELECT * FROM tasks WHERE pid=? AND bid=? AND status<>'withdrawn'",(pid,bid)).fetchall()
    for t in tasks:
        if alias and alias not in (t["input_key"],t["event_key"]):
            continue
        state=t["status"] if t["status"] in ("assigned","blocked","working") else "invalidated"
        db.execute("""UPDATE jobs SET status='superseded',message='输入或依据已变更',finished=?
                      WHERE tid=? AND status IN ('queued','running')""",(store.now(),t["id"]))
        db.execute("UPDATE tasks SET rid=NULL,status=?,rev=rev+1 WHERE id=?",(state,t["id"]))
        event(db,pid,user,"task",t["id"],"输入或依据变更",note+(f" · 原记录 #{t['rid']} 已退出" if t["rid"] else ""))


def can_propose(db,pid,bid,body):
    same(open_batch(db,pid,bid),body.rev)
    check(not db.execute("SELECT id FROM transfers WHERE bid=? AND alias=? AND status='pending'",
                         (bid,body.alias.upper())).fetchone(),"此表还有待验收的传输，请先处理。")


def propose(db,pid,bid,user,body,fid):
    can_propose(db,pid,bid,body)
    file=store.get_file(db,pid,fid,"table")
    alias=body.alias.upper()
    check(not db.execute("SELECT id FROM transfers WHERE bid=? AND alias=? AND fid=? AND status='active'",
                         (bid,alias,fid)).fetchone(),"已采用完全相同的内容。")
    snapshot_sha=store.sha(file["content"].encode())
    key=db.execute("""INSERT INTO transfers(pid,bid,uid,alias,fid,sha,snapshot_sha,reference,created)
                 VALUES(?,?,?,?,?,?,?,?,?) RETURNING id""",
                 (pid,bid,user["id"],alias,fid,file["sha"],snapshot_sha,body.reference,store.now())).fetchone()["id"]
    db.execute("UPDATE batches SET rev=rev+1 WHERE id=?",(bid,))
    eid=event(db,pid,user,"batch",bid,"提交数据",f"{alias} · {body.reference} · {file['sha'][:12]}")
    db.execute("INSERT INTO event_details(eid,transfer_id) VALUES(?,?)",(eid,key))
    return lookup(db,"transfers",pid,key)


@router.post("/batches/{bid}/transfers",status_code=201)
def upload(project: ProjectId, study: Scope, bid: int, user: User, db: DB, params: Annotated[Upload,Query()],
           body: Annotated[bytes,Body(media_type="application/octet-stream")]):
    require(user,"dm",*PROGRAMMERS)
    can_propose(db,project,bid,params)
    fid=import_table(db,study,user,params.name,body,reuse=True)
    return propose(db,project,bid,user,params,fid)


@router.post("/batches/{bid}/link",status_code=201)
def attach(project: ProjectId,bid: int,body: Link,db: DB,user: User):
    require(user,*PROGRAMMERS)
    lock_project(db,project,user)
    return propose(db,project,bid,user,body,body.fid)


@router.post("/transfers/{key}")
def decide(project: ProjectId,key: int,body: Disposition,db: DB,user: User):
    require(user,*LEADS)
    lock_project(db,project,user)
    item=lookup(db,"transfers",project,key)
    bid,alias=item["bid"],item["alias"]
    open_batch(db,project,bid)
    same(item,body.rev)
    check(item["status"]=="pending","仅可验收待处理的传输。")
    accepted=body.action=="accept"
    if accepted:
        check(item["uid"]!=user["id"],"请由另一位负责人验收本次传输。",403)
        check_snapshot(db,item)
        db.execute("UPDATE transfers SET status='superseded',rev=rev+1 WHERE bid=? AND alias=? AND status='active'",
                   (bid,alias))
        invalidate(db,project,bid,user,f"{alias} · {item['reference']} · {item['sha'][:12]}",alias)
    db.execute("UPDATE transfers SET status=?,rev=rev+1,reviewer=?,response=? WHERE id=?",
               ("active" if accepted else "rejected",user["id"],body.note,key))
    db.execute("UPDATE batches SET rev=rev+1 WHERE id=?",(bid,))
    eid=event(db,project,user,"batch",bid,"验收通过" if accepted else "退回数据",f"{alias} · #{key} · {body.note}")
    db.execute("INSERT INTO event_details(eid,transfer_id) VALUES(?,?)",(eid,key))
    return lookup(db,"transfers",project,key)


@router.get("/batches/{bid}",dependencies=[read_view])
def batch_details(project: ProjectId,bid: int,db: DB,user: User):
    require(user,*STAFF)
    return lookup(db,"batches",project,bid) | {"history":history(db,project,"batch",bid)}


@router.post("/batches/{bid}")
def amend(project: ProjectId,bid: int,body: Amendment,db: DB,user: User):
    require(user,*LEADS)
    lock_project(db,project,user)
    batch=open_batch(db,project,bid)
    same(batch,body.rev)
    old=(batch["source"],batch["shell"],batch["cutoff"])
    new=(body.source,body.shell,body.cutoff.isoformat())
    check(old!=new,"尚未修改批次依据。",422)
    check(not db.execute("SELECT 1 FROM transfers WHERE bid=? AND status='pending'",(bid,)).fetchone(),
          "请先处理待验收的数据传输。")
    note=f"{' / '.join(old)} → {' / '.join(new)} · {body.note}"
    if batch["cutoff"]!=body.cutoff.isoformat():
        db.execute("UPDATE transfers SET status='superseded',rev=rev+1 WHERE bid=? AND status='active'",(bid,))
        note+=" · 截止日期变更，原快照停用，需重新交接验收"
    db.execute("UPDATE batches SET source=?,shell=?,cutoff=?,rev=rev+1 WHERE id=?",(*new,bid))
    invalidate(db,project,bid,user,note)
    event(db,project,user,"batch",bid,"修订批次依据",note)
    return lookup(db,"batches",project,bid)
