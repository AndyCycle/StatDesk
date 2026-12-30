"""Role-scoped project activity. Free-text event notes stay in protected detail views."""
from fastapi import APIRouter, Query
from pydantic import Field

from .access import DB, User, ProjectId, STAFF, read_view, lock_project
from .coordination import Form, check, revision
from .planning import TASK_RECIPIENTS

router=APIRouter()


def scope(pid,user):
    base="FROM work_events e LEFT JOIN event_details d ON d.eid=e.id WHERE e.pid=?"
    if user["role"] in STAFF:
        return base,(pid,)
    # Query contents and handoff ownership follow the current grants, also for older events.
    uid=user["id"]
    if user["role"]=="pm":
        return base+""" AND (e.entity IN ('request','task','batch','handoff','member')
                OR (e.entity='query' AND e.target IN (SELECT id FROM queries WHERE pid=? AND target=?)))""",(pid,pid,uid)
    return base+f""" AND (
          (e.entity='request' AND e.target IN (SELECT id FROM intake WHERE pid=? AND uid=?))
       OR (e.entity='task' AND e.target IN (SELECT id FROM ({TASK_RECIPIENTS}) t WHERE pid=? AND applicant=?))
       OR (e.entity='handoff' AND e.target IN (SELECT id FROM handoffs WHERE pid=? AND uid=?))
       OR (e.entity='query' AND e.target IN (SELECT id FROM queries WHERE pid=? AND target=?))
       OR (e.entity='batch' AND d.transfer_id IN (SELECT id FROM transfers WHERE pid=? AND uid=?)))""",(pid,)+(pid,uid)*5


def cursor(db,pid,user):
    row=db.execute("SELECT through_id FROM activity_reads WHERE pid=? AND uid=?",(pid,user["id"])).fetchone()
    return row["through_id"] if row else 0


def summary(db,pid,user):
    read=cursor(db,pid,user)
    where,params=scope(pid,user)
    count=db.execute("SELECT count(*) AS n "+where+" AND e.id>?",(*params,read)).fetchone()["n"]
    return {"read":read,"unread":count}


@router.get("/activity",dependencies=[read_view])
def activity(project:ProjectId,db:DB,user:User,before:int|None=Query(None,gt=0,le=2147483647),
             limit:int=Query(30,ge=1,le=100)):
    where,params=scope(project,user)
    if before:
        where+=" AND e.id<?"
        params=(*params,before)
    columns="""SELECT e.id,e.created,e.entity,e.target,e.label,d.transfer_id,
                      d.old_due,d.new_due,d.old_priority,d.new_priority,
                      (SELECT role FROM users WHERE id=e.uid) AS role"""
    if user["role"] in (*STAFF,"pm"):
        columns+=", (SELECT name FROM users WHERE id=e.uid) AS author"
    items=[]
    for row in db.execute(columns+" "+where+" ORDER BY e.id DESC LIMIT ?",(*params,limit+1)):
        item=dict(row)
        transfer=item.pop("transfer_id")
        if transfer:
            item.update(entity="transfer",target=transfer)
        schedule={k:item.pop(k) for k in ("old_due","new_due","old_priority","new_priority")}
        if schedule["new_due"]:
            item["schedule"]=schedule
        items.append(item)
    return {**summary(db,project,user),"revision":revision(db,project),"items":items[:limit],
            "next":items[limit-1]["id"] if len(items)>limit else None}


class Seen(Form):
    through:int=Field(gt=0,le=2147483647)


@router.post("/activity/read")
def mark_read(project:ProjectId,body:Seen,db:DB,user:User):
    lock_project(db,project,user)
    where,params=scope(project,user)
    check(db.execute("SELECT e.id "+where+" AND e.id=?",(*params,body.through)).fetchone(),
          "这条动态不在当前可见范围，请刷新。",403)
    db.execute("""INSERT INTO activity_reads(pid,uid,through_id) VALUES(?,?,?)
            ON CONFLICT(pid,uid) DO UPDATE SET through_id=excluded.through_id
            WHERE activity_reads.through_id<excluded.through_id""",(project,user["id"],body.through))
    return summary(db,project,user)
