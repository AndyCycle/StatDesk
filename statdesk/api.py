"""Local web API. No directory under the database root is served as a static asset."""
import io
import json
import os
import re
import secrets
import sqlite3
import time
import zipfile
from collections import deque
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import Body, Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from . import VERSION, DeskError
from . import storage as store
from .agent import CASES, TOOLS, Question, answer, test_cloud
from .analysis import analyse
from .data import MAX_UPLOAD, read_table, read_document, search, sha
from .models import Engine, model_names, local_target
from .runtime import MODEL
from .plan import SAP_FIELDS, OUTPUTS, Plan
from .profiles import profiles
from . import sas_engine as sas

STATIC = Path(__file__).resolve().parent / "web"
COOKIE = "statdesk_session"
LIFETIME = 8*3600


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Input):
    name: str = Field(min_length=2, max_length=40, pattern=r"^[\w.\-]+$")
    password: SecretStr = Field(min_length=10, max_length=128)


class Account(Login):
    role: Literal["analyst", "reviewer"]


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


def current_db(request: Request):
    with store.connect(request.app.state.path) as db:
        yield db


DB = Annotated[sqlite3.Connection, Depends(current_db, scope="function")]


def current_user(request: Request, db: DB):
    user = store.get_user(db, request.cookies.get(COOKIE))
    if not user:
        raise DeskError("登录已到期，请重新登录。", 401)
    return user


User = Annotated[dict, Depends(current_user, scope="function")]


def require(user, *roles):
    if user["role"] not in roles:
        raise DeskError("当前角色无权执行该操作。", 403)


def project(pid: int, db: DB, user: User):
    return store.project_for(db, user, pid)


Study = Annotated[dict, Depends(project, scope="function")]


def authenticate(db, response, uid):
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
    db.execute("INSERT INTO sessions VALUES(?,?,?)", (sha(token.encode()), uid, time.time()+LIFETIME))
    response.set_cookie(COOKIE, token, max_age=LIFETIME, httponly=True, samesite="strict")
    store.audit(db, None, uid, "登录")
    return {"ok": True}


def new_user(db, credentials, role):
    password = credentials.password.get_secret_value()
    if len(password.strip()) < 10:
        raise DeskError("口令需至少 10 个字符。")
    try:
        return db.execute("INSERT INTO users(name,role,password) VALUES(?,?,?)",
                          (credentials.name, role, store.password_hash(password))).lastrowid
    except sqlite3.IntegrityError:
        raise DeskError("账户名已存在。", 409) from None


@contextmanager
def sas_job(db, pid, user):
    """Do not hold a SQLite write transaction while the SAS process runs."""
    try:
        yield
    except sas.SASFailure as exc:
        db.execute("INSERT INTO sas_failures VALUES(?,?,?)",(exc.job,pid,exc.log))
        store.audit(db,pid,user["id"],"SAS 阻断",f"{exc.job} · {exc}")
        db.commit()
        raise
    db.execute("BEGIN IMMEDIATE")
    if not db.execute("SELECT 1 FROM users WHERE id=? AND enabled=1",(user["id"],)).fetchone():
        raise DeskError("账户已停用。",403)
    store.project_for(db,user,pid)


def attachment(content, mime, filename):
    return Response(content, media_type=mime, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})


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


def create_app(path, runtime=None):
    store.init(path)
    app = FastAPI(title="StatDesk", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.path = path
    failures = deque(maxlen=8)

    @app.exception_handler(DeskError)
    async def show_error(_, err):
        return JSONResponse({"error": str(err)}, status_code=err.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_, err):
        # Never reflect request bodies, especially credentials.
        names = ", ".join(str(e["loc"][-1]) for e in err.errors()[:3] if e["loc"])
        return JSONResponse({"error": f"参数格式或范围有误，请检查 {names}。"}, status_code=422)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        host = request.headers.get("host", "")
        if not re.fullmatch(r"(127\.0\.0\.1|localhost)(:\d{1,5})?", host):
            return JSONResponse({"error": "仅限本机访问。"}, 403)
        origin = request.headers.get("origin")
        if origin and origin != f"http://{host}":
            return JSONResponse({"error": "拒绝跨站请求。"}, 403)
        if request.method != "GET":
            if request.headers.get("x-statdesk") != "1":
                return JSONResponse({"error": "请求来源无效。"}, 403)
            limit = MAX_UPLOAD if request.url.path.endswith("/files") else 256*1024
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
        return {"application": "StatDesk", "version": VERSION}

    @app.get("/api/state")
    def state(request: Request, db: DB):
        user = store.get_user(db, request.cookies.get(COOKIE))
        if not user:
            return {"user": None, "version": VERSION}
        projects = db.execute("""SELECT id,code,title,demo FROM projects WHERE demo=1 OR ?='admin'
                                 OR id IN (SELECT pid FROM members WHERE uid=?) ORDER BY id DESC""", (user["role"], user["id"]))
        return {"user": user, "version": VERSION, "projects": [dict(p) for p in projects],
                "sas":sas.status(), "outputs":OUTPUTS,
                "bundled": MODEL if runtime and runtime.available else None,
                "tools": TOOLS, "sections": SAP_FIELDS, "cases": CASES, "lan": bool(os.getenv("STATDESK_LAN_URL"))}

    @app.post("/api/setup")
    def setup(credentials: Login, db: DB, response: Response):
        db.execute("BEGIN IMMEDIATE")
        if store.configured(db):
            raise DeskError("管理员已经创建，请使用账户登录。", 409)
        uid = new_user(db, credentials, "admin")
        store.audit(db, None, uid, "启用本机工作区")
        return authenticate(db, response, uid)

    @app.post("/api/login")
    def login(credentials: Login, response: Response, db: DB):
        t = time.monotonic()
        if len(failures) == failures.maxlen and t-failures[0] < 60:
            raise DeskError("短时间内失败次数过多，请一分钟后再试。", 429)
        row = db.execute("SELECT * FROM users WHERE name=? AND enabled=1", (credentials.name,)).fetchone()
        if not store.correct_password(row, credentials.password.get_secret_value()):
            failures.append(t)
            raise DeskError("账户名或口令不正确，或账户已停用。", 401)
        failures.clear()
        return authenticate(db, response, row["id"])

    @app.post("/api/logout")
    def logout(request: Request, response: Response, db: DB, user: User):
        db.execute("DELETE FROM sessions WHERE hash=?", (sha(request.cookies.get(COOKIE, "").encode()),))
        response.delete_cookie(COOKIE)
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
        store.audit(db, None, user["id"], "创建成员", f"{account.name} · {account.role}")
        return {"id": uid}

    @app.post("/api/accounts/{uid}/enabled")
    def enable_account(uid: int, enabled: bool, db: DB, user: User):
        require(user, "admin")
        if not db.execute("UPDATE users SET enabled=? WHERE id=? AND role IN ('analyst','reviewer')",
                          (enabled,uid)).rowcount:
            raise DeskError("请选择普通成员。")
        db.execute("DELETE FROM sessions WHERE uid=?", (uid,))
        store.audit(db, None, user["id"], "启用成员" if enabled else "停用成员", f"#{uid}")
        return {"ok": True}

    @app.post("/api/projects")
    def create_project(body: Project, db: DB, user: User):
        require(user, "admin", "analyst")
        if not body.title.strip():
            raise DeskError("请填写项目名称。")
        try:
            pid = db.execute("INSERT INTO projects(code,title) VALUES(?,?)", (body.code.upper(), body.title.strip())).lastrowid
        except sqlite3.IntegrityError:
            raise DeskError("项目编号重复。", 409) from None
        db.execute("INSERT INTO members VALUES(?,?)", (pid, user["id"]))
        store.audit(db, pid, user["id"], "创建项目", body.code.upper())
        return {"id": pid}

    @app.post("/api/projects/{pid}/members")
    def membership(study: Study, change: Membership, db: DB, user: User):
        require(user, "admin")
        row = db.execute("SELECT * FROM users WHERE id=? AND role IN ('analyst','reviewer')", (change.uid,)).fetchone()
        if not row or study["demo"]:
            raise DeskError("仅可为正式项目分配普通成员。")
        if change.grant:
            db.execute("INSERT OR IGNORE INTO members VALUES(?,?)", (study["id"], change.uid))
        else:
            db.execute("DELETE FROM members WHERE pid=? AND uid=?", (study["id"], change.uid))
        store.audit(db, study["id"], user["id"], "授予项目权限" if change.grant else "移除项目权限", row["name"])
        return {"ok": True}

    @app.get("/api/projects/{pid}")
    def overview(study: Study, db: DB, user: User):
        pid = study["id"]
        files = [dict(row) for row in db.execute("""SELECT id,kind,name,sha,created,info FROM files
                                                    WHERE pid=? ORDER BY id""", (pid,))]
        for file in files:
            file["info"] = json.loads(file["info"])
        records = db.execute("""SELECT r.id, r.uid, r.title, r.tool, r.state, r.created, r.parent, r.digest, u.name author
                                FROM runs r JOIN users u ON r.uid=u.id WHERE r.pid=? ORDER BY r.id DESC""", (pid,))
        members = [row[0] for row in db.execute("SELECT uid FROM members WHERE pid=?", (pid,))] if user["role"]=="admin" else []
        return {"project": study, "files": files, "runs": [dict(row) for row in records], "members": members}


    @app.post("/api/projects/{pid}/files", status_code=201)
    def upload(name: str, kind: Literal["doc", "table"], study: Study, user: User, db: DB,
               body: Annotated[bytes, Body(media_type="application/octet-stream")]):
        require(user, "admin", "analyst")
        if study["demo"]:
            raise DeskError("演示项目仅使用内置数据，请创建新项目再导入。")
        if not re.fullmatch(r"[^\\/\x00-\x1f]{1,160}", name):
            raise DeskError("请检查文件名。")
        content = read_table(name, body) if kind == "table" else read_document(name, body)
        digest = sha(body)
        archive = None
        if kind == "table":
            if db.execute("SELECT 1 FROM files WHERE pid=? AND kind='table' AND sha=?", (study["id"],digest)).fetchone():
                raise DeskError("该文件已在此项目中，内容一致，无需重复导入。",409)
            with sas_job(db,study["id"],user):
                dictionaries,meta,archive = profiles([content],audit={
                    "application":VERSION,"code":study["code"],"name":name,"sha":digest,"author":user["name"],
                    "procedure":"SQL","generated":store.now()})
            info = {**dictionaries[0],"sas":meta}
        else:
            info = {"chunks":len(content)}
        fid = store.add_file(db, study["id"], user["id"], kind, name, digest, content, info, archive)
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
        if engine.provider == "intranet":
            require(user, "admin", "analyst", "reviewer")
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
        if question.engine.provider == "intranet":
            require(user, "admin", "analyst", "reviewer")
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
            result = answer(question, columns, sources, runtime)
        store.audit(db, pid, user["id"], "助手提议", f"{question.engine.provider} · {result['tool']} · {len(result['sources'])} 个片段")
        return result

    @app.post("/api/projects/{pid}/runs", status_code=201)
    def execute(study: Study, plan: Plan, db: DB, user: User, parent: int | None = None):
        require(user, "admin", "analyst", "demo")
        pid = study["id"]
        if parent is not None:
            store.get_run(db, pid, parent)
        data, inputs = store.inputs_for(db, pid, plan)
        with sas_job(db,pid,user):
            result,archive = analyse(plan,data,inputs,study,user["name"])
        rid = store.save_run(db,pid,user["id"],plan,inputs,result,parent,archive)
        return store.get_run(db, pid, rid)

    @app.post("/api/projects/{pid}/runs/{rid}/reproduce", status_code=201)
    def reproduce(study: Study, rid: int, db: DB, user: User):
        require(user,"admin","analyst","reviewer","demo")
        pid = study["id"]
        original = store.get_run(db,pid,rid)
        plan = Plan(**original["plan"])
        data,inputs = store.inputs_for(db,pid,plan)
        if inputs != original["inputs"] or original["version"] != VERSION:
            raise DeskError("数据快照或程序版本已变动，原记录无法按原条件复算。",409)
        reference = original["digest"],store.get_archive(db,pid,rid)
        with sas_job(db,pid,user):
            result,archive = analyse(plan,data,inputs,study,user["name"],reference=reference)
        new_id = store.save_run(db,pid,user["id"],plan,inputs,result,rid,archive)
        store.audit(db,pid,user["id"],"SAS 复算一致",f"#{rid} → #{new_id} · PROC COMPARE")
        return store.get_run(db,pid,new_id)

    @app.get("/api/projects/{pid}/runs/{rid}")
    def view_run(study: Study, rid: int, db: DB):
        return store.get_run(db, study["id"], rid)

    @app.post("/api/projects/{pid}/runs/{rid}/review")
    def review(study: Study, rid: int, body: Review, db: DB, user: User):
        pid = study["id"]
        db.execute("BEGIN IMMEDIATE")
        item = store.get_run(db, pid, rid)
        if body.action == "submit":
            if item["uid"] != user["id"] or user["role"] not in {"admin", "analyst"}:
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
        filename = f"StatDesk_{study['code']}_{item['result']['sas']['output_id']}_{rid}.{kind}"
        store.audit(db, study["id"], user["id"], "导出结果", f"#{rid} · {kind} · {item['state']}")
        return attachment(content,mime,filename)

    @app.post("/api/projects/{pid}/runs/{rid}/replay-package")
    def replay_package(study: Study, rid: int, body: ReplayExport, db: DB, user: User):
        from .replay import package
        require(user,"admin","analyst","demo")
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
        return sas.bridge_action()

    @app.post("/api/projects/{pid}/runs/{rid}/open-sas")
    def view_program(study: Study, rid: int, db: DB, user: User):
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
