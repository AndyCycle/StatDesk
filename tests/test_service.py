"""Shared-service controls with separate authenticated browser sessions."""
import secrets

import pytest
from fastapi.testclient import TestClient

from statdesk import DeskError, storage
from statdesk.api import create_app

ORIGIN="https://statdesk.example.test:19443"
HEADERS={"Origin":ORIGIN,"x-statdesk":"1"}


def account(name):
    return {"name":name,"password":secrets.token_urlsafe(24)}


def test_team_service_refuses_noncentral_or_unconfigured_storage(tmp_path):
    with pytest.raises(DeskError,match="PostgreSQL"):
        create_app(tmp_path/"db.sqlite3",origin=ORIGIN)


def test_training_shortcut_does_not_open_an_earlier_release(monkeypatch):
    import httpx
    import run
    from statdesk import VERSION
    opened=[]
    state={"application":"StatDesk","version":"2.0.0","training":True}
    monkeypatch.setattr(run.sys,"argv",["run.py","--training"])
    monkeypatch.setattr(run.socket.socket,"connect_ex",lambda self,address:0)
    monkeypatch.setattr(run.httpx.Client,"get",lambda self,url:httpx.Response(200,json=state))
    monkeypatch.setattr(run.webbrowser,"open",opened.append)
    with pytest.raises(DeskError,match="版本"):
        run.main()
    assert not opened
    state["version"]=VERSION
    run.main()
    assert opened==["http://127.0.0.1:18767"]


def test_shared_service_administrator_session_and_reset(app):
    path=app.state.path
    if not isinstance(path,storage.Postgres):
        pytest.skip("use tests/with_postgres.py")
    from statdesk.api import bootstrap,Login
    with pytest.raises(DeskError,match="管理员"):
        create_app(path,origin=ORIGIN)
    admin=account("coordinator")
    bootstrap(path,Login(**admin))
    with pytest.raises(DeskError):
        bootstrap(path,Login(**admin))
    for invalid in ("http://example.test","https://example.test/#part","https://login:secret@example.test"):
        with pytest.raises(DeskError,match="HTTPS"):
            create_app(path,origin=invalid)
    service=create_app(path,origin=ORIGIN)
    def browser():
        return TestClient(service,base_url=ORIGIN,headers=HEADERS)
    with browser() as a,browser() as b,browser() as c:
        assert a.get("/api/state").json()["user"] is None
        assert a.get("/api/state",headers={"Host":"localhost"}).status_code==403
        assert a.post("/api/setup",json=admin).status_code==403
        assert a.post("/api/login",json=admin,headers={"Origin":"http://localhost"}).status_code==403
        logged=a.post("/api/login",json=admin)
        assert logged.status_code==200
        cookie=logged.headers["set-cookie"].lower()
        assert all(x in cookie for x in ("secure","httponly","samesite=strict"))
        state=a.get("/api/state").json()
        assert state["team"] and state["projects"]==[] and not state["cases"]
        assert a.get("/api/projects/1").status_code==403
        assert a.post("/api/sas/desktop",json={}).status_code==403
        assert a.post("/api/shutdown",json={}).status_code==403
        assert a.post("/api/models",json={"provider":"openai","port":1234}).status_code==403
        pid=a.post("/api/projects",json={"code":"T-01","title":"模拟项目"}).json()["id"]
        p=f"/api/projects/{pid}"
        assert a.post(p+"/ask",json={"question":"样本量","engine":{"provider":"ollama"}}).status_code==403
        member=account("statistician")
        uid=a.post("/api/accounts",json={**member,"role":"analyst"}).json()["id"]
        assert a.post(p+"/members",json={"uid":uid,"grant":True}).is_success
        for client in (b,c):
            assert client.post("/api/login",json=member).is_success
            assert client.get(p).status_code==403
            assert client.get("/api/state").json()["change_password"]
        password=secrets.token_urlsafe(23)
        assert b.post("/api/password",json={"current":"a"*15,"password":password}).status_code==403
        assert b.post("/api/password",json={"current":member["password"],"password":password}).is_success
        assert b.get(p).is_success and c.get(p).status_code==401
        assert c.post("/api/login",json=member).status_code==401
        assert c.post("/api/login",json={**member,"password":password}).is_success
        temp=secrets.token_urlsafe(24)
        assert a.post(f"/api/accounts/{uid}/reset",json={"password":temp}).is_success
        for client in (b,c):
            assert client.get(p).status_code==401
        assert c.post("/api/login",json={**member,"password":temp}).is_success
        assert c.get(p).status_code==403
        audit=a.get(p+"/audit").text
        assert all(secret not in audit for secret in (password,temp,member["password"]))
        assert a.post("/api/training/switch",json={"role":"lead"}).status_code==404


def test_team_model_is_selected_on_the_server_and_only_receives_the_requested_scope(app,monkeypatch):
    if not isinstance(app.state.path,storage.Postgres):
        pytest.skip("use tests/with_postgres.py")
    from statdesk.api import bootstrap,Login
    from statdesk import models
    import json
    admin=account("rootuser")
    bootstrap(app.state.path,Login(**admin))
    monkeypatch.setenv("STATDESK_TEAM_PROVIDER","ollama")
    monkeypatch.setenv("STATDESK_TEAM_MODEL","trial-local:cloud")
    with pytest.raises(DeskError):
        create_app(app.state.path,origin=ORIGIN)
    monkeypatch.setenv("STATDESK_TEAM_PORT","12345")
    monkeypatch.setenv("STATDESK_TEAM_MODEL","local-study")
    service=create_app(app.state.path,origin=ORIGIN)
    seen=[]
    def response(target,path,body=None):
        assert target.api=="ollama" and target.base=="http://127.0.0.1:12345/api"
        seen.append(body)
        assert body["model"]=="local-study" and path=="/chat"
        return {"message":{"content":json.dumps({"tool":"ae","answer":"核对分析口径","fields":{}})}}
    monkeypatch.setattr(models,"_json",response)
    with TestClient(service,base_url=ORIGIN,headers=HEADERS) as c:
        c.post("/api/login",json=admin).raise_for_status()
        assert c.get("/api/state").json()["managed"]=="local-study"
        pid=c.post("/api/projects",json={"code":"BLIND-01","title":"不传入模型的项目名称"}).json()["id"]
        p=f"/api/projects/{pid}"
        member=account("pv")
        uid=c.post("/api/accounts",json={**member,"role":"pv"}).json()["id"]
        c.post(p+"/members",json={"uid":uid,"grant":True}).raise_for_status()
        choice={"provider":"managed","port":4321,"model":"other-name"}
        c.post(p+"/ask",json={"question":"不良事件汇总","engine":choice}).raise_for_status()
        c.post("/api/login",json=member).raise_for_status()
        c.post("/api/password",json={"current":member["password"],"password":secrets.token_urlsafe(24)}).raise_for_status()
        assert c.get("/api/state").json()["managed"]=="local-study"
        reply=c.post(p+"/triage",json={"text":"汇总治疗期不良事件","engine":choice})
        assert reply.json()["tools"]==["ae"] and len(seen)==2
        assert "BLIND-01" not in str(seen) and "不传入模型" not in str(seen) and "other-name" not in str(seen)
        assert c.post(p+"/triage",json={"text":"汇总不良事件","engine":{"provider":"ollama"}}).status_code==403
        assert c.post(p+"/ask",json={"question":"随意提问","engine":choice}).status_code==403
        assert c.get(p+"/work").json()["requests"]==[]


def test_lost_database_owner_cannot_resume_after_another_server_takes_over(app):
    from statdesk.api import bootstrap,Login
    from statdesk import database
    path=app.state.path
    if not isinstance(path,storage.Postgres):
        pytest.skip("use tests/with_postgres.py")
    admin=account("coordinator")
    bootstrap(path,Login(**admin))
    with database.shared_workspace(path) as old:
        with pytest.raises(DeskError,match="已有共享服务"):
            with database.shared_workspace(path):
                pytest.fail("two owners")
        service=create_app(old,origin=ORIGIN)
        with TestClient(service,base_url=ORIGIN,headers=HEADERS) as client, storage.connect(old) as delayed:
            client.post("/api/login",json=admin).raise_for_status()
            project=client.post("/api/projects",json={"code":"HOLD","title":"切换演练"}).json()
            assert client.get("/api/health").is_success
            old.guard.close()  # drop only this isolated server's original lock session
            with database.shared_workspace(path) as current:
                assert client.get("/api/health").status_code==503
                assert client.get("/api/state").status_code==503
                assert client.post("/api/projects",json={"code":"OLD","title":"不应创建"}).status_code==503
                with pytest.raises(DeskError,match="独占连接"):
                    storage.begin(delayed,project["id"])
                delayed.commit()
                with storage.connect(current) as db:
                    storage.begin(db,project["id"])
                    rows=db.execute("SELECT code FROM projects WHERE demo=0").fetchall()
                    assert [v["code"] for v in rows]==["HOLD"]


def test_team_listener_matches_browser_origin_and_local_networks():
    import run
    assert run.team_origin("192.168.2.80",19443,ORIGIN)==ORIGIN
    assert run.team_origin("127.0.0.1",443,"https://stats.example.test")=="https://stats.example.test"
    for bind in ("0.0.0.0","169.254.2.1","198.51.100.4","224.0.0.1","::1","not-an-address"):
        with pytest.raises(DeskError,match="IPv4"):
            run.team_origin(bind,19443,ORIGIN)
    for url in ("https://statdesk.example.test","https://statdesk.example.test:19444"):
        with pytest.raises(DeskError,match="端口"):
            run.team_origin("10.3.0.1",19443,url)


def test_windowless_startup_logs_only_safe_errors(monkeypatch,tmp_path):
    import run
    private=secrets.token_urlsafe(24)
    monkeypatch.setattr(run.sys,"frozen",True,raising=False)
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    log=tmp_path/"StatDesk"/"startup.log"
    for problem,want in [(ValueError(private),"ValueError"),(DeskError("管理员已经创建。"),"管理员已经创建。")]:
        def fail():
            raise problem
        monkeypatch.setattr(run,"main",fail)
        with pytest.raises(SystemExit) as stop:
            run.entrypoint()
        assert stop.value.code==1
        message=log.read_text(encoding="utf-8")
        assert private not in message and want in message


def test_same_local_workspace_cannot_start_two_job_queues(tmp_path):
    import run
    folder=tmp_path/"工作区"
    path=folder/"workspace.sqlite3"
    with run.single_workspace(folder) as opened:
        assert opened==path
        with pytest.raises(DeskError,match="工作区"):
            with run.single_workspace(folder):
                pytest.fail("second queue started")
        with run.single_workspace(tmp_path/"other") as other:
            assert other!=opened
    with run.single_workspace(folder) as reopened:
        assert reopened==path
