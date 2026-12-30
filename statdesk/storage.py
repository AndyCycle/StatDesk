"""Project records on SQLite or PostgreSQL. All reads are scoped to the active project."""
import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path

from . import VERSION, DeskError
from .data import encode, read_document, sha
from .demo import CODE, TITLE, PROTOCOL
from .database import Postgres, begin as begin, connect, initialize
from .work_schema import SCHEMA as WORK_SCHEMA

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
 id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE NOT NULL, role TEXT NOT NULL,
 password TEXT, enabled INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions(
 hash TEXT PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users(id), expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS projects(
 id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE COLLATE NOCASE, title TEXT NOT NULL, demo INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS members(
 pid INTEGER REFERENCES projects(id), uid INTEGER REFERENCES users(id), PRIMARY KEY(pid,uid));
CREATE TABLE IF NOT EXISTS files(
 id INTEGER PRIMARY KEY, pid INTEGER NOT NULL REFERENCES projects(id), kind TEXT NOT NULL, name TEXT NOT NULL,
 sha TEXT NOT NULL, created TEXT NOT NULL, uid INTEGER NOT NULL REFERENCES users(id),
 info TEXT NOT NULL, content TEXT NOT NULL, UNIQUE(pid,kind,sha));
CREATE TABLE IF NOT EXISTS runs(
 id INTEGER PRIMARY KEY, pid INTEGER NOT NULL REFERENCES projects(id), uid INTEGER NOT NULL REFERENCES users(id),
 created TEXT NOT NULL, version TEXT NOT NULL, title TEXT NOT NULL, tool TEXT NOT NULL, plan TEXT NOT NULL,
 inputs TEXT NOT NULL, result TEXT NOT NULL, digest TEXT NOT NULL, parent INTEGER REFERENCES runs(id),
 state TEXT NOT NULL DEFAULT 'draft', reviewer INTEGER REFERENCES users(id), reviewed TEXT, comment TEXT);
CREATE TABLE IF NOT EXISTS audit(
 id INTEGER PRIMARY KEY, pid INTEGER REFERENCES projects(id), uid INTEGER NOT NULL REFERENCES users(id),
 created TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence(
 rid INTEGER PRIMARY KEY REFERENCES runs(id), sha TEXT NOT NULL, archive BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS import_evidence(
 fid INTEGER PRIMARY KEY REFERENCES files(id), sha TEXT NOT NULL, archive BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS sas_failures(
 job TEXT PRIMARY KEY, pid INTEGER NOT NULL REFERENCES projects(id), log TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_by_project ON audit(pid,id);
CREATE INDEX IF NOT EXISTS runs_by_project ON runs(pid,id);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def audit(db, pid, uid, action, detail=""):
    db.execute("INSERT INTO audit(pid,uid,created,action,detail) VALUES(?,?,?,?,?)",
               (pid, uid, now(), action, detail))


def add_file(db, pid, uid, kind, name, digest, content, info, archive=None):
    row = db.execute("""INSERT INTO files(pid,uid,kind,name,sha,created,info,content) VALUES(?,?,?,?,?,?,?,?)
                        ON CONFLICT(pid,kind,sha) DO NOTHING RETURNING id""",
                     (pid, uid, kind, name, digest, now(), encode(info), encode(content))).fetchone()
    if not row:
        raise DeskError("该文件已在此项目中，内容一致，无需重复导入。", 409)
    file_id = row["id"]
    if archive:
        db.execute("INSERT INTO import_evidence VALUES(?,?,?)", (file_id, sha(archive), archive))
    audit(db, pid, uid, "导入数据" if kind == "table" else "添加资料", f"#{file_id} · {name} · {digest[:12]}")
    return file_id


def init(path):
    if not isinstance(path, Postgres):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        initialize(db, SCHEMA + WORK_SCHEMA)
        if db.execute("SELECT id FROM users LIMIT 1").fetchone():
            return
        db.execute("INSERT INTO users(id,name,role) VALUES(1,'演示用户','demo')")
        db.execute("INSERT INTO projects(id,code,title,demo) VALUES(1,?,?,1)", (CODE, TITLE))
        if isinstance(path,Postgres):
            db.execute("ALTER TABLE users ALTER COLUMN id RESTART WITH 2")
            db.execute("ALTER TABLE projects ALTER COLUMN id RESTART WITH 2")
        for file in json.loads(Path(__file__).with_name("example.json").read_text(encoding="utf-8")):
            add_file(db, 1, 1, "table", file["name"], file["sha"], file["data"], file["info"])
        name = f"{CODE} 演示方案 v1.0.txt"
        doc = read_document(name, PROTOCOL.encode())
        add_file(db, 1, 1, "doc", name, sha(PROTOCOL.encode()), doc, {"chunks":len(doc)})


def password_hash(text, salt=None):
    salt = salt or secrets.token_bytes(16)
    key = hashlib.scrypt(text.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64*1024**2)
    return salt.hex() + "." + key.hex()


def correct_password(user, password):
    saved = user["password"] if user and user["password"] else None
    password_test = password_hash(password, bytes.fromhex(saved.split(".")[0]) if saved else None)
    return bool(saved and hmac.compare_digest(password_test, saved))


def configured(db):
    return db.execute("SELECT 1 FROM users WHERE role='admin'").fetchone() is not None


def get_user(db, token):
    if token:
        record = db.execute("""SELECT u.id,u.name,u.role FROM users u JOIN sessions s ON u.id=s.uid
                               WHERE s.hash=? AND s.expires>? AND u.enabled=1""", (sha(token.encode()), time.time())).fetchone()
        if record:
            return dict(record)
    if not configured(db):
        return dict(db.execute("SELECT id,name,role FROM users WHERE id=1").fetchone())
    return None


def project_for(db, user, pid):
    row = db.execute("""SELECT * FROM projects WHERE id=? AND
                     (demo=1 OR ?='admin' OR id IN (SELECT pid FROM members WHERE uid=?))""",
                     (pid, user["role"], user["id"])).fetchone()
    if not row:
        raise DeskError("无权访问该项目或项目不存在。", 403)
    return dict(row)


def get_file(db, pid, fid, kind):
    row = db.execute("SELECT * FROM files WHERE id=? AND pid=? AND kind=?", (fid, pid, kind)).fetchone()
    if not row:
        raise DeskError("在当前项目中找不到该文件。", 404)
    return row


def inputs_for(db, pid, plan):
    ids = [] if plan.tool in ("size", "sap") else [plan.dataset_id]
    if plan.tool == "ae":
        ids.append(plan.ae_id)
    data, inputs = [], []
    for fid in ids:
        row = get_file(db, pid, fid, "table")
        info = json.loads(row["info"])
        data.append(json.loads(row["content"]))
        inputs.append({"id": fid, "name": row["name"], "sha": row["sha"], "n": info["n"], "p": info["p"],
                       "snapshot_sha":sha(row["content"].encode())})
    return data, inputs


def save_run(db, pid, uid, plan, inputs, result, parent, archive):
    body = plan.model_dump(exclude_defaults=True)
    archive_sha = sha(archive)
    digest = sha(encode([VERSION, body, inputs, result, archive_sha]).encode())
    rid = db.execute("""INSERT INTO runs(pid,uid,created,version,title,tool,plan,inputs,result,digest,parent)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?) RETURNING id""",
                     (pid, uid, now(), VERSION, result["title"], plan.tool, encode(body), encode(inputs),
                      encode(result), digest, parent)).fetchone()["id"]
    db.execute("INSERT INTO evidence VALUES(?,?,?)", (rid, archive_sha, archive))
    meta = result["sas"]
    audit(db, pid, uid, "SAS 完成", f"#{rid} · PROC {meta['procedure']} · {meta['job']} · {digest[:12]}")
    return rid


def get_run(db, pid, rid):
    row = db.execute("""SELECT r.*, u.name author, v.name reviewer_name, p.code, p.demo, p.title project, e.sha archive_sha
                        FROM runs r JOIN users u ON u.id=r.uid LEFT JOIN users v ON r.reviewer=v.id
                        JOIN evidence e ON e.rid=r.id
                        JOIN projects p ON p.id=r.pid WHERE r.id=? AND r.pid=?""", (rid, pid)).fetchone()
    if not row:
        raise DeskError("在当前项目中找不到该分析记录。", 404)
    item = dict(row)
    for key in ("plan", "inputs", "result"):
        item[key] = json.loads(item[key])
    if sha(encode([item[k] for k in ("version","plan","inputs","result","archive_sha")]).encode()) != item["digest"]:
        raise DeskError("分析记录完整性检查失败，请通知管理员核查原始记录。", 409)
    return item


def get_archive(db, pid, target, *, imported=False):
    if imported:
        query = "SELECT e.* FROM import_evidence e JOIN files f ON f.id=e.fid WHERE f.pid=? AND f.id=?"
    else:
        query = "SELECT e.* FROM evidence e JOIN runs r ON r.id=e.rid WHERE r.pid=? AND r.id=?"
    row = db.execute(query, (pid, target)).fetchone()
    if not row:
        raise DeskError("未找到对应的 SAS 存档。",404)
    if sha(row["archive"]) != row["sha"]:
        raise DeskError("SAS 存档完整性检查失败，请通知管理员。",409)
    return row["archive"]
