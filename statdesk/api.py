"""Local web API. No directory under the database root is served as a static asset."""
import io
import json
import os
import re
import secrets
import time
import zipfile
from collections import deque
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Body, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from . import VERSION, DeskError
from .access import COOKIE, DB, User, Study, Scope, PARTNERS, LABELS, STAFF, LEADS, REQUEST_LIMITS, require, lock_project, must_change
from . import storage as store
from .agent import CASES, TOOLS, Question, answer, test_cloud
from .analysis import analyse
from .data import MAX_UPLOAD, read_document, search, sha
from .models import Engine, model_names, local_target, team_engine
from .runtime import MODEL
from .plan import SAP_FIELDS, OUTPUTS, Plan
from .operations import attachment, import_table, sas_job
from . import sas_engine as sas
from . import jobs, reporting, trace, work
from .coordination import event
from .quality import check_submission
from .triage import engine_access

STATIC = Path(__file__).resolve().parent / "web"
LIFETIME = 8*3600


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Input):
    name: str = Field(min_length=2, max_length=40, pattern=r"^[\w.\-]+$")
    password: SecretStr = Field(min_length=10, max_length=128)


class Account(Login):
    role: Literal["lead", "analyst", "reviewer", "pm", "mw", "pv", "dm"]


class Project(Input):
    code: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{1,39}$")
    title: str = Field(min_length=1, max_length=120)


class Membership(Input):
    uid: int
    grant: bool


class Review(Input):
    action: Literal["submit", "approved", "returned"]
    comment: str = Field("", max_length=1500)
    checked: bool = False


class CloudTest(Input):
    case: Literal["ancova", "qc", "survival"]
    key: SecretStr


class ReplayExport(Input):
    confirm_data: Literal[True]


def authenticate(db, response, uid, *, secure=False,cookie=COOKIE):
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
    db.execute("INSERT INTO sessions VALUES(?,?,?)", (sha(token.encode()), uid, time.time()+LIFETIME))
    response.set_cookie(cookie,token,max_age=LIFETIME,httponly=True,samesite="strict",secure=secure)
    store.audit(db, None, uid, "登录")
    return {"ok": True}


def new_user(db, credentials, role):
    password = credentials.password.get_secret_value()
    if len(password.strip()) < 10:
        raise DeskError("口令需至少 10 个字符。")
    row = db.execute("""INSERT INTO users(name,role,password) VALUES(?,?,?)
                        ON CONFLICT DO NOTHING RETURNING id""",
                     (credentials.name, role, store.password_hash(password))).fetchone()
    if not row:
        raise DeskError("账户名已存在。", 409)
    return row["id"]


class NewSecret(Input):
    password: SecretStr = Field(min_length=10,max_length=128)


class NewPassword(NewSecret):
    current: SecretStr = Field(min_length=10,max_length=128)


def bootstrap(path,credentials):
    store.init(path)
    with store.connect(path) as db:
        store.begin(db)
        if store.configured(db):
            raise DeskError("管理员已经创建。",409)
        uid=new_user(db,credentials,"admin")
        store.audit(db,None,uid,"初始化团队管理员")


def validate_origin(origin):
    if not re.fullmatch(r"https://[a-zA-Z0-9][a-zA-Z0-9.-]*(?::[0-9]{1,5})?",origin):
        raise DeskError("团队模式必须填写独立的 HTTPS 域名和端口，不含路径或用户信息。")


def rotate(db,uid,new_password,temporary):
    password=new_password.get_secret_value()
    if len(password.strip())<10:
        raise DeskError("口令需至少 10 个字符。")
    db.execute("UPDATE users SET password=? WHERE id=?",(store.password_hash(password),uid))
    db.execute("DELETE FROM sessions WHERE uid=?",(uid,))
    if temporary:
        db.execute("INSERT INTO temporary_passwords(uid) VALUES(?) ON CONFLICT DO NOTHING",(uid,))
    else:
        db.execute("DELETE FROM temporary_passwords WHERE uid=?",(uid,))


def create_app(path,runtime=None,*,origin=None):
    if origin is not None:
        validate_origin(origin)
        if not isinstance(path,store.Postgres):
            raise DeskError("团队模式需要 PostgreSQL 数据库。")
    store.init(path)
    if origin:
        with store.connect(path) as db:
            if not store.configured(db):
                raise DeskError("请先在服务器本机初始化管理员。")
    app = FastAPI(title="StatDesk", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=jobs.worker_lifespan(path))
    app.state.path = path
    app.state.runtime = runtime
    app.state.team_mode = bool(origin)
    app.state.managed=team_engine() if origin else None
    app.state.training = None
    app.state.cookie = "__Host-statdesk" if origin else COOKIE
    app.include_router(work.router)
    app.include_router(reporting.router)
    app.include_router(trace.router)
    failures = {}

    @app.exception_handler(DeskError)
    async def show_error(_, err):
        return JSONResponse({"error": str(err)}, status_code=err.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_, err):
        # Never reflect request bodies, especially credentials.
        names = ", ".join(str(e["loc"][-1]) for e in err.errors()[:3] if e["loc"])
        return JSONResponse({"error": f"参数格式或范围有误，请检查 {names}。"}, status_code=422)

    @app.middleware("http")
    async def browser_boundary(request: Request, call_next):
        host = request.headers.get("host", "")
        if app.state.training and (request.url.path in ("/api/sas/desktop","/api/models","/api/password")
                                   or request.url.path.endswith(("/open-sas","/test-deepseek"))):
            return JSONResponse({"error":"演练仅允许隔离的本地功能。"},403)
        if origin:
            if request.url.scheme!="https" or origin!=f"https://{host}":
                return JSONResponse({"error":"请使用指定的 HTTPS 地址。"},403)
        elif not re.fullmatch(r"(127\.0\.0\.1|localhost)(:\d{1,5})?", host):
            return JSONResponse({"error": "仅限本机访问。"}, 403)
        source = request.headers.get("origin")
        if source and source != (origin or f"http://{host}"):
            return JSONResponse({"error": "拒绝跨站请求。"}, 403)
        if request.method != "GET":
            if request.headers.get("x-statdesk") != "1":
                return JSONResponse({"error": "请求来源无效。"}, 403)
            limit = MAX_UPLOAD if request.url.path.endswith(("/files","/transfers")) else 256*1024
            size = request.headers.get("content-length", "")
            if not size.isdigit() or int(size) > limit or request.headers.get("transfer-encoding"):
                return JSONResponse({"error": "文件上限 16 MB，普通请求上限 256 KB。"}, 413)
        response = await call_next(request)
        response.headers.update({
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                                       "img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; "
                                       "form-action 'self'; base-uri 'none'; connect-src 'self'",
        })
        return response

    @app.get("/api/health")
    def health():
        if origin:
            path.check_owner()
        return {"application":"StatDesk","version":VERSION,"training":bool(app.state.training)}

    @app.get("/api/state")
    def state(request: Request, db: DB):
        user = store.get_user(db,request.cookies.get(app.state.cookie))
        flags={"version":VERSION,"team":app.state.team_mode,"training":app.state.training}
        if not user:
            return {"user":None,**flags}
        if must_change(db,user):
            return {"user":user,"change_password":True,"projects":[],**flags}
        projects = db.execute("""SELECT id,code,title,demo FROM projects WHERE (demo=1 AND ?=1) OR
                                 (demo=0 AND (?='admin' OR id IN (SELECT pid FROM members WHERE uid=?))) ORDER BY id DESC""",
                              (int(not origin and not app.state.training and user["role"] not in PARTNERS),user["role"],user["id"]))
        return {"user": user, **flags, "projects": [dict(p) for p in projects],
                "sas":sas.status() if user["role"] not in PARTNERS else {}, "outputs":OUTPUTS,"roles":LABELS,
                "bundled": MODEL if runtime and runtime.available else None,
                "managed":app.state.managed.model if app.state.managed else None,
                "tools": TOOLS, "request_limits":REQUEST_LIMITS, "sections": SAP_FIELDS, "cases": {} if origin else CASES,
                "lan":os.getenv("STATDESK_LAN_URL","").startswith("https://") if origin else bool(os.getenv("STATDESK_LAN_URL"))}

    @app.post("/api/setup")
    def setup(credentials: Login, db: DB, response: Response):
        if origin:
            raise DeskError("共享服务不开放管理员注册。",403)
        store.begin(db)
        if store.configured(db):
            raise DeskError("管理员已经创建，请使用账户登录。", 409)
        uid = new_user(db, credentials, "admin")
        store.audit(db, None, uid, "启用本机工作区")
        return authenticate(db, response, uid)

    @app.post("/api/login")
    def login(credentials: Login, response: Response, db: DB):
        t = time.monotonic()
        name=credentials.name.lower()
        attempts=failures.get(name)
        if attempts and len(attempts)==attempts.maxlen and t-attempts[0]<60:
            raise DeskError("短时间内失败次数过多，请一分钟后再试。", 429)
        row = db.execute("SELECT * FROM users WHERE lower(name)=lower(?) AND enabled=1", (credentials.name,)).fetchone()
        if not store.correct_password(row, credentials.password.get_secret_value()):
            if len(failures)>2048:
                failures.pop(next(iter(failures)))
            failures.setdefault(name,deque(maxlen=8)).append(t)
            raise DeskError("账户名或口令不正确，或账户已停用。", 401)
        failures.pop(name,None)
        store.begin(db)
        if not db.execute("SELECT id FROM users WHERE id=? AND password=? AND enabled=1",
                          (row["id"],row["password"])).fetchone():
            raise DeskError("账户已变更，请重新登录。",401)
        return authenticate(db,response,row["id"],secure=bool(origin),cookie=app.state.cookie)

    @app.post("/api/logout")
    def logout(request: Request, response: Response, db: DB, user: User):
        db.execute("DELETE FROM sessions WHERE hash=?", (sha(request.cookies.get(app.state.cookie, "").encode()),))
        response.delete_cookie(app.state.cookie,secure=bool(origin),httponly=True,samesite="strict")
        store.audit(db, None, user["id"], "退出登录")
        return {"ok": True}

    @app.get("/api/accounts")
    def accounts(user: User, db: DB):
        require(user, "admin")
        return [dict(r) for r in db.execute("SELECT id, name, role, enabled FROM users WHERE role!='demo' ORDER BY id")]

    @app.post("/api/accounts")
    def add_account(account: Account, db: DB, user: User):
        require(user, "admin")
        uid = new_user(db, account, account.role)
        if origin:
            db.execute("INSERT INTO temporary_passwords(uid) VALUES(?)",(uid,))
        store.audit(db, None, user["id"], "创建成员", f"{account.name} · {account.role}")
        return {"id": uid}

    @app.post("/api/password")
    def password(body: NewPassword,db: DB,user: User,response: Response):
        require(user,*STAFF,*PARTNERS)
        store.begin(db)
        row=db.execute("SELECT password FROM users WHERE id=? AND enabled=1",(user["id"],)).fetchone()
        if not store.correct_password(row,body.current.get_secret_value()):
            raise DeskError("原口令不正确。",403)
        if body.current==body.password:
            raise DeskError("请使用新的口令。",422)
        rotate(db,user["id"],body.password,False)
        store.audit(db,None,user["id"],"修改口令，撤销旧会话")
        return authenticate(db,response,user["id"],secure=bool(origin),cookie=app.state.cookie)

    @app.post("/api/accounts/{uid}/reset")
    def reset(uid: int,body: NewSecret,db: DB,user: User):
        require(user,"admin")
        store.begin(db)
        if not db.execute("SELECT id FROM users WHERE id=? AND role NOT IN ('demo','admin')",(uid,)).fetchone():
            raise DeskError("请选择普通账户。")
        rotate(db,uid,body.password,True)
        jobs.revoke(db,user,uid)
        store.audit(db,None,user["id"],"重置临时口令，撤销旧会话",f"#{uid}")
        return {"ok":True}

    @app.post("/api/accounts/{uid}/enabled")
    def enable_account(uid: int, enabled: bool, db: DB, user: User):
        require(user, "admin")
        store.begin(db)
        if not db.execute("UPDATE users SET enabled=? WHERE id=? AND role NOT IN ('admin','demo')",
                          (int(enabled),uid)).rowcount:
            raise DeskError("请选择普通成员。")
        db.execute("DELETE FROM sessions WHERE uid=?", (uid,))
        if not enabled:
            jobs.revoke(db,user,uid)
        for row in db.execute("SELECT pid FROM members WHERE uid=?",(uid,)).fetchall():
            event(db,row["pid"],user,"member",uid,"启用成员" if enabled else "停用成员",f"#{uid}")
        store.audit(db, None, user["id"], "启用成员" if enabled else "停用成员", f"#{uid}")
        return {"ok": True}

    @app.post("/api/projects")
    def create_project(body: Project, db: DB, user: User):
        require(user, "admin", "analyst", "lead")
        if not body.title.strip():
            raise DeskError("请填写项目名称。")
        row = db.execute("INSERT INTO projects(code,title) VALUES(?,?) ON CONFLICT DO NOTHING RETURNING id",
                         (body.code.upper(), body.title.strip())).fetchone()
        if not row:
            raise DeskError("项目编号重复。", 409)
        pid = row["id"]
        db.execute("INSERT INTO members VALUES(?,?)", (pid, user["id"]))
        store.audit(db, pid, user["id"], "创建项目", body.code.upper())
        return {"id": pid}

    @app.post("/api/projects/{pid}/members")
    def membership(study: Study, change: Membership, db: DB, user: User):
        require(user, "admin")
        lock_project(db,study["id"],user)
        row = db.execute("SELECT * FROM users WHERE id=? AND role NOT IN ('admin','demo')", (change.uid,)).fetchone()
        if not row or study["demo"]:
            raise DeskError("仅可为正式项目分配普通成员。")
        if change.grant:
            db.execute("INSERT INTO members VALUES(?,?) ON CONFLICT DO NOTHING", (study["id"], change.uid))
        else:
            db.execute("DELETE FROM members WHERE pid=? AND uid=?", (study["id"], change.uid))
            jobs.revoke(db,user,change.uid,study["id"])
        event(db,study["id"],user,"member",change.uid,"授予项目权限" if change.grant else "移除项目权限",row["name"])
        return {"ok": True}

    @app.get("/api/projects/{pid}")
    def overview(study: Scope, db: DB, user: User):
        pid = study["id"]
        if user["role"] in PARTNERS:
            return {"project":study,"files":[],"runs":[],"members":[]}
        files = [dict(row) for row in db.execute("""SELECT id,kind,name,sha,created,info FROM files
                                                    WHERE pid=? ORDER BY id""", (pid,))]
        for file in files:
            file["info"] = json.loads(file["info"])
        records = db.execute("""SELECT r.id, r.uid, r.title, r.tool, r.state, r.created, r.parent, r.digest, u.name author,
                                       j.tid task_id, (j.tid IS NOT NULL AND (t.rid IS NULL OR t.rid<>r.id)) historical
                                FROM runs r JOIN users u ON r.uid=u.id LEFT JOIN jobs j ON j.rid=r.id
                                LEFT JOIN tasks t ON t.id=j.tid WHERE r.pid=? ORDER BY r.id DESC""", (pid,))
        members = [row["uid"] for row in db.execute("SELECT uid FROM members WHERE pid=?", (pid,))] if user["role"]=="admin" else []
        return {"project": study, "files": files, "runs": [dict(row) for row in records], "members": members}


    @app.post("/api/projects/{pid}/files", status_code=201)
    def upload(name: str, kind: Literal["doc", "table"], study: Study, user: User, db: DB,
               body: Annotated[bytes, Body(media_type="application/octet-stream")]):
        require(user, "admin", "lead", "analyst")
        if study["demo"]:
            raise DeskError("演示项目仅使用内置数据，请创建新项目再导入。")
        if not re.fullmatch(r"[^\\/\x00-\x1f]{1,160}", name):
            raise DeskError("请检查文件名。")
        if kind == "table":
            fid=import_table(db,study,user,name,body)
        else:
            content=read_document(name,body)
            lock_project(db,study["id"],user)
            fid=store.add_file(db,study["id"],user["id"],kind,name,sha(body),content,{"chunks":len(content)})
        return {"id": fid}

    @app.get("/api/projects/{pid}/files/{fid}/sas")
    def dictionary_archive(study: Study, fid: int, db: DB, user: User):
        archive = store.get_archive(db,study["id"],fid,imported=True)
        store.audit(db,study["id"],user["id"],"导出 SAS 字典存档",f"#{fid}")
        return attachment(archive,"application/zip",f"{study['code']}_dictionary_{fid}.zip")

    @app.get("/api/projects/{pid}/files/{fid}")
    def preview(study: Study, fid: int, db: DB, user: User, offset: int = 0):
        pid = study["id"]
        file = db.execute("SELECT kind,content FROM files WHERE pid=? AND id=?", (pid, fid)).fetchone()
        if not file or offset < 0:
            raise DeskError("文件或页码不存在。", 404)
        data = json.loads(file["content"])
        values = data["rows"] if file["kind"] == "table" else data
        store.audit(db, pid, user["id"], "查看文件", f"#{fid} · {offset+1}")
        return {"items": values[offset:offset+30], "total": len(values)}

    @app.get("/api/projects/{pid}/search")
    def retrieve(study: Study, q: str, db: DB):
        docs = db.execute("SELECT * FROM files WHERE pid=? AND kind='doc' ORDER BY id DESC", (study["id"],))
        return search(docs, q.strip(), limit=10) if q.strip() else []

    @app.post("/api/models")
    def models(engine: Engine, user: User):
        require(user,*STAFF,"demo")
        if engine.provider=="managed":
            return {"models":[engine_access(engine,user,app.state).model]}
        engine=engine_access(engine,user,app.state)
        if engine.provider == "intranet":
            require(user,*STAFF)
        return {"models": model_names(local_target(engine, runtime))}

    @app.post("/api/projects/{pid}/test-deepseek")
    def check_cloud(study: Study, body: CloudTest, user: User, db: DB):
        require(user, "demo", "admin")
        if not study["demo"]:
            raise DeskError("仅在演示项目中开放固定模拟题。", 403)
        result = test_cloud(body.key.get_secret_value().strip(), body.case)
        store.audit(db, study["id"], user["id"], "DeepSeek 模拟题测试", f"{body.case} · {result['matched']}")
        return result

    @app.post("/api/projects/{pid}/ask")
    def ask(study: Study, question: Question, user: User, db: DB):
        pid = study["id"]
        if app.state.training and question.engine.provider not in ("bundled","offline"):
            raise DeskError("演练仅开放内置本机模型和离线规则。",403)
        question.engine=engine_access(question.engine,user,app.state)
        if question.engine.provider == "intranet":
            require(user,*STAFF)
        columns = []
        if question.dataset_id:
            file = store.get_file(db, pid, question.dataset_id, "table")
            columns = [col["name"] for col in json.loads(file["info"])["fields"]]
        docs = db.execute("SELECT * FROM files WHERE pid=? AND kind='doc' ORDER BY id DESC", (pid,))
        sources = search(docs, question.question) if question.include_docs or question.engine.provider == "offline" else []
        if re.match(r"^(查找|检索|查阅)",question.question):
            if not question.include_docs and question.engine.provider!="offline":
                sources = search(docs,question.question)
            result = {"model":"本地资料检索","tool":"answer","fields":{},"sources":sources,
                      "answer":"找到以下项目原文，请展开核对文件版本和上下文。" if sources else "未找到原文，请核对资料版本或缩短关键词。"}
        else:
            db.commit()
            result = answer(question, columns, sources, runtime)
            lock_project(db,pid,user)
        store.audit(db, pid, user["id"], "助手提议", f"{question.engine.provider} · {result['tool']} · {len(result['sources'])} 个片段")
        return result

    @app.post("/api/projects/{pid}/runs", status_code=201)
    def execute(study: Study, plan: Plan, db: DB, user: User, parent: int | None = None):
        require(user, "admin", "analyst", "lead", "demo")
        pid = study["id"]
        if parent is not None:
            store.get_run(db, pid, parent)
        data, inputs = store.inputs_for(db, pid, plan)
        with sas_job(db,pid,user):
            result,archive = analyse(plan,data,inputs,study,user["name"],training=bool(app.state.training))
        rid = store.save_run(db,pid,user["id"],plan,inputs,result,parent,archive)
        return store.get_run(db, pid, rid)

    @app.post("/api/projects/{pid}/runs/{rid}/reproduce", status_code=201)
    def reproduce(study: Study, rid: int, db: DB, user: User):
        require(user,*STAFF,"demo")
        pid = study["id"]
        original = store.get_run(db,pid,rid)
        plan = Plan(**original["plan"])
        data,inputs = store.inputs_for(db,pid,plan)
        if inputs != original["inputs"] or original["version"] != VERSION:
            raise DeskError("数据快照或程序版本已变动，原记录无法按原条件复算。",409)
        reference = original["digest"],store.get_archive(db,pid,rid)
        with sas_job(db,pid,user):
            result,archive = analyse(plan,data,inputs,study,user["name"],reference=reference,training=bool(app.state.training))
        new_id = store.save_run(db,pid,user["id"],plan,inputs,result,rid,archive)
        store.audit(db,pid,user["id"],"SAS 复算一致",f"#{rid} → #{new_id} · PROC COMPARE")
        return store.get_run(db,pid,new_id)

    @app.get("/api/projects/{pid}/runs/{rid}")
    def view_run(study: Study, rid: int, db: DB):
        item=store.get_run(db,study["id"],rid)
        if control:=jobs.control(db,study["id"],rid):
            item["control"]=control
        return item

    @app.post("/api/projects/{pid}/runs/{rid}/review")
    def review(study: Study, rid: int, body: Review, db: DB, user: User):
        pid = study["id"]
        lock_project(db,pid,user)
        if jobs.control(db,pid,rid):
            raise DeskError("请从交付任务提交或独立复核受控输出。",409)
        item = store.get_run(db, pid, rid)
        if body.action == "submit":
            if item["uid"] != user["id"] or user["role"] not in {"admin", "lead", "analyst"}:
                raise DeskError("仅正式账户可提交自己的分析。", 403)
            if item["state"] != "draft":
                raise DeskError("只可提交草稿。", 409)
            check_submission(item)
            store.get_archive(db,pid,rid)
            db.execute("UPDATE runs SET state='pending' WHERE id=?", (rid,))
        else:
            require(user, "admin", "reviewer")
            if user["id"] == item["uid"]:
                raise DeskError("请由独立复核人检查，不能复核自己的分析。", 403)
            if item["state"] != "pending":
                raise DeskError("该记录当前不在待复核状态。", 409)
            if not body.comment.strip():
                raise DeskError("请填写复核依据或退回原因。")
            if body.action == "approved":
                if not body.checked:
                    raise DeskError("请确认已核对方案、输入、SAS 程序与日志、统计结果及独立质控记录。")
                store.get_archive(db,pid,rid)
                store.audit(db,pid,user["id"],"确认复核清单",f"#{rid} · 方案、输入、程序、日志、输出及独立质控记录")
            db.execute("UPDATE runs SET state=?,reviewer=?,reviewed=?,comment=? WHERE id=?",
                       (body.action, user["id"], store.now(), body.comment.strip(), rid))
        label = {"submit": "提交复核", "approved": "复核通过", "returned": "退回修改"}[body.action]
        store.audit(db, pid, user["id"], label, f"#{rid} · {item['digest'][:12]}")
        return store.get_run(db, pid, rid)

    @app.get("/api/projects/{pid}/runs/{rid}/export/{kind}")
    def export(study: Study, rid: int, kind: Literal["xlsx","docx","rtf","json","zip","sas","log","html","png"], db: DB, user: User):
        from .exports import export_record
        item = store.get_run(db, study["id"], rid)
        if not study["demo"] and kind in ("docx","xlsx","rtf") and user["role"] not in LEADS and item["uid"]!=user["id"]:
            controlled=jobs.control(db,study["id"],rid)
            if item["state"]=="draft" or (controlled and (not controlled["current"] or controlled["reviewer"]!=user["id"])):
                raise DeskError("草稿或历史版本仅开放给主程与负责人。受控交付请从交付中心下载。",403)
        archive = store.get_archive(db,study["id"],rid)
        if kind=="png":
            if not item["result"].get("figure"):
                raise DeskError("此作业没有单独的图形。",404)
            with zipfile.ZipFile(io.BytesIO(archive)) as files:
                png=files.read("figure.png")
            store.audit(db,study["id"],user["id"],"查看 SAS 图形",f"#{rid} · figure.png")
            return Response(png,media_type="image/png")
        if kind == "zip":
            content,mime = archive,"application/zip"
        elif kind in {"sas","log","html"}:
            with zipfile.ZipFile(io.BytesIO(archive)) as files:
                content = files.read("tfl.html" if kind=="html" else "analysis."+kind)
            mime = "application/octet-stream" if kind=="html" else "text/plain"
        else:
            png=None
            if kind in {"docx","rtf"} and item["result"].get("figure"):
                with zipfile.ZipFile(io.BytesIO(archive)) as files:
                    png=files.read("figure.png")
            content,mime = export_record(item,kind,png)
        filename = f"StatDesk_INTERNAL_{study['code']}_{item['result']['sas']['output_id']}_{rid}.{kind}"
        store.audit(db, study["id"], user["id"], "导出结果", f"#{rid} · {kind} · {item['state']}")
        return attachment(content,mime,filename)

    @app.post("/api/projects/{pid}/runs/{rid}/replay-package")
    def replay_package(study: Study, rid: int, body: ReplayExport, db: DB, user: User):
        from .replay import package
        require(user,"admin","lead","analyst","demo")
        item = store.get_run(db,study["id"],rid)
        content = package(db,item)
        store.audit(db,study["id"],user["id"],"导出含输入数据的复算包",f"#{rid} · {sha(content)}")
        return attachment(content,"application/zip",f"{study['code']}_{rid}_WITH_DATA.zip")

    @app.get("/api/projects/{pid}/failures/{job}")
    def failed_log(study: Study, job: str, db: DB, user: User):
        row = db.execute("SELECT log FROM sas_failures WHERE job=? AND pid=?",(job,study["id"])).fetchone()
        if not row:
            raise DeskError("未找到该作业。",404)
        store.audit(db,study["id"],user["id"],"查看阻断日志",job)
        return attachment(row["log"],"text/plain",f"SAS_{job}.log")

    @app.post("/api/projects/{pid}/sas/check")
    def check_sas(study: Study, db: DB, user: User):
        with sas_job(db,study["id"],user):
            meta = sas.health_check()
        store.audit(db,study["id"],user["id"],"SAS 连接验证",f"{meta['version']} · {meta['job']}")
        return meta

    @app.post("/api/sas/desktop")
    def desktop(user: User):
        require(user,*STAFF,"demo")
        if isinstance(path,store.Postgres):
            raise DeskError("中心部署禁用桌面会话。",403)
        return sas.bridge_action()

    @app.post("/api/projects/{pid}/runs/{rid}/open-sas")
    def view_program(study: Study, rid: int, db: DB, user: User):
        if isinstance(path,store.Postgres):
            raise DeskError("中心部署禁用桌面会话。",403)
        item = store.get_run(db,study["id"],rid)
        archive = store.get_archive(db,study["id"],rid)
        folder = Path(path).parent/"programs"/str(study["id"])
        folder.mkdir(parents=True,exist_ok=True)
        program = folder/f"analysis_{rid}_{item['result']['sas']['job']}.sas"
        with zipfile.ZipFile(io.BytesIO(archive)) as files:
            program.write_bytes(files.read("analysis.sas"))
        info = sas.bridge_action(program)
        store.audit(db,study["id"],user["id"],"在 SAS 查看程序",f"#{rid} · 编辑器")
        return info

    @app.get("/api/projects/{pid}/audit")
    def audit(study: Study, db: DB, user: User, before: int = 0):
        rows = db.execute("""SELECT a.*,u.name FROM audit a JOIN users u ON a.uid=u.id
                        WHERE (a.pid=? OR (a.pid IS NULL AND ?='admin')) AND (?=0 OR a.id<?)
                        ORDER BY a.id DESC LIMIT 100""", (study["id"], user["role"], before, before))
        return [dict(row) for row in rows]

    @app.post("/api/shutdown")
    def shutdown(user: User, db: DB):
        if origin:
            raise DeskError("共享服务请由服务器管理员维护。",403)
        if not app.state.training:
            require(user, "demo", "admin")
        if not hasattr(app.state, "shutdown"):
            raise DeskError("请通过服务启动窗口退出。")
        store.audit(db, None, user["id"], "关闭本机服务")
        db.execute("DELETE FROM sessions")
        app.state.shutdown()
        return {"ok": True}

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="assets")
    return app
