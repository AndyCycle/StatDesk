"""Compare explicitly confirmed batch contents with active tasks, independently of NLP."""
import json

from .coordination import check

BASIS=("source","shell","cutoff")
PROBLEMS={"missing":"缺少输出","extra":"清单外输出","mismatch":"需求或方法不符","recipient":"接收人变更",
          "supplement":"确认后收到补充资料"}


def latest(db,pid,bid=None):
    param=(pid,) if bid is None else (pid,bid)
    where="pid=?" if bid is None else "pid=? AND bid=?"
    return {row["bid"]:row for row in db.execute(f"""SELECT * FROM batch_scopes WHERE eid IN
               (SELECT max(eid) FROM batch_scopes WHERE {where} GROUP BY bid)""",param)}


def supplements(db,pid):
    # Both confirmation and replies are serialized under the project lock. Assignment also
    # bumps the request revision but does not change what the applicant requested.
    return {r["target"]:r["reply"] for r in db.execute("""SELECT target,max(id) reply FROM work_events
            WHERE pid=? AND entity='request' AND label='补充资料' GROUP BY target""",(pid,))}


def compare(record,batch,tasks,replies):
    # A creation-time requirement has no approved output list until a lead records one.
    if record["items"] is None:
        return {"event":record["eid"],"pending":True,"items":[],"differences":[],"basis_changed":False}
    expected=json.loads(record["items"])
    planned={t["output"]:t for t in tasks if t["bid"]==batch["id"] and t["status"]!="withdrawn"}
    differences=[]
    for item in expected:
        task=planned.pop(item["output"],None)
        if not task:
            issue="missing"
        elif (task["iid"],task["tool"])!=(item["iid"],item["tool"]):
            issue="mismatch"
        elif task["applicant"]!=item["recipient"]:
            issue="recipient"
        elif replies.get(item["iid"],0)>record["eid"]:
            issue="supplement"
        else:
            continue
        differences.append({"output":item["output"],"issue":issue})
    differences.extend({"output":key,"issue":"extra"} for key in sorted(planned))
    return {"event":record["eid"],"pending":False,"items":expected,"differences":differences,
            "basis_changed":any(batch[k]!=record[k] for k in BASIS)}


def issues(report):
    if not report:
        return []
    if report["pending"]:
        return ["尚未确认交付范围清单"]
    return (["批次依据已变更"] if report["basis_changed"] else [])+[
        f"{d['output']} {PROBLEMS[d['issue']]}" for d in report["differences"]]


def require_match(db,pid,batch,tasks):
    row=latest(db,pid,batch["id"]).get(batch["id"])
    if row:
        problems=issues(compare(row,batch,tasks,supplements(db,pid)))
        check(not problems,"请先核对交付范围清单。"+"、".join(problems[:5]))
