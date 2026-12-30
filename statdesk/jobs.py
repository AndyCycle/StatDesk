"""One durable, serial controlled-output queue for the single application service."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import json
import logging
import threading
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import Field

from . import VERSION, DeskError, storage as store
from .access import DB, User, ProjectId, STAFF, LEADS, lock_project, require
from .analysis import analyse
from .coordination import Form, check, event, lookup, same
from .data import encode
from .plan import Plan, validate
from .planning import PROGRAMMERS, open_batch, participants
from .sas_engine import SASFailure
from .transfers import check_snapshot, dependencies

router=APIRouter()


class Command(Form):
    tid: int
    rev: int = Field(ge=1)
    key: UUID
    plan: Plan


class Cancellation(Form):
    note: str = Field(min_length=1,max_length=500)


def bound_plan(db,pid,task,plan):
    batch=open_batch(db,pid,task["bid"])
    inputs=db.execute("""SELECT * FROM transfers WHERE pid=? AND bid=? AND alias IN (?,?)
                         AND status IN ('active','pending')""",
                      (pid,task["bid"],task["input_key"],task["event_key"])).fetchall()
    links=dependencies(task,inputs)
    check(not links["pending"],"依赖表正在等待数据验收，请先完成数据交接。")
    for raw in inputs:
        check_snapshot(db,raw)
    for key in (task["input_key"],task["event_key"]):
        check(not key or key in links["inputs"],f"尚未验收 {key} 数据。")
    required={"tool":task["tool"],"title":task["title"],"output_id":task["output"],
              "source":batch["source"],"cutoff":batch["cutoff"],"population":task["population"],
              "dataset_id":links["inputs"].get(task["input_key"]),"ae_id":links["inputs"].get(task["event_key"])}
    check(all(getattr(plan,k)==v for k,v in required.items()),
          "分析参数与任务、批次依据或当前数据版本不一致，请从任务重新打开分析。")
    return batch


def visible_job(job):
    return {k:v for k,v in dict(job).items() if k not in ("plan","token")}


def job_list(db,pid,user):
    if user["role"] not in STAFF:
        return []
    return [visible_job(r) for r in db.execute("""SELECT j.*,t.output,u.name author FROM jobs j
        JOIN tasks t ON t.id=j.tid JOIN users u ON j.uid=u.id WHERE j.pid=?
        ORDER BY CASE WHEN j.status IN ('running','queued') THEN 0 ELSE 1 END, j.id DESC LIMIT 100""",(pid,))]


def control(db,pid,rid):
    row=db.execute("""SELECT j.id AS job_id,j.tid,j.shell,t.status,t.rev,t.rid,t.reviewer,t.owner,b.code,b.id AS bid
        FROM jobs j JOIN tasks t ON j.tid=t.id JOIN batches b ON t.bid=b.id WHERE j.pid=? AND j.rid=?""",
        (pid,rid)).fetchone()
    if row:
        return dict(row) | {"current":row["rid"]==rid}


@router.post("/jobs",status_code=202)
def enqueue(project: ProjectId,body: Command,db: DB,user: User,request: Request):
    require(user,*PROGRAMMERS)
    lock_project(db,project,user)
    t=lookup(db,"tasks",project,body.tid)
    check(t["owner"]==user["id"],"只有该任务的主程可以提交受控作业。",403)
    params=encode(body.plan.model_dump(exclude_defaults=True))
    prior=db.execute("SELECT * FROM jobs WHERE pid=? AND uid=? AND token=?",
                     (project,user["id"],str(body.key))).fetchone()
    if prior:
        check(prior["tid"]==body.tid and prior["plan"]==params and prior["task_rev"]==body.rev,
              "同一请求标识已用于另一版参数，请重新打开任务。")
        return visible_job(prior)
    same(t,body.rev)
    check(t["status"] in ("assigned","working","returned","invalidated","draft"),"请先解除阻塞或完成当前流程。")
    participants(db,project,t["owner"],t["reviewer"])
    batch=bound_plan(db,project,t,body.plan)
    data,_=store.inputs_for(db,project,body.plan)
    validate(body.plan,data)
    row=db.execute("""INSERT INTO jobs(pid,tid,task_rev,uid,token,created,plan,shell,version,parent)
          VALUES(?,?,?,?,?,?,?,?,?,?) RETURNING *""",
          (project,t["id"],body.rev,user["id"],str(body.key),store.now(),params,batch["shell"],VERSION,t["rid"])).fetchone()
    db.execute("UPDATE tasks SET status='running',rev=rev+1,rid=NULL WHERE id=?",(t["id"],))
    event(db,project,user,"task",t["id"],"提交 SAS 队列",f"作业 #{row['id']} · {t['output']}")
    db.commit()
    request.app.state.pool.submit(process,request.app.state,project,row["id"])
    return visible_job(row)


@router.get("/jobs/{jid}")
def details(project: ProjectId,jid: int,db: DB,user: User):
    require(user,*STAFF)
    return visible_job(lookup(db,"jobs",project,jid))


def end_job(db,job,status,note,actor,log_id=None):
    db.execute("UPDATE jobs SET status=?,finished=?,message=?,log_id=? WHERE id=?",
               (status,store.now(),note,log_id,job["id"]))
    db.execute("UPDATE tasks SET status='working',rev=rev+1 WHERE id=? AND status='running'",(job["tid"],))
    event(db,job["pid"],actor,"task",job["tid"],"作业未采纳",f"#{job['id']} · {note}")


@router.post("/jobs/{jid}/cancel")
def cancel(project: ProjectId,jid: int,body: Cancellation,db: DB,user: User):
    require(user,*PROGRAMMERS)
    lock_project(db,project,user)
    job=lookup(db,"jobs",project,jid)
    check(job["uid"]==user["id"] or user["role"] in LEADS,"请由主程或负责人取消。",403)
    check(job["status"] in ("running","queued"),"作业已结束。")
    end_job(db,job,"cancelled",body.note,user)
    return visible_job(lookup(db,"jobs",project,jid))


def revoke(db,actor,uid,pid=None):
    jobs=db.execute("""SELECT j.* FROM jobs j JOIN tasks t ON t.id=j.tid
            WHERE j.status IN ('queued','running') AND (j.uid=? OR t.reviewer=?) AND (?=0 OR j.pid=?)""",
            (uid,uid,pid or 0,pid or 0)).fetchall()
    for j in jobs:
        end_job(db,j,"superseded","任务成员的项目权限已收回。",actor)


def ready(db,job,plan):
    pid=job["pid"]
    t=lookup(db,"tasks",pid,job["tid"])
    check(job["version"]==VERSION and t["owner"]==job["uid"] and t["status"]=="running",
          "执行版本或任务已变更，请重新提交。")
    owner,_=participants(db,pid,t["owner"],t["reviewer"])
    batch=bound_plan(db,pid,t,plan)
    check(job["shell"]==batch["shell"],"表壳版本已变更。")
    return owner


def run_job(path,pid,jid,training):
    with store.connect(path) as db:
        store.begin(db,pid)
        job=lookup(db,"jobs",pid,jid)
        if job["status"]!="queued":
            return
        plan=Plan(**json.loads(job["plan"]))
        owner=ready(db,job,plan)
        project=store.project_for(db,owner,pid)
        data,inputs=store.inputs_for(db,pid,plan)
        db.execute("UPDATE jobs SET status='running',started=? WHERE id=?",(store.now(),jid))
        event(db,pid,owner,"task",job["tid"],"开始 SAS 批处理",f"作业 #{jid}")
    result,archive=analyse(plan,data,inputs,project,owner["name"],training=training)
    with store.connect(path) as db:
        store.begin(db,pid)
        job=lookup(db,"jobs",pid,jid)
        if job["status"]!="running":
            return
        ready(db,job,plan)
        check(inputs==store.inputs_for(db,pid,plan)[1],"运行中的数据快照已变更。")
        rid=store.save_run(db,pid,owner["id"],plan,inputs,result,job["parent"],archive)
        db.execute("UPDATE jobs SET status='done',finished=?,rid=? WHERE id=?",(store.now(),rid,jid))
        db.execute("UPDATE tasks SET status='draft',rev=rev+1,rid=? WHERE id=?",(rid,job["tid"]))
        event(db,pid,owner,"task",job["tid"],"生成待提交草稿",f"作业 #{jid} → 分析 #{rid}")


def process(state,pid,jid):
    path=state.path
    try:
        run_job(path,pid,jid,bool(state.training))
    except Exception as exc:
        if isinstance(exc,DeskError):
            note=str(exc)
        else:
            logging.error("StatDesk job #%s failed (%s)",jid,type(exc).__name__)
            note=f"作业执行异常（{type(exc).__name__}），请联系管理员核查。"
        with store.connect(path) as db:
            store.begin(db,pid)
            job=lookup(db,"jobs",pid,jid)
            if job["status"] not in ("queued","running"):
                return
            log_id=None
            if isinstance(exc,SASFailure):
                log_id=exc.job
                db.execute("INSERT INTO sas_failures VALUES(?,?,?)",(exc.job,pid,exc.log))
            outdated=isinstance(exc,DeskError) and exc.status in (403,409)
            end_job(db,job,"superseded" if outdated else "failed",note,{"id":job["uid"]},log_id)


def worker_lifespan(path):
    # Nested TestClients share one application, just like multiple browser sessions.
    lock=threading.Lock()
    clients=0

    @asynccontextmanager
    async def lifespan(app):
        nonlocal clients
        with lock:
            if not clients:
                with store.connect(path) as db:
                    store.begin(db)
                    for c in db.execute("UPDATE numeric_checks SET status='interrupted' WHERE status='running' RETURNING *").fetchall():
                        event(db,c["pid"],{"id":c["uid"]},"task",c["tid"],"独立数值核对中断",f"核对 #{c['id']} · 请重新核对")
                    for j in db.execute("SELECT * FROM jobs WHERE status='running'").fetchall():
                        end_job(db,j,"interrupted","服务中断，请核查后重新提交。",{"id":j["uid"]})
                    queued=db.execute("SELECT pid,id FROM jobs WHERE status='queued' ORDER BY id").fetchall()
                app.state.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix="statdesk-sas")
                for j in queued:
                    app.state.pool.submit(process,app.state,j["pid"],j["id"])
            clients+=1
        try:
            yield
        finally:
            with lock:
                clients-=1
                if not clients:
                    app.state.pool.shutdown(wait=True,cancel_futures=True)
    return lifespan
