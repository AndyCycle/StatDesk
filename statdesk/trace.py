"""Read-only verification and scoped inspection index for statistical leads."""
import argparse
import io
import json
import os
from pathlib import Path
import zipfile

from fastapi import APIRouter

from . import VERSION, DeskError, numeric, storage as store
from .access import DB, User, Scope, LEADS, lock_project, read_view, require
from .coordination import check
from .database import snapshot
from .data import encode, sha
from .operations import attachment
from .plan import Plan
from .quality import confirm_repeat
from .transfers import check_snapshot

router=APIRouter()


def inspect_project(db,pid):
    """Check immutable SAS inputs, outputs and archives against their stored digests."""
    counts={"runs":0,"profiles":0,"quality":0,"parcels":0,"transfers":0}
    for transfer in db.execute("SELECT * FROM transfers WHERE pid=?",(pid,)).fetchall():
        check_snapshot(db,transfer)
        counts["transfers"]+=1
    for row in db.execute("SELECT id FROM runs WHERE pid=? ORDER BY id",(pid,)).fetchall():
        rid=row["id"]
        run=store.get_run(db,pid,rid)
        store.get_archive(db,pid,rid)
        check(store.inputs_for(db,pid,Plan(**run["plan"]))[1]==run["inputs"],
              f"记录 #{rid} 与当前保存的数据快照不一致。")
        counts["runs"]+=1
    for row in db.execute("""SELECT f.id FROM files f JOIN import_evidence a ON a.fid=f.id
                            WHERE f.pid=?""",(pid,)).fetchall():
        store.get_archive(db,pid,row["id"],imported=True)
        counts["profiles"]+=1
    for row in db.execute("SELECT * FROM numeric_checks WHERE pid=? AND status IN ('match','mismatch')",(pid,)):
        numeric.verify(row)
    for q in db.execute("""SELECT q.*,b.require_numeric FROM quality q JOIN tasks t ON t.id=q.tid
                           JOIN batches b ON b.id=t.bid WHERE q.pid=?""",(pid,)).fetchall():
        run=store.get_run(db,pid,q["rid"])
        check(q["digest"]==run["digest"] and q["uid"]==run["reviewer"] and run["state"]=="approved"
              and q["uid"]!=run["uid"],f"复核记录 #{q['rid']} 与原分析不匹配。")
        confirm_repeat(db,pid,run,q["uid"],q["compare_id"])
        check(numeric.proof(db,run,q["uid"],q["require_numeric"])==q["numeric_id"],"数值核对与复核记录不匹配。")
        counts["quality"]+=1
    for h in db.execute("""SELECT h.*,b.separate_signer,r.uid programmer FROM handoffs h
                           JOIN batches b ON b.id=h.bid JOIN runs r ON r.id=h.rid WHERE h.pid=?""",(pid,)).fetchall():
        q=db.execute("SELECT uid,digest FROM quality WHERE pid=? AND tid=? AND rid=?",(pid,h["tid"],h["rid"])).fetchone()
        check(q and q["digest"]==h["digest"],f"交接单 #{h['id']} 的质控关联不符。")
        check(h["issuer"]!=h["programmer"] and (not h["separate_signer"] or h["issuer"]!=q["uid"]),
              f"交接单 #{h['id']} 不满足批次的签发人独立性要求。")
        if h["sha"]:
            parcel=db.execute("SELECT content FROM parcels WHERE hid=?",(h["id"],)).fetchone()
            check(parcel and sha(parcel["content"])==h["sha"],f"交接单 #{h['id']} 的交付包完整性检查失败。")
            counts["parcels"]+=1
    return counts


def verify_database(path):
    if not isinstance(path,store.Postgres) and not Path(path).is_file():
        raise DeskError("未找到指定的本机数据库。")
    with store.connect(path) as db:
        snapshot(db)
        reports=[]
        for project in db.execute("SELECT id FROM projects ORDER BY id").fetchall():
            pid=project["id"]
            counts=inspect_project(db,pid)
            index=entries(db,pid)
            reports.append({"project_id":pid,"checked":counts,
                            "sha256":{name:sha(content) for name,content in index.items()}})
        return reports


def entries(db,pid):
    def dump(query):
        return encode([dict(r) for r in db.execute(query,(pid,))]).encode()
    files={
        "numeric_checks.json":dump("""SELECT id,tid,rid,uid,created,digest,source_sha,status,job,archive_sha
                                      FROM numeric_checks WHERE pid=? ORDER BY id"""),
        "runs.json":dump("""SELECT id,uid,created,version,tool,digest,parent,state,reviewer,reviewed,comment
                            FROM runs WHERE pid=? ORDER BY id"""),
        "files.json":dump("SELECT id,kind,sha,created,uid FROM files WHERE pid=? ORDER BY id"),
        "jobs.json":dump("""SELECT id,tid,uid,version,task_rev,shell,created,started,finished,status,rid,parent,log_id
                            FROM jobs WHERE pid=? ORDER BY id"""),
        "people.json":dump("""SELECT id,name,role,enabled FROM users WHERE id IN
              (SELECT uid FROM audit WHERE pid=?) ORDER BY id"""),
        "intake.json":dump("""SELECT id,uid,department,priority,due,tool,reference,status,rev,created FROM intake
                             WHERE pid=? ORDER BY id"""),
        "intake_links.json":dump("SELECT * FROM intake_links WHERE pid=? ORDER BY iid"),
        "batch_scopes.json":dump("SELECT * FROM batch_scopes WHERE pid=? ORDER BY eid"),
        "event_details.json":dump("""SELECT d.* FROM event_details d JOIN work_events e ON e.id=d.eid
                                     WHERE e.pid=? ORDER BY d.eid"""),
    }
    for table in ("batches","transfers","tasks","quality","queries","handoffs","citations","work_events","audit"):
        sort="rid" if table=="quality" else "id"
        files[table+".json"]=dump(f"SELECT * FROM {table} WHERE pid=? ORDER BY {sort}")
    return files


@router.get("/api/projects/{pid}/trace",dependencies=[read_view])
def trace(study: Scope,user: User,db: DB):
    require(user,*LEADS)
    pid=study["id"]
    counts=inspect_project(db,pid)
    files=entries(db,pid)
    stream=io.BytesIO()
    manifest={"project":study["code"],"time":store.now(),"version":VERSION,
              "checked":counts,"files":{k:sha(data) for k,data in files.items()}}
    with zipfile.ZipFile(stream,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json",json.dumps(manifest,ensure_ascii=False,indent=2).encode())
        for key,value in files.items():
            z.writestr(key,value)
    db.commit()
    lock_project(db,pid,user)
    content=stream.getvalue()
    store.audit(db,pid,user["id"],"导出内部追溯索引",sha(content))
    return attachment(content,"application/zip",f"StatDesk_INTERNAL_{study['code']}_trace.zip")


def main():
    parser=argparse.ArgumentParser(description="核验已恢复的独立工作区，不输出项目正文和连接信息")
    src=parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--postgres",action="store_true")
    src.add_argument("--sqlite",type=Path)
    args=parser.parse_args()
    if args.postgres and not os.getenv("STATDESK_DATABASE_URL"):
        raise SystemExit("未设置 STATDESK_DATABASE_URL")
    path=store.Postgres(os.environ["STATDESK_DATABASE_URL"]) if args.postgres else args.sqlite
    try:
        print(json.dumps(verify_database(path),indent=2))
    except DeskError as err:
        raise SystemExit(str(err)) from None


if __name__=="__main__":
    main()
