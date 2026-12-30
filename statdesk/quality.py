"""Review of a selected output. Same-code SAS repetition and external QC have distinct evidence."""
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Request
from pydantic import Field

from . import VERSION, DeskError, numeric, storage as store
from .data import sha
from .operations import attachment
from .sas_engine import SASFailure
from .access import DB, User, ProjectId, read_view, STAFF, require, lock_project
from .coordination import Change, check, event, lookup, same
from .jobs import bound_plan
from .plan import Plan
from .planning import open_batch, participants
from .queries import require_closed

router=APIRouter()


class Review(Change):
    rid: int
    action: Literal["submit","return","approve"]
    confirmed: bool = False
    compare: int | None = None
    program: str = Field("",max_length=240)
    reference: str = Field("",max_length=240)
    qc_sha: str = Field("",pattern=r"^([a-f0-9]{64})?$")
    resolution: str = Field("",max_length=500)


def check_submission(item):
    plan = item["plan"]
    if item["demo"]:
        raise DeskError("演示项目仅用于演练，不能提交正式复核。")
    if not (plan.get("source") and plan.get("output_id")):
        raise DeskError("提交前请在新版本中填写方案或 SAP 版本和输出编号。")
    if item["tool"] == "sap" and item["result"]["numbers"]["pending"]:
        raise DeskError("请补全计划中待确认的章节并创建新版再提交。")
    if item["tool"] not in {"sap","size"}:
        if not plan.get("population"):
            raise DeskError("提交前请补充分析人群说明。")
        try:
            date.fromisoformat(plan.get("cutoff",""))
        except ValueError:
            raise DeskError("提交前请填写数据截止日期，格式为 YYYY-MM-DD。") from None


def current_run(db,pid,task):
    participants(db,pid,task["owner"],task["reviewer"])
    item=store.get_run(db,pid,task["rid"])
    check_submission(item)
    plan=Plan(**item["plan"])
    batch=bound_plan(db,pid,task,plan)
    job=db.execute("SELECT * FROM jobs WHERE pid=? AND tid=? AND rid=? AND status='done'",
                   (pid,task["id"],item["id"])).fetchone()
    check(job and item["uid"]==task["owner"] and job["shell"]==batch["shell"]
          and item["version"]==VERSION and item["inputs"]==store.inputs_for(db,pid,plan)[1],
          "程序、责任人、表壳或输入快照已变更，请重新生成输出。")
    store.get_archive(db,pid,item["id"])
    return item


def confirm_repeat(db,pid,item,uid,compare):
    proof=store.get_run(db,pid,compare)
    check(proof["parent"]==item["id"] and proof["uid"]==uid and proof["version"]==item["version"]
          and proof["inputs"]==item["inputs"] and proof["plan"]==item["plan"]
          and proof["result"]["sas"].get("compared"),
          "请选择本人针对本版的 SAS 复算记录，原始输出表须通过 PROC COMPARE。")
    store.get_archive(db,pid,compare)


@router.post("/tasks/{tid}/review")
def review(project: ProjectId,tid: int,body: Review,db: DB,user: User):
    require(user,*STAFF)
    lock_project(db,project,user)
    task=lookup(db,"tasks",project,tid)
    uid=user["id"]
    submit=body.action=="submit"
    check(uid==task["owner" if submit else "reviewer"],"请由任务指定的主程或独立复核人操作。",403)
    same(task,body.rev)
    batch=open_batch(db,project,task["bid"])
    check(task["rid"]==body.rid and task["status"]==("draft" if submit else "review"),
          "该分析已退出当前任务，或复核环节已变更。")
    item=current_run(db,project,task)
    check(item["state"]==("draft" if submit else "pending"),"该记录当前不允许此操作。")
    if submit:
        state,label="review","提交独立复核"
        db.execute("UPDATE runs SET state='pending' WHERE id=?",(body.rid,))
    else:
        state,label="returned","退回编程"
        if body.action=="approve":
            require_closed(db,tid)
            check(body.confirmed and body.compare and body.program and body.reference and body.qc_sha
                  and body.resolution,"请完成逐项核对并登记复算、独立程序、质控报告及差异处理记录。",422)
            confirm_repeat(db,project,item,uid,body.compare)
            numeric_id=numeric.proof(db,item,uid,batch["require_numeric"])
            saved=db.execute("""INSERT INTO quality(pid,tid,rid,uid,created,compare_id,program,reference,qc_sha,
                    resolution,digest,numeric_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING rid""",
                    (project,tid,body.rid,uid,store.now(),body.compare,body.program,body.reference,body.qc_sha,
                     body.resolution,item["digest"],numeric_id)).fetchone()
            check(saved,"该复核报告已用于其他版本。请提供对应本次输出的独立质控证据。")
            state,label="approved","独立复核通过"
        db.execute("UPDATE runs SET state=?,reviewer=?,reviewed=?,comment=? WHERE id=?",
                   (state,uid,store.now(),body.note,body.rid))
    db.execute("UPDATE tasks SET status=?,rev=rev+1 WHERE id=?",(state,tid))
    event(db,project,user,"task",tid,label,f"分析 #{body.rid} · {item['digest'][:12]} · {body.note}")
    return lookup(db,"tasks",project,tid)


def pending_review(db,project,tid,user):
    task=lookup(db,"tasks",project,tid)
    check(task["reviewer"]==user["id"],"仅指定复核人可在本版复核时核对数值。",403)
    check(task["status"]=="review","任务不在独立复核阶段。")
    return task,current_run(db,project,task)


@router.get("/tasks/{tid}/numeric.csv",dependencies=[read_view])
def numeric_template(project: ProjectId,tid: int,db: DB,user: User,request: Request,practice: bool=False):
    task,item=pending_review(db,project,tid,user)
    keys=numeric.original(db,project,item)
    sample=None
    if practice:
        check(request.app.state.training,"模拟对照表仅供独立演练使用。",403)
        from .training import example_values
        sample=example_values(db,item,keys)
    content=numeric.form(item,keys,sample)
    label="PRACTICE" if practice else "BLANK"
    return attachment(content,"text/csv",f"{task['output']}_{item['id']}_{label}.csv")


def finish_numeric(db,project,user,tid,rid,cid,status,job=None,archive=None):
    store.begin(db,project)
    saved=db.execute("""UPDATE numeric_checks SET status=?,job=?,archive_sha=?,archive=?
                 WHERE id=? AND status='running' RETURNING *""",
                 (status,job,sha(archive) if archive else None,archive,cid)).fetchone()
    check(saved,"核对作业已中断，请刷新查看状态。")
    db.execute("UPDATE tasks SET rev=rev+1 WHERE id=? AND rid=? AND status='review'",(tid,rid))
    label={"match":"一致","mismatch":"有差异","failed":"失败"}[status]
    event(db,project,user,"task",tid,"独立数值核对"+label,f"分析 #{rid} · 核对 #{cid} · {job or '未完成'}")
    db.commit()
    return saved


@router.post("/tasks/{tid}/numeric",status_code=201)
def numeric_check(project: ProjectId,tid: int,rid: int,rev: int,db: DB,user: User,
                  body: Annotated[bytes,Body(media_type="application/octet-stream")]):
    lock_project(db,project,user)
    task,item=pending_review(db,project,tid,user)
    same(task,rev)
    check(task["rid"]==rid,"分析版本已变化，请重新下载模板。")
    table=numeric.staged(body,item["digest"],numeric.original(db,project,item))
    source=sha(body)
    row=db.execute("""INSERT INTO numeric_checks(pid,tid,rid,uid,created,digest,source_sha,status)
               VALUES(?,?,?,?,?,?,?,'running') ON CONFLICT DO NOTHING RETURNING id""",
               (project,tid,rid,user["id"],store.now(),item["digest"],source)).fetchone()
    check(row,"本次分析已有数值核对正在进行。")
    cid=row["id"]
    event(db,project,user,"task",tid,"启动独立数值核对",f"分析 #{rid} · 核对 #{cid} · CSV {source}")
    db.commit()
    try:
        status,meta,archive=numeric.compare(table,item,user,source)
    except Exception as exc:
        if isinstance(exc,SASFailure):
            db.execute("INSERT INTO sas_failures VALUES(?,?,?)",(exc.job,project,exc.log))
            db.commit()
        finish_numeric(db,project,user,tid,rid,cid,"failed",getattr(exc,"job",None))
        raise
    saved=finish_numeric(db,project,user,tid,rid,cid,status,meta["job"],archive)
    lock_project(db,project,user)
    current,_=pending_review(db,project,tid,user)
    check(current["rid"]==rid,"当前分析已变化，此次核对保留在历史记录。")
    return numeric.details(saved)


@router.get("/tasks/{tid}/numeric/{cid}")
def numeric_download(project: ProjectId,tid: int,cid: int,db: DB,user: User):
    require(user,*STAFF)
    lock_project(db,project,user)
    row=lookup(db,"numeric_checks",project,cid)
    check(row["tid"]==tid,"该核对存档不属于此任务。",404)
    numeric.verify(row)
    store.audit(db,project,user["id"],"导出数值核对存档",f"#{cid} · {row['archive_sha']}")
    return attachment(row["archive"],"application/zip",f"StatDesk_QC_{row['rid']}_{cid}.zip")
