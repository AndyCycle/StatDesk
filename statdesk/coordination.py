"""Validation, revision checks and the project activity stream."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import DeskError, storage as store

Priority = Literal["urgent", "high", "normal", "low"]


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, str_max_length=3000)

    @field_validator("*", mode="before")
    @classmethod
    def check_text(cls, v):
        if isinstance(v,str) and re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]|(?:sk-|bearer\s+)[a-z0-9_-]{16,}",v,re.I):
            raise ValueError("请移除凭据和控制字符")
        return v


class Change(Form):
    rev: int = Field(ge=1)
    note: str = Field(min_length=1, max_length=1200)


def check(condition, message, status=409):
    if not condition:
        raise DeskError(message,status)


def lookup(db, table, pid, key):
    # Table names are constants in the calling modules.
    row=db.execute(f"SELECT * FROM {table} WHERE pid=? AND id=?", (pid,key)).fetchone()
    check(row,"本项目中未找到该记录。",404)
    return dict(row)


def same(row, rev):
    check(row["rev"]==rev,f"其他成员已更新此记录，当前为 v{row['rev']}。请刷新，核对变动后再提交。")


def event(db, pid, user, entity, target, label, note):
    row=db.execute("""INSERT INTO work_events(pid,uid,entity,target,label,note,created)
                  VALUES(?,?,?,?,?,?,?) RETURNING id""",(pid,user["id"],entity,target,label,note,store.now())).fetchone()
    store.audit(db,pid,user["id"],label,f"{entity} #{target}")
    return row["id"]


def history(db, pid, entity, target):
    return [dict(r) for r in db.execute("""SELECT e.id,e.created,e.label,e.note,u.name author,u.role
             FROM work_events e JOIN users u ON e.uid=u.id
             WHERE e.pid=? AND e.entity=? AND e.target=? ORDER BY e.id""",(pid,entity,target))]


def revision(db, pid):
    return db.execute("SELECT coalesce(max(id),0) AS n FROM work_events WHERE pid=?",(pid,)).fetchone()["n"]


def project_updates(db,user):
    """A change in any granted project can add or remove a cross-project action."""
    rows=db.execute("""SELECT p.id,p.code,coalesce((SELECT max(w.id) FROM work_events w WHERE w.pid=p.id),0) rev
            FROM projects p WHERE p.demo=0 AND (?='admin' OR p.id IN (SELECT pid FROM members WHERE uid=?))
            ORDER BY p.code""",(user["role"],user["id"])).fetchall()
    token=store.sha(",".join(f"{r['id']}-{r['rev']}" for r in rows).encode())
    return rows,token
