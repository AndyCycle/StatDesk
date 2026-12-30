"""FastAPI dependencies shared by the statistical workspace and the partner portal."""
from typing import Annotated

from fastapi import Depends, Request

from . import DeskError, storage as store
from .database import snapshot

COOKIE = "statdesk_v2_session"
PARTNERS = frozenset(("pm", "mw", "pv", "dm"))
REQUEST_LIMITS = {"dm":"qc","pv":"ae"}
LEADS = ("admin", "lead")
STAFF = (*LEADS, "analyst", "reviewer")
LABELS = {"admin":"管理员","lead":"统计负责人","analyst":"统计分析员","reviewer":"独立复核员",
          "pm":"项目管理","dm":"数据管理","pv":"安全性","mw":"医学写作","demo":"演示用户"}


def current_db(request: Request):
    with store.connect(request.app.state.path) as db:
        yield db


DB = Annotated[object, Depends(current_db, scope="function")]


def start_view(db: DB):
    snapshot(db)


# Route dependencies run before account and project lookup on the same connection.
read_view = Depends(start_view, scope="function")


def current_user(request: Request, db: DB):
    user = store.get_user(db,request.cookies.get(request.app.state.cookie))
    if not user:
        raise DeskError("登录已到期，请重新登录。", 401)
    expected=request.headers.get("x-statdesk-user")
    if expected is not None and expected!=str(user["id"]):
        raise DeskError("浏览器中的活动账户已更换，请刷新后核对身份。",401)
    if request.url.path not in ("/api/password","/api/logout") and must_change(db,user):
        raise DeskError("请先修改临时口令。",403)
    return user


def must_change(db,user):
    return bool(db.execute("SELECT uid FROM temporary_passwords WHERE uid=?",(user["id"],)).fetchone())


User = Annotated[dict, Depends(current_user, scope="function")]


def require(user, *roles):
    if user["role"] not in roles:
        raise DeskError("当前角色无权执行该操作。", 403)


def scope(pid: int, db: DB, user: User,request: Request):
    proj = store.project_for(db, user, pid)
    if proj["demo"] and (user["role"] in PARTNERS or request.app.state.team_mode):
        raise DeskError("协作账户仅可访问已授权项目。",403)
    return proj


Scope = Annotated[dict, Depends(scope)]


def workspace(study: Scope, user: User):
    require(user,*STAFF,"demo")
    return study


Study = Annotated[dict, Depends(workspace)]


def member(db,pid,uid,*roles):
    row=db.execute("""SELECT id,name,role FROM users WHERE id=? AND enabled=1
                    AND (role='admin' OR id IN (SELECT uid FROM members WHERE pid=?))""",
                   (uid,pid)).fetchone()
    if not row or (roles and row["role"] not in roles):
        raise DeskError("成员已停用、未获本项目授权或岗位不符，请刷新后核对。",403)
    return dict(row)


def lock_project(db, pid, user):
    store.begin(db,pid)
    if user["role"]=="demo":
        if store.configured(db):
            raise DeskError("演示会话已结束。",401)
        store.project_for(db,user,pid)
    elif store.project_for(db,user,pid)["demo"]:
        if not db.execute("SELECT 1 FROM users WHERE id=? AND enabled=1",(user["id"],)).fetchone():
            raise DeskError("账户已停用。",403)
    else:
        member(db,pid,user["id"],user["role"])


def collaboration(study: Scope):
    if study["demo"]:
        raise DeskError("内置演示只开放统计工具，请新建项目或进入独立团队演练。",403)
    return study["id"]


ProjectId = Annotated[int, Depends(collaboration)]
