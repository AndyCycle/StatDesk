from fastapi.testclient import TestClient


def test_training_is_disposable_and_keeps_personas_separate(tmp_path):
    from statdesk.training import practice
    with practice(tmp_path) as app:
        path=app.state.path
        with TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as c:
            state=c.get("/api/state").json()
            assert state["training"] and state["user"] is None
            def switch(role):
                assert c.post("/api/training/switch",json={"role":role}).is_success
                state=c.get("/api/state").json()
                assert state["user"]["role"]==role and len(state["projects"])==1
                p="/api/projects/"+str(state["projects"][0]["id"])
                return c.get(p+"/work").json()
            lead=switch("lead")
            controls={b["code"]:(b["require_numeric"],b["separate_signer"]) for b in lead["batches"]}
            assert controls=={"DRY-01":(1,1),"DESIGN":(0,0)}
            scope=next(b for b in lead["batches"] if b["code"]=="DRY-01")["scope"]
            assert not scope["differences"] and len(scope["items"])==3
            assert {"mw","dm","pv","pm"}<={r["department"] for r in lead["requests"]}
            assert len(lead["tasks"])>=4
            assert len(switch("pm")["tasks"])==len(lead["tasks"])
            assert all(t["department"]=="pv" for t in switch("pv")["tasks"])
            assert "USUBJID" not in str(switch("mw")["transfers"])
            assert any(t["status"]=="pending" for t in switch("dm")["transfers"])
            assert any(t["inputs"] for t in switch("analyst")["tasks"])
            assert switch("reviewer")["people"]
            assert c.post("/api/training/switch",json={"role":"admin"}).status_code==422
            assert c.post("/api/models",json={"provider":"intranet","model":"test"}).status_code==403
            assert c.post("/api/sas/desktop",json={}).status_code==403
    assert not path.exists()


def test_trial_only_registers_can_be_previewed_and_replayed_by_each_department(tmp_path):
    from statdesk.training import practice
    from test_register import send
    with practice(tmp_path) as app,TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as c:
        for role,tool in [("dm","qc"),("mw","baseline"),("pm","size"),("pv","ae")]:
            c.post("/api/training/switch",json={"role":role}).raise_for_status()
            p="/api/projects/"+str(c.get("/api/state").json()["projects"][0]["id"])
            data=c.get(p+"/register.xlsx?example=true").raise_for_status().content
            peek=send(c,p,data).raise_for_status().json()
            assert not peek["errors"] and peek["rows"][0]["tool"]==tool
            assert send(c,p,data,peek["token"]).raise_for_status().json()["created"]==1
            assert send(c,p,data,peek["token"]).raise_for_status().json()["created"]==0
        c.post("/api/training/switch",json={"role":"lead"}).raise_for_status()
        work=c.get(p+"/work").json()
        assert len(work["requests"])==10 and len(work["tasks"])==4 and not work["jobs"]


def test_cutoff_change_requires_a_new_transfer_but_shell_change_preserves_inputs(tmp_path):
    from statdesk.training import practice
    with practice(tmp_path) as app,TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as c:
        assert c.post("/api/training/switch",json={"role":"lead"}).is_success
        pid=c.get("/api/state").json()["projects"][0]["id"]
        p=f"/api/projects/{pid}"
        def board():
            return c.get(p+"/work").json()
        pending=next(t for t in board()["transfers"] if t["status"]=="pending")
        path=p+"/batches/"+str(pending["bid"])
        def edit(cutoff):
            b=c.get(path).json()
            return c.post(path,json={"source":b["source"],"shell":"TFL v3","cutoff":cutoff or b["cutoff"],
                                    "rev":b["rev"],"note":"变更单 CR-01"})
        assert edit("2030-01-02").status_code==409
        assert c.post(p+"/transfers/"+str(pending["id"]),json={"action":"accept","rev":pending["rev"],
                                                             "note":"已核对"}).is_success
        assert edit(None).is_success
        assert len(next(t for t in board()["tasks"] if t["tool"]=="ae")["inputs"])==2
        assert edit("2030-01-02").is_success
        w=board()
        assert all(t["status"]=="superseded" for t in w["transfers"])
        assert not any(t["inputs"] for t in w["tasks"])
        assert "重新交接" in c.get(path).json()["history"][-1]["note"]


def test_an_old_tab_cannot_submit_under_a_different_identity(tmp_path):
    from statdesk.training import practice
    with practice(tmp_path) as app,TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as c:
        c.post("/api/training/switch",json={"role":"mw"}).raise_for_status()
        state=c.get("/api/state").json()
        p="/api/projects/"+str(state["projects"][0]["id"])
        before=c.get(p+"/work").json()
        c.post("/api/training/switch",json={"role":"lead"}).raise_for_status()
        header={"X-StatDesk-User":str(state["user"]["id"])}
        payload=dict(title="旧标签页",body="主要终点",due="2027-01-18")
        assert c.post(p+"/requests",json=payload,headers=header).status_code==401
        assert c.get(p+"/work",headers=header).status_code==401
        assert c.get(p+"/work").json()["revision"]==before["revision"]


def test_restart_keeps_queued_work_and_never_replays_an_interrupted_job(tmp_path):
    from uuid import uuid4
    from statdesk import VERSION, storage
    from statdesk.data import encode
    from statdesk.training import practice
    from conftest import require_live_sas
    require_live_sas()
    with practice(tmp_path) as app:
        # Simulate the last durable states of the server that shut down.
        with storage.connect(app.state.path) as db:
            tasks=db.execute("""SELECT t.*,b.source,b.shell,b.cutoff FROM tasks t JOIN batches b ON t.bid=b.id
                                WHERE t.tool IN ('size','ancova')""").fetchall()
            for task in tasks:
                plan=dict(tool=task['tool'],title=task['title'],source=task['source'],cutoff=task['cutoff'],
                          output_id=task['output'],delta=5,sd=10,power=0.8,alpha=0.05,dropout=0.1)
                status="queued" if task["tool"]=="size" else "running"
                db.execute("""INSERT INTO jobs(pid,tid,task_rev,uid,token,created,plan,shell,version,status)
                              VALUES(?,?,?,?,?,?,?,?,?,?)""",
                           (task["pid"],task["id"],task["rev"],task["owner"],str(uuid4()),storage.now(),
                            encode(plan),task["shell"],VERSION,status))
                db.execute("UPDATE tasks SET status='running',rev=rev+1 WHERE id=?",(task["id"],))
        for attempt in range(2):
            with TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as c:
                c.post("/api/training/switch",json={"role":"analyst"}).raise_for_status()
                p=f"/api/projects/{tasks[0]['pid']}"
                app.state.pool.submit(lambda:None).result(timeout=260)
                work=c.get(p+"/work").json()
                jobs={j["output"]:j for j in work["jobs"]}
                assert jobs["T14.2.1"]["status"]=="interrupted" and not jobs["T14.2.1"]["rid"]
                assert next(t for t in work["tasks"] if t["tool"]=="ancova")["status"]=="working"
                assert jobs["DESIGN-01"]["status"]=="done"
                records=c.get(p).json()["runs"]
                assert len(records)==1 and records[0]["id"]==jobs["DESIGN-01"]["rid"]
                assert not records[0]["historical"]


def test_triage_prevents_false_actions_and_surfaces_model_disagreement(tmp_path,monkeypatch):
    from statdesk import triage
    from statdesk.training import practice
    def mistaken(*args,**kw):
        return {"model":"test-model","usage":{},"tool":"survival"}
    monkeypatch.setattr(triage,"classify",mistaken)
    monkeypatch.setattr(triage,"local_target",lambda *args:None)
    with practice(tmp_path) as app,TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as c:
        def send(text,role="mw"):
            c.post("/api/training/switch",json={"role":role}).raise_for_status()
            p="/api/projects/"+str(c.get("/api/state").json()["projects"][0]["id"])
            resp=c.post(p+"/triage",json={"text":text,"engine":{"provider":"bundled","model":"local"}})
            resp.raise_for_status()
            return resp.json()
        assert send("请撰写 CSR 的主要终点小节，引用 ANCOVA 调整均值差。")["tools"]==["ancova"]
        assert send("撰写方案的统计分析计划 SAP")["tools"]==["sap"]
        safety=send("请对模拟研究的治疗期不良事件按 SOC 和 PT 汇总 TEAE。","pv")
        assert safety["tools"]==["ae"] and safety["suggestion"]=="survival" and safety["conflict"]
        unknown=send("请看看我昨天提到的资料")
        assert unknown["mode"]=="clarify" and not unknown["tools"]
        for text in ("准备 MMRM 和 ANCOVA 两张结果表","提供二分类应答率和 KM 生存曲线"):
            assert len(send(text)["tools"])==2
        for text in ("分层 log-rank 和 Cox 模型","按组验证非劣效性","样本量按生存事件数估计","采用多重插补后拟合 ANCOVA"):
            assert send(text)["mode"]=="manual"
        assert send("核对 ADSL 的主键重复与缺失率","dm")["tools"]==["qc"]
        assert send("请安排 SAE 个例快速报告","pv")["mode"]=="external"
        p="/api/projects/"+str(c.get("/api/state").json()["projects"][0]["id"])
        assert c.post(p+"/requests",json=dict(title="SAE 个例",body="请协助上报",due="2027-01-01")).status_code==422


def test_corrupted_transferred_table_can_neither_be_accepted_nor_used(tmp_path):
    from statdesk import storage
    from statdesk.training import practice
    with practice(tmp_path) as app,TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as c:
        c.post("/api/training/switch",json={"role":"lead"}).raise_for_status()
        pid=c.get("/api/state").json()["projects"][0]["id"]
        p=f"/api/projects/{pid}"
        w=c.get(p+"/work").json()
        pending=next(r for r in w["transfers"] if r["status"]=="pending")
        active=next(r for r in w["transfers"] if r["status"]=="active")
        with storage.connect(app.state.path) as db:
            for row in (active,pending):
                db.execute("UPDATE files SET content=replace(content,'HZN-','VAL-') WHERE id=?",(row["fid"],))
        response=c.post(p+f"/transfers/{pending['id']}",json={"action":"accept","note":"模拟核对","rev":pending["rev"]})
        assert response.status_code==409 and "快照" in response.json()["error"]
        assert c.get(p+"/trace").status_code==409
        c.post("/api/training/switch",json={"role":"analyst"}).raise_for_status()
        from types import SimpleNamespace
        from test_team import payload
        current=next(t for t in w["tasks"] if t["tool"]=="ancova")
        body=payload(SimpleNamespace(lead=c,p=p),current)
        assert c.post(p+"/jobs",json=body).status_code==409
        assert c.get(p+"/work").json()["jobs"]==[]
