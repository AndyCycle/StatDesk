from statdesk import storage

DEMO = "/api/projects/1"
SIZE = {"tool":"size","alpha":.05,"power":.8,"sd":10,"delta":5,"dropout":.1}
QC = {"tool":"qc","dataset_id":1,"subject":"USUBJID","group":"TRT01P"}


def test_demo_isolated_and_readonly_inputs(client):
    s=client.get("/api/state").json()
    assert s["user"]["role"]=="demo" and s["sas"]["encoding"]=="UTF-8"
    project=client.get(DEMO).json()
    assert not project["runs"]
    assert [(d["info"]["n"],d["info"]["engine"]) for d in project["files"][:3]]==[(160,"SAS"),(118,"SAS"),(480,"SAS")]
    assert client.post(DEMO+"/files?name=demo.csv&kind=table",content=b"x\n1",headers={"Content-Type":"application/octet-stream"}).status_code==403
    assert client.get("/api/accounts").status_code==403
    assert client.get("/api/projects/456").status_code==403
    assert client.get(DEMO+"/files/9999").status_code==404
    assert client.post(DEMO+"/ask",json={"question":"估算两组样本量"}).json()["tool"]=="size"
    assert not client.get(DEMO).json()["runs"]


def test_direct_retrieval_stays_local(client):
    r=client.post(DEMO+"/ask",json={"question":"查找主要终点定义","engine":{"provider":"bundled","model":"unavailable"}})
    assert r.status_code==200 and r.json()["tool"]=="answer"
    assert "第 12 周" in r.json()["sources"][0]["text"]


def test_synthetic_source_hash_and_metadata(client):
    from pathlib import Path
    from statdesk.data import sha
    folder=Path(__file__).parents[1]/"examples"/"HZN-204"
    inputs=client.get(DEMO).json()["files"]
    for f in inputs:
        assert f["sha"]==sha((folder/f["name"]).read_bytes())
    fields={f["name"]:f for f in inputs[0]["info"]["fields"]}
    assert fields["AGE"]["numeric"] and not fields["USUBJID"]["numeric"]
    assert fields["CHG"]["missing"]==14 and fields["CHG"]["missing_rate"]==8.75


def test_http_boundary(client):
    assert client.get("/api/state",headers={"Host":"external.invalid"}).status_code==403
    assert client.post(DEMO+"/runs",json=SIZE,headers={"Origin":"https://external.invalid"}).status_code==403
    assert client.post(DEMO+"/runs",json=SIZE,headers={"x-statdesk":"0"}).status_code==403
    assert client.post("/api/setup",json={"name":"a","password":"redact"}).status_code==422
    assert "redact" not in client.post("/api/setup",json={"name":"a","password":"redact"}).text
    assert client.get("/api/state").headers["cache-control"]=="no-store"
    assert client.get("/static/../api.py").status_code==404
    assert client.get("/").status_code==200
    assert client.get("/static/sas.js").status_code==200


def test_an_unavailable_sas_can_never_publish(client,monkeypatch,users,tmp_path):
    monkeypatch.setenv("STATDESK_SAS_EXE",str(tmp_path/"no-engine"))
    assert not client.get("/api/state").json()["sas"]["installed"]
    for body in (QC,SIZE,{"tool":"sap","source":"protocol","sap":{"objective":"demo"}}):
        response=client.post(DEMO+"/runs",json=body)
        assert response.status_code==503 and "SAS" in response.json()["error"]
    assert not client.get(DEMO).json()["runs"]
    p=client.post("/api/projects",json={"code":"NO-01","title":"空库"}).json()["id"]
    url=f"/api/projects/{p}"
    assert client.post(url+"/files?name=a.csv&kind=table",content=b"id,y\n1,3",
                       headers={"Content-Type":"application/octet-stream"}).status_code==503
    assert not client.get(url).json()["files"]


def test_roles_sessions_and_project_boundaries(client,app,users):
    assert client.post("/api/setup",json=users["admin"]).status_code==409
    p=client.post("/api/projects",json={"code":"CO-02","title":"模拟验证项目"}).json()["id"]
    url=f"/api/projects/{p}"
    a=client.get("/api/accounts").json()
    analyst=next(u["id"] for u in a if u["role"]=="analyst")
    reviewer=next(u["id"] for u in a if u["role"]=="reviewer")
    assert client.post(url+"/test-deepseek",json={"key":"placeholder-value","case":"qc"}).status_code==403
    assert client.post(url+"/members",json={"uid":reviewer,"grant":True}).is_success
    assert client.post(url+"/runs",json=QC).status_code==404
    resp=client.post(url+"/files?name=Protocol.txt&kind=doc",content=b"design document",
                     headers={"Content-Type":"application/octet-stream"})
    assert resp.status_code==201
    fid=resp.json()["id"]
    assert client.get(DEMO+f"/files/{fid}").status_code==404
    assert client.post("/api/login",json=users["analyst"]).status_code==200
    assert client.get(url).status_code==403
    assert client.get(url+f"/files/{fid}").status_code==403
    assert client.get(url+"/search?q=design").status_code==403
    assert client.post("/api/login",json=users["reviewer"]).status_code==200
    assert client.get(url+f"/files/{fid}").status_code==200
    assert client.post(url+"/runs",json=SIZE).status_code==403
    assert client.post(url+"/members",json={"uid":analyst,"grant":True}).status_code==403
    assert client.post("/api/login",json=users["admin"]).status_code==200
    assert client.post(f"/api/accounts/{reviewer}/enabled?enabled=false",json={}).status_code==200
    assert client.post("/api/login",json=users["reviewer"]).status_code==401
    assert client.post("/api/logout",json={}).status_code==200
    assert client.get("/api/state").json()["user"] is None
    assert client.get(url).status_code==401
    with storage.connect(app.state.path) as db:
        assert db.execute("SELECT count(*) AS n FROM sessions WHERE uid=?",(reviewer,)).fetchone()["n"]==0
        assert db.execute("SELECT password FROM users WHERE id=?",(analyst,)).fetchone()["password"] != users["analyst"]["password"]
