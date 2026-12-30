"""Immutable recipient-specific handoffs. Reports are rendered before taking the write lock."""
import io
import json
from typing import Literal
import zipfile

from fastapi import APIRouter, Request
from pydantic import Field

from . import numeric, storage as store
from .access import DB, User, ProjectId, read_view, LEADS, STAFF, lock_project, member, require
from .coordination import Form, Change, check, event, lookup, same, history
from .data import encode, sha
from .exports import export_record
from .operations import attachment
from .planning import open_batch
from .quality import confirm_repeat, current_run
from .queries import require_closed
from .transfers import invalidate

router=APIRouter()


class Publish(Change):
    versions: dict[str,int]


class Citation(Form):
    rev: int = Field(ge=1)
    reference: str = Field(min_length=1,max_length=160)
    section: str = Field(min_length=1,max_length=160)


class Receipt(Change):
    action: Literal["ack","issue","resolve","confirm_recall","offline_recall"]
    reference: str = Field("",max_length=160)


def checklist(db,pid,bid,user,body):
    batch=open_batch(db,pid,bid)
    same(batch,body.rev)
    check(not db.execute("SELECT 1 FROM handoffs WHERE bid=? AND status='recalled'",(bid,)).fetchone(),
          "上次召回仍有接收人未确认停用。请先核实旧版副本处置。")
    check(not db.execute("SELECT 1 FROM transfers WHERE bid=? AND status='pending'",(bid,)).fetchone(),
          "仍有未处理的传输，暂缓交付。")
    tasks=db.execute("""SELECT t.*,i.uid recipient,i.department FROM tasks t JOIN intake i ON i.id=t.iid
                        WHERE t.pid=? AND t.bid=? ORDER BY t.output""",(pid,bid)).fetchall()
    check({str(t["id"]):t["rev"] for t in tasks}==body.versions,"清单已变化，请核对最新输出及版本后重新签发。")
    items=[]
    for t in tasks:
        require_closed(db,t["id"])
        if t["status"]=="withdrawn":
            continue
        check(t["status"]=="approved" and t["rid"],f"{t['output']} 尚未完成复核。")
        check(t["owner"]!=user["id"],"签发人须独立于该批次所有主程。",403)
        check(not batch["separate_signer"] or t["reviewer"]!=user["id"],
              "本批次签发人须独立于所有复核人。",403)
        member(db,pid,t["recipient"])
        item=current_run(db,pid,t)
        qc=db.execute("SELECT * FROM quality WHERE pid=? AND tid=? AND rid=?",(pid,t["id"],t["rid"])).fetchone()
        check(qc and qc["uid"]==t["reviewer"]==item["reviewer"] and qc["digest"]==item["digest"]
              and item["state"]=="approved",f"{t['output']} 缺少对应本版的有效独立复核。")
        confirm_repeat(db,pid,item,qc["uid"],qc["compare_id"])
        check(numeric.proof(db,item,qc["uid"],batch["require_numeric"])==qc["numeric_id"],
              f"{t['output']} 的数值核对记录与审批不匹配。")
        items.append((dict(t),item))
    check(items,"本批次没有可交付的输出。")
    return batch,items


def evidence(item):
    return {k:item["result"][k] for k in ("title","metrics","tables","notes")}


def build_packet(db,batch,task,item,issued,training):
    if task["department"]=="pm":
        return None
    from .access import LABELS
    label="虚构数据 · 仅限演练" if training else "受控交付"
    scope=f"{label} · {batch['code']} · {LABELS.get(task['department'],'统计')} · {issued[:10]}"
    report=item | {"release":scope,"shell":batch["shell"]}
    png=None
    if item["result"].get("figure"):
        with zipfile.ZipFile(io.BytesIO(store.get_archive(db,batch["pid"],item["id"]))) as raw:
            png=raw.read("figure.png")
    manifest={"project":item["code"],"batch":batch["code"],"output":task["output"],"run":item["id"],
              "source":batch["source"],"shell":batch["shell"],"cutoff":batch["cutoff"],
              "digest":item["digest"],"created":issued,"department":task["department"],"training":training}
    files={"evidence.json":encode(evidence(item)|manifest).encode()}
    for kind in ("docx","xlsx","rtf"):
        files[task["output"]+"."+kind]=export_record(report,kind,png)[0]
    if png:
        files[task["output"]+".png"]=png
    manifest["files"]={name:sha(value) for name,value in files.items()}
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json",json.dumps(manifest,ensure_ascii=False,indent=2).encode())
        for name,data in files.items():
            z.writestr(name,data)
    return stream.getvalue()


@router.post("/batches/{bid}/publish")
def publish(project: ProjectId,bid: int,body: Publish,user: User,db: DB,request: Request):
    require(user,*LEADS)
    batch,items=checklist(db,project,bid,user,body)
    issued=store.now()
    db.commit()
    training=bool(request.app.state.training)
    packets=[build_packet(db,batch,t,item,issued,training) for t,item in items]
    db.commit()
    lock_project(db,project,user)
    # Recheck after rendering in case permissions, evidence, scope or inputs changed.
    check(checklist(db,project,bid,user,body)==(batch,items),"交付准备期间清单发生变化。")
    for (task,item),content in zip(items,packets,strict=True):
        hid=db.execute("""INSERT INTO handoffs(pid,bid,tid,rid,uid,issuer,created,sha,digest)
             VALUES(?,?,?,?,?,?,?,?,?) RETURNING id""",
             (project,bid,task["id"],item["id"],task["recipient"],user["id"],issued,
              sha(content) if content else "",item["digest"])).fetchone()["id"]
        if content:
            db.execute("INSERT INTO parcels(hid,content) VALUES(?,?)",(hid,content))
        event(db,project,user,"handoff",hid,"签发交付",f"{batch['code']} · {task['output']} · 分析 #{item['id']}")
        event(db,project,user,"task",task["id"],"列入交付",f"交接单 #{hid} · {item['digest'][:12]}")
    db.execute("UPDATE batches SET rev=rev+1,status='released' WHERE id=?",(bid,))
    event(db,project,user,"batch",bid,"冻结并签发",body.note)
    return lookup(db,"batches",project,bid)


def handoffs(db,pid,user):
    staff=user["role"] in STAFF
    pm=user["role"]=="pm"
    rows=db.execute("""SELECT h.*,b.code batch,t.output,t.title,t.tool,t.iid,u.name recipient,u.role department
                FROM handoffs h JOIN batches b ON b.id=h.bid JOIN tasks t ON t.id=h.tid JOIN users u ON u.id=h.uid
                WHERE h.pid=? AND (?=1 OR h.uid=?) ORDER BY h.id DESC""",(pid,int(staff or pm),user["id"]))
    records=[]
    for r in rows:
        if pm and r["uid"]!=user["id"]:
            records.append({k:r[k] for k in ("id","uid","bid","tid","output","batch","department","status","created")})
        else:
            records.append(dict(r))
    return records


def authorized(db,pid,hid,user):
    h=lookup(db,"handoffs",pid,hid)
    check(h["uid"]==user["id"] or user["role"] in LEADS,"仅指定接收人或负责人可查看此交付内容。",403)
    return h


def parcel(db,h):
    check(h["status"] in ("sent","acknowledged"),"此交付已召回或存在未解决异议，请停止使用。")
    check(h["sha"],"项目管理交接单仅含进度与回执。",403)
    raw=db.execute("SELECT content FROM parcels WHERE hid=?",(h["id"],)).fetchone()["content"]
    check(sha(raw)==h["sha"],"交付包校验失败，已暂停下载。")
    return raw


@router.get("/handoffs/{hid}",dependencies=[read_view])
def details(project: ProjectId,hid: int,db: DB,user: User):
    item=authorized(db,project,hid,user)
    item["history"]=history(db,project,"handoff",hid)
    item["uses"]=[dict(r) for r in db.execute(
        "SELECT * FROM citations WHERE hid=? ORDER BY id",(hid,))]
    if item["status"] in ("sent","acknowledged") and item["sha"]:
        with zipfile.ZipFile(io.BytesIO(parcel(db,item))) as z:
            item["evidence"]=json.loads(z.read("evidence.json"))
            item["manifest"]=json.loads(z.read("manifest.json"))
    return item


@router.get("/handoffs/{hid}/download")
def download(project: ProjectId,hid: int,db: DB,user: User):
    lock_project(db,project,user)
    item=authorized(db,project,hid,user)
    raw=parcel(db,item)
    task=lookup(db,"tasks",project,item["tid"])
    batch=lookup(db,"batches",project,item["bid"])
    store.audit(db,project,user["id"],"下载受控交付",f"交接单 #{hid} · {item['sha']}")
    return attachment(raw,"application/zip",f"StatDesk_{batch['code']}_{task['output']}_{hid}.zip")


def recipient(db,project,hid,user,rev):
    lock_project(db,project,user)
    handoff=lookup(db,"handoffs",project,hid)
    check(handoff["uid"]==user["id"] and handoff["sha"],"仅指定的结果接收人可登记使用情况。",403)
    same(handoff,rev)
    return handoff


@router.post("/handoffs/{hid}/uses",status_code=201)
def cite(project: ProjectId,hid: int,body: Citation,db: DB,user: User):
    h=recipient(db,project,hid,user,body.rev)
    check(h["status"]=="acknowledged","仅可对已签收且未暂停的交付登记引用。")
    parcel(db,h)
    row=db.execute("""INSERT INTO citations(pid,hid,uid,reference,section,created) VALUES(?,?,?,?,?,?)
                     ON CONFLICT DO NOTHING RETURNING *""",
                   (project,hid,user["id"],body.reference,body.section,store.now())).fetchone()
    check(row,"当前文件版本和位置已登记，请核对原记录。")
    db.execute("UPDATE handoffs SET rev=rev+1 WHERE id=?",(hid,))
    event(db,project,user,"handoff",hid,"登记引用",f"#{row['id']} · {body.reference} · {body.section}")
    return dict(row)


@router.post("/handoffs/{hid}/uses/{cid}/retire")
def retire(project: ProjectId,hid: int,cid: int,body: Change,db: DB,user: User):
    recipient(db,project,hid,user,body.rev)
    row=db.execute("""UPDATE citations SET closed=?,closed_by=?,disposition=?
                      WHERE hid=? AND id=? AND closed IS NULL RETURNING *""",
                   (store.now(),user["id"],body.note,hid,cid)).fetchone()
    check(row,"引用不存在或已经停止。")
    db.execute("UPDATE handoffs SET rev=rev+1 WHERE id=?",(hid,))
    event(db,project,user,"handoff",hid,"停止引用",f"#{cid} · {body.note}")
    return dict(row)


@router.post("/handoffs/{hid}")
def respond(project: ProjectId,hid: int,body: Receipt,db: DB,user: User):
    lock_project(db,project,user)
    item=authorized(db,project,hid,user)
    note=body.note
    if body.action=="resolve":
        require(user,*LEADS)
        check(item["uid"]!=user["id"],"请由另一位负责人回复。",403)
    elif body.action=="offline_recall":
        require(user,*LEADS)
        check(item["issuer"]!=user["id"],"请由原签发人以外的负责人核实线下处置。",403)
        active=db.execute("""SELECT 1 FROM users WHERE id=? AND enabled=1
                       AND (role='admin' OR id IN (SELECT uid FROM members WHERE pid=?))""",
                       (item["uid"],project)).fetchone()
        check(not active,"当前接收人仍可访问项目，请由其本人确认停用。")
        check(body.reference,"请登记机构线下处置凭据编号。",422)
        note=f"{body.reference} · {body.note}"
    else:
        check(item["uid"]==user["id"],"请由交付指定接收人操作。",403)
    same(item,body.rev)
    allowed,state,label={
        "ack":(("sent",),"acknowledged","已签收"),
        "issue":(("sent","acknowledged"),"disputed","提出异议，暂停使用"),
        "resolve":(("disputed",),"sent","已答复，请重新核对"),
        "confirm_recall":(("recalled",),"retired","确认停止使用"),
        "offline_recall":(("recalled",),"retired","核实离岗人员线下处置"),
    }[body.action]
    check(item["status"] in allowed,"该交付当前状态不支持此操作。")
    if body.action=="confirm_recall":
        check(not db.execute("SELECT 1 FROM citations WHERE hid=? AND closed IS NULL",(hid,)).fetchone(),
              "请先逐条登记下游引用的停用情况。")
    if body.action=="offline_recall":
        db.execute("""UPDATE citations SET closed=?,closed_by=?,disposition=?
                      WHERE hid=? AND closed IS NULL""",(store.now(),user["id"],note,hid))
    db.execute("UPDATE handoffs SET status=?,rev=rev+1 WHERE id=?",(state,hid))
    event(db,project,user,"handoff",hid,label,note)
    return lookup(db,"handoffs",project,hid)


@router.post("/batches/{bid}/recall")
def recall(project: ProjectId,bid: int,body: Change,db: DB,user: User):
    require(user,*LEADS)
    lock_project(db,project,user)
    batch=lookup(db,"batches",project,bid)
    same(batch,body.rev)
    check(batch["status"]=="released","批次尚未签发。")
    for row in db.execute("""UPDATE handoffs SET status='recalled',rev=rev+1 WHERE bid=?
                            AND status IN ('sent','acknowledged','disputed') RETURNING id""",(bid,)).fetchall():
        event(db,project,user,"handoff",row["id"],"已召回，请立即停用",body.note)
    invalidate(db,project,bid,user,"批次召回 · "+body.note)
    db.execute("UPDATE batches SET rev=rev+1,status='open' WHERE id=?",(bid,))
    event(db,project,user,"batch",bid,"召回交付",body.note)
    return lookup(db,"batches",project,bid)
