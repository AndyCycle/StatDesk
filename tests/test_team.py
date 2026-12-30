"""End-to-end project permissions and controlled workflow via regular HTTP requests."""
import secrets
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest
from conftest import require_live_sas

ROOT = Path(__file__).resolve().parents[1]


def ok(response):
    assert response.is_success, (response.status_code, response.text[:260])
    return response.json()


def post(c, route, **data):
    return ok(c.post(route, json=data))


def get(c, route):
    return ok(c.get(route))


def parallel(a,b):
    ready = Barrier(2, timeout=20)
    def go(action):
        ready.wait()
        return action()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(go,fn) for fn in (a,b)]
        return [f.result() for f in futures]


@pytest.fixture(name="team")
def build_team(app,client):
    admin=client
    post(admin,"/api/setup",name="manager",password=secrets.token_urlsafe(24))
    pid=post(admin,"/api/projects",code="VAL-2",title="协作验证")["id"]
    p=f"/api/projects/{pid}"
    users=SimpleNamespace(admin=admin,p=p,pid=pid,ids={})
    with ExitStack() as stack:
        def add(name,role=None,grant=True):
            creds=dict(name=name,password=secrets.token_urlsafe(24))
            uid=post(admin,"/api/accounts",role=role or name,**creds)["id"]
            if grant:
                post(admin,p+"/members",uid=uid,grant=True)
            c=stack.enter_context(TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}))
            post(c,"/api/login",**creds)
            users.ids[name]=uid
            setattr(users,name,c)
            return c
        users.add=add
        yield users


def test_partner_accounts_can_only_view_their_authorized_workspace(team):
    admin,p=team.admin,team.p
    doc=admin.post(p+"/files?name=Secret.txt&kind=doc",content=b"Internal draft",
                   headers={"Content-Type":"application/octet-stream"})
    fid=ok(doc)["id"]
    for role in ["dm","mw","pm","pv"]:
        c=team.add(role,grant=False)
        assert not get(c,"/api/state")["projects"]
        assert c.get(p).status_code==403
        post(admin,p+"/members",uid=team.ids[role],grant=True)
        assert [r["id"] for r in get(c,"/api/state")["projects"]]==[team.pid]
        assert get(c,p)["files"]==get(c,p)["runs"]==[]
        for route in ("/audit","/files/"+str(fid),"/search?q=Internal","/runs/1","/failures/sample"):
            assert c.get(p+route).status_code==403
        assert c.get("/api/projects/1").status_code==403
        assert c.post(p+"/ask",json={"question":"查找资料"}).status_code==403
        assert c.post("/api/models",json={"provider":"openai"}).status_code==403
        assert c.post("/api/sas/desktop",json={}).status_code==403
        post(admin,p+"/members",uid=team.ids[role],grant=False)
        assert c.get(p).status_code==403
    lead=team.add("lead")
    assert get(lead,p)["files"][0]["id"]==fid
    assert lead.get("/api/accounts").status_code==403


def request(c,p,**kw):
    payload=dict(title="CSR 第 11 章主要终点",body="请按方案核对第 12 周变化量并提供表格",
                 due="2027-03-01",priority="high",tool="ancova",reference="MW-05")
    return post(c,p+"/requests",**(payload|kw))


def test_same_intake_after_missing_response_retains_one_receipt_for_original_author(team):
    from uuid import uuid4
    mw=team.add("mw")
    new=team.add("writer","mw")
    p=team.p
    key=str(uuid4())
    send=lambda:request(mw,p,key=key)
    first,other=parallel(send,send)
    assert first==other==send() and key not in str(first)
    url=p+f"/requests/{first['id']}"
    assert len(get(mw,url)["history"])==len(get(mw,p+"/work")["requests"])==1
    changed=dict(title=first["title"],body="更新后的需求",key=key,due=first["due"])
    assert mw.post(p+"/requests",json=changed).status_code==409
    assert request(new,p,key=key)["id"]!=first["id"]
    post(team.admin,url+"/delegate",uid=team.ids["writer"],rev=first["rev"],note="申请人转岗")
    assert mw.post(p+"/requests",json=changed).status_code==403
    assert not get(mw,p+"/work")["requests"]
    assert len(get(team.admin,p+"/work")["requests"])==2


def test_request_clarification_is_private_versioned_and_traceable(team):
    p=team.p
    mw=team.add("mw")
    pm=team.add("pm")
    other=team.add("other","mw")
    lead=team.add("lead")
    item=request(mw,p)
    url=p+f"/requests/{item['id']}"
    assert item["status"]=="new" and item["department"]=="mw"
    assert get(other,p+"/work")["requests"]==[]
    assert other.get(url).status_code==403
    assert "body" not in get(pm,p+"/work")["requests"][0]
    assert pm.get(url).status_code==403
    assert lead.get(url).is_success
    reply=dict(rev=item["rev"],action="clarify",note="请注明 SAP 版本")
    assert mw.post(url,json=reply).status_code==403
    first,second=parallel(lambda:lead.post(url,json=reply),lambda:team.admin.post(url,json=reply))
    assert sorted([first.status_code,second.status_code])==[200,409]
    updated=get(mw,url)
    assert updated["status"]=="clarify"
    corrected=post(mw,url,rev=updated["rev"],action="reply",note="依据 SAP 1.1 第 8 节")
    assert corrected["status"]=="new" and corrected["rev"]==3
    assert get(lead,url)["history"][-1]["note"]=="依据 SAP 1.1 第 8 节"
    assert get(lead,p+"/work")["revision"]>0
    rejected=post(lead,url,rev=3,action="decline",note="改用更新版申请")
    assert rejected["status"]=="declined"
    assert mw.post(url,json={"rev":4,"action":"reply","note":"迟到"}).status_code==409
    assert mw.post(p+"/requests",json=dict(title="秘密",body="sk-"+"x"*24,due="2027-01-01")).status_code==422


BATCH=dict(code="FINAL",source="SAP 1.1",shell="TFL v3",cutoff="2027-01-19")


def plan_team(team,**controls):
    for role in ("lead","analyst","reviewer","mw","pm"):
        team.add(role)
    batch=post(team.lead,team.p+"/batches",**BATCH,**controls)
    item=request(team.mw,team.p)
    return batch,item


def assignment(t,b,item,**opts):
    return dict(bid=b["id"],iid=item["id"],rev=item["rev"],batch_rev=b["rev"],output="T14.2.1",
                title=item["title"],tool="ancova",population="FAS",primary="ADSL",
                owner=t.ids["analyst"],reviewer=t.ids["reviewer"],due=item["due"],priority="high") | opts


def test_dispatch_and_schedule_are_scoped_versioned_and_independent(team):
    b,req=plan_team(team)
    p=team.p
    url=p+"/tasks"
    data=assignment(team,b,req)
    assert team.pm.post(url,json=data).status_code==403
    assert team.lead.post(url,json=data|dict(reviewer=data["owner"])).status_code==422
    assert team.lead.post(url,json=data|dict(owner=req["uid"])).status_code==403
    responses=parallel(lambda:team.lead.post(url,json=data),lambda:team.admin.post(url,json=data))
    assert sorted(r.status_code for r in responses)==[201,409]
    task=ok(next(r for r in responses if r.status_code==201))
    assert task["status"]=="assigned"
    updated=get(team.lead,p+"/work")
    assert updated["requests"][0]["status"]=="accepted"
    new=assignment(team,updated["batches"][0],updated["requests"][0],output="t14.2.1")
    assert team.lead.post(url,json=new).status_code==409
    second=post(team.lead,url,**(new|dict(output="T14.2.2")))
    assert task["id"]!=second["id"]
    assert len(get(team.mw,p+"/work")["tasks"])==2
    assert get(team.add("dm"),p+"/work")["tasks"]==[]
    target=f"{url}/{task['id']}"
    assert team.pm.get(target).status_code==403
    assert team.pm.post(target,json=dict(rev=1,action="start",note="越权")).status_code==403
    entry=post(team.analyst,target,rev=1,action="start",note="开始编程")
    move=dict(action="schedule",note="更新承诺日期",due="2027-03-04",priority="urgent")
    assert team.pm.post(target,json=dict(rev=1,**move)).status_code==409
    moved=post(team.pm,target,rev=entry["rev"],**move)
    assert moved["due"]=="2027-03-04" and moved["status"]=="working"
    blocked=post(team.analyst,target,rev=moved["rev"],action="block",note="缺主数据集")
    assert blocked["status"]=="blocked"
    assert "缺主数据集" not in team.pm.get(p+"/work").text
    assert get(team.lead,target)["history"][-1]["note"]=="缺主数据集"
    assert post(team.lead,target,rev=blocked["rev"],action="resume",note="已排期")["status"]=="working"
    other=post(team.admin,"/api/projects",code="VAL-3",title="隔离项目")
    assert team.admin.post(f"/api/projects/{other['id']}/tasks",json=data).status_code==404
    post(team.admin,p+"/members",uid=team.ids["reviewer"],grant=False)
    assert "reviewer" in next(t for t in get(team.lead,p+"/work")["tasks"] if t["id"]==task["id"])["unassigned"]


SAMPLE=ROOT/"examples"/"HZN-204"


def current(t,entity,key,actor=None):
    return next(row for row in get(actor or t.lead,t.p+"/work")[entity] if row["id"]==key)


def transfer(t,b,alias="ADSL",raw=None,reference="TR-01",actor=None):
    return (actor or t.dm).post(t.p+f"/batches/{b['id']}/transfers",
        params={"alias":alias,"name":alias+".csv","reference":reference,"rev":b["rev"]},
        content=raw or (SAMPLE/(alias+".csv")).read_bytes(),headers={"content-type":"application/octet-stream"})


def accept(t,row):
    return post(t.lead,t.p+f"/transfers/{row['id']}",action="accept",rev=row["rev"],note="批号、截止日与 SAS 字典核对完成")


def test_transfer_requires_dm_and_explicit_acceptance(team):
    require_live_sas()
    b,req=plan_team(team)
    p=team.p
    team.add("dm")
    task=post(team.lead,p+"/tasks",**assignment(team,b,req))
    assert transfer(team,b).status_code==409
    b=current(team,"batches",b["id"])
    assert transfer(team,b,actor=team.mw).status_code==403
    sent=ok(transfer(team,b))
    assert sent["status"]=="pending"
    assert get(team.mw,p+"/work")["transfers"]==[]
    assert "USUBJID" not in team.dm.get(p+"/work").text
    assert not current(team,"tasks",task["id"])["inputs"]
    assert transfer(team,b).status_code==409
    assert team.dm.post(p+f"/transfers/{sent['id']}",json=dict(action="accept",rev=1,note="自审")).status_code==403
    approved=accept(team,sent)
    assert approved["status"]=="active"
    changes=get(team.dm,p+"/activity")["items"]
    assert [(x["entity"],x["target"],x["label"]) for x in changes]==[
        ("transfer",sent["id"],"验收通过"),("transfer",sent["id"],"提交数据")]
    assert "TR-01" not in str(changes) and sent["sha"] not in str(changes)
    assert not get(team.add("anotherdm","dm"),p+"/activity")["items"]
    assert not any(i["entity"]=="transfer" for i in get(team.mw,p+"/activity")["items"])
    t=current(team,"tasks",task["id"])
    assert t["inputs"]=={"ADSL":sent["fid"]} and t["status"]=="assigned"
    file=get(team.analyst,p)["files"][0]
    assert file["sha"]==approved["sha"] and file["info"]["sas"]["rc"]==0
    assert team.dm.get(p+f"/files/{file['id']}").status_code==403
    updated=current(team,"batches",b["id"])
    assert transfer(team,updated).status_code==409
    changed=(SAMPLE/"ADSL.csv").read_bytes().replace(b",Y,Y,",b",N,Y,",1)
    pending=ok(transfer(team,updated,raw=changed,reference="TR-02"))
    assert current(team,"tasks",task["id"])["pending"]==["ADSL"]
    discarded=post(team.lead,p+f"/transfers/{pending['id']}",rev=1,action="reject",note="传错版本，请重传")
    assert discarded["status"]=="rejected"
    assert current(team,"tasks",task["id"])["inputs"]==t["inputs"]
    assert current(team,"transfers",pending["id"],team.dm)["response"]=="传错版本，请重传"
    b2=post(team.lead,p+"/batches",**(BATCH|dict(code="DRY")))
    again=post(team.lead,p+f"/batches/{b2['id']}/link",rev=b2["rev"],alias="ADSL",fid=file["id"],reference="TR-01")
    assert again["status"]=="pending"
    assert team.lead.post(p+f"/transfers/{again['id']}",json=dict(action="accept",rev=1,note="自审")).status_code==403
    post(team.admin,p+f"/transfers/{again['id']}",action="accept",rev=1,note="复用相同快照")
    b=current(team,"batches",b["id"])
    delta=post(team.lead,p+f"/batches/{b['id']}",rev=b["rev"],source="SAP v2",shell=b["shell"],
               cutoff=b["cutoff"],note="同步变更单 C-1")
    assert delta["source"]=="SAP v2" and current(team,"batches",b2["id"])["source"]==BATCH["source"]


def payload(t,task,**overrides):
    import uuid
    from test_live_sas import CASES
    b=current(t,"batches",task["bid"])
    plan=CASES[task["tool"]][0]|dict(output_id=task["output"],title=task["title"],source=b["source"],
                   population=task["population"],cutoff=b["cutoff"])
    if task["input_key"]:
        plan["dataset_id"]=task["inputs"].get(task["input_key"])
    if task["event_key"]:
        plan["ae_id"]=task["inputs"].get(task["event_key"])
    return dict(rev=task["rev"],key=str(uuid.uuid4()),tid=task["id"],plan=plan|overrides)


def wait_job(t,job):
    import time
    start=time.monotonic()
    while time.monotonic()-start < 135:
        details=get(t.lead,t.p+f"/jobs/{job['id']}")
        if details["status"] not in ("queued","running"):
            return details
        time.sleep(.2)
    pytest.fail("SAS job did not finish")


def test_queue_deduplicates_cancels_and_rechecks_access(team):
    require_live_sas()
    b,req=plan_team(team)
    p=team.p
    t=post(team.lead,p+"/tasks",**assignment(team,b,req,tool="size",primary=None,population="",output="N-1"))
    url=p+"/jobs"
    command=payload(team,t)
    assert team.lead.post(url,json=command).status_code==403
    assert team.analyst.post(url,json=payload(team,t,source="SAP-0")).status_code==409
    first,retry=parallel(lambda:team.analyst.post(url,json=command),lambda:team.analyst.post(url,json=command))
    job=ok(first)
    assert job["id"]==ok(retry)["id"]
    assert team.analyst.post(url,json=command|dict(plan=command["plan"]|dict(sd=1))).status_code==409
    assert team.mw.get(url+f"/{job['id']}").status_code==403
    done=wait_job(team,job)
    assert done["status"]=="done",done
    assert len(get(team.analyst,p)["runs"])==1
    record=get(team.analyst,p+f"/runs/{done['rid']}")
    assert record["result"]["numbers"]["total"]==144
    assert record["control"]["current"] and record["control"]["tid"]==t["id"]
    assert team.analyst.post(p+f"/runs/{done['rid']}/review",json=dict(action="submit")).status_code==409
    assert ok(team.analyst.post(url,json=command))["id"]==done["id"]
    new=current(team,"tasks",t["id"])
    second=post(team.analyst,url,**payload(team,new))
    assert post(team.analyst,url+f"/{second['id']}/cancel",note="口径需重新核对")["status"]=="cancelled"
    t3=current(team,"tasks",t["id"])
    assert t3["status"]=="working" and t3["rid"] is None
    third=post(team.analyst,url,**payload(team,t3))
    post(team.admin,p+"/members",uid=team.ids["analyst"],grant=False)
    assert wait_job(team,third)["status"]=="superseded"
    assert team.analyst.get(url+f"/{third['id']}").status_code==403
    assert get(team.pm,p+"/work")["jobs"]==[]
    assert len(get(team.admin,p)["runs"])==1


def prepare_output(t,**controls):
    batch,item=plan_team(t,**controls)
    t.add("dm")
    task=post(t.lead,t.p+"/tasks",**assignment(t,batch,item))
    batch=current(t,"batches",batch["id"])
    accept(t,ok(transfer(t,batch)))
    return current(t,"tasks",task["id"])


def run_output(t,task):
    job=post(t.analyst,t.p+"/jobs",**payload(t,task))
    done=wait_job(t,job)
    assert done["status"]=="done",done
    return get(t.analyst,t.p+f"/runs/{done['rid']}")


def review_args(t,r,action,note):
    return dict(action=action,rid=r["id"],rev=current(t,"tasks",r["control"]["tid"])["rev"],note=note)


def signoff(t,r):
    from statdesk.data import sha
    proof=post(t.reviewer,t.p+f"/runs/{r['id']}/reproduce")
    return dict(**review_args(t,r,"approve","逐项核对模拟验证记录"),confirmed=True,
                program="受控验证路径 / 独立程序 QCP v1",reference="模拟报告 QC-"+str(r["id"]),
                qc_sha=sha(("simulated qc report "+r["digest"]).encode()),
                compare=proof["id"],resolution="VAL 无未关闭差异")


def approve(t,r):
    url=t.p+f"/tasks/{r['control']['tid']}/review"
    post(t.analyst,url,**review_args(t,r,"submit","检查完成"))
    return post(t.reviewer,url,**signoff(t,r))


def test_requalification_on_replaced_input_and_qc_evidence(team):
    require_live_sas()
    t=prepare_output(team)
    p=team.p
    url=p+f"/tasks/{t['id']}/review"
    first=run_output(team,t)
    assert first["result"]["numbers"]["included"]==[73,73]
    rid=first["id"]
    assert team.mw.get(p+f"/runs/{rid}").status_code==403
    submit=review_args(team,first,"submit","主程自查")
    assert team.admin.post(url,json=submit).status_code==403
    assert post(team.analyst,url,**submit)["status"]=="review"
    missing=review_args(team,first,"approve","未经复核")
    assert team.analyst.post(url,json=missing).status_code==403
    assert team.admin.post(url,json=missing).status_code==403
    assert team.reviewer.post(url,json=missing).status_code==422
    approval=signoff(team,first)
    outcomes=parallel(lambda:team.reviewer.post(url,json=approval),lambda:team.reviewer.post(url,json=approval))
    assert sorted(r.status_code for r in outcomes)==[200,409]
    assert current(team,"tasks",t["id"])["status"]=="approved"
    batch=current(team,"batches",t["bid"])
    changed=(SAMPLE/"ADSL.csv").read_bytes().replace(b",Y,Y,",b",N,Y,",1)
    proposal=ok(transfer(team,batch,raw=changed,reference="TR-02"))
    accept(team,proposal)
    new=current(team,"tasks",t["id"])
    assert new["status"]=="invalidated" and new["rid"] is None
    historical=get(team.lead,p+f"/runs/{rid}")
    assert historical["state"]=="approved" and not historical["control"]["current"]
    entry=next(x for x in get(team.lead,p)["runs"] if x["id"]==rid)
    assert entry["task_id"]==t["id"] and entry["historical"]
    assert team.reviewer.post(url,json=approval|dict(rev=new["rev"])).status_code==409
    assert team.analyst.post(p+"/jobs",json=payload(team,new,dataset_id=t["inputs"]["ADSL"])).status_code==409
    second=run_output(team,new)
    assert second["result"]["numbers"]["included"]==[72,73]
    assert first["digest"]!=second["digest"]
    post(team.analyst,url,**review_args(team,second,"submit","新数据批次"))
    assert team.reviewer.post(url,json=approval|review_args(team,second,"approve","旧复算")).status_code==409
    new_proof=signoff(team,second)
    assert team.reviewer.post(url,json=new_proof|dict(qc_sha=approval["qc_sha"])).status_code==409
    assert post(team.reviewer,url,**new_proof)["rid"]==second["id"]
    assert len(get(team.lead,p+f"/tasks/{t['id']}")["reviews"])==2
    print("Validated ADSL correction",first["result"]["numbers"]["p"],second["result"]["numbers"]["p"])


def publish_args(t,bid):
    work=get(t.lead,t.p+"/work")
    batch=next(r for r in work["batches"] if r["id"]==bid)
    return dict(rev=batch["rev"],versions={str(r["id"]):r["rev"] for r in work["tasks"] if r["bid"]==bid},
                note="按清单确认模拟交付，核对用途与接收人")


def test_handoff_freezes_only_current_outputs_limits_recipients_and_can_be_recalled(team):
    require_live_sas()
    import io,json,zipfile
    from docx import Document
    from statdesk.data import sha
    t=prepare_output(team)
    p=team.p
    bid=t["bid"]
    path=p+f"/batches/{bid}"
    q=publish_args(team,bid)
    assert team.lead.post(path+"/publish",json=q).status_code==409
    r=run_output(team,t)
    base=p+f"/runs/{r['id']}/export/docx"
    assert team.reviewer.get(base).status_code==403
    draft=Document(io.BytesIO(team.analyst.get(base).content))
    assert "禁止交付" in draft.sections[0].footer.paragraphs[0].text
    approve(team,r)
    assert team.lead.post(path+"/publish",json=q).status_code==409
    b=current(team,"batches",bid)
    changed=(SAMPLE/"ADSL.csv").read_bytes().replace(b",Y,Y,",b",N,Y,",1)
    pending=ok(transfer(team,b,raw=changed,reference="COR-08"))
    assert team.lead.post(path+"/publish",json=publish_args(team,bid)).status_code==409
    post(team.lead,p+f"/transfers/{pending['id']}",action="reject",rev=1,note="重复提案已核实")
    q=publish_args(team,bid)
    assert team.pm.post(path+"/publish",json=q).status_code==403
    outcomes=parallel(lambda:team.admin.post(path+"/publish",json=q),lambda:team.lead.post(path+"/publish",json=q))
    assert sorted(r.status_code for r in outcomes)==[200,409]
    frozen=current(team,"batches",bid)
    assert frozen["status"]=="released"
    assert transfer(team,frozen,raw=changed).status_code==409
    assert team.lead.post(p+f"/tasks/{t['id']}",json=dict(rev=current(team,"tasks",t["id"])["rev"],
                          action="reopen",note="错误变更")).status_code==409
    parcel=get(team.mw,p+"/work")["handoffs"][0]
    route=p+f"/handoffs/{parcel['id']}"
    other=team.add("other","mw")
    for c in (other,team.pm,team.dm):
        assert c.get(route+"/download").status_code==403
        assert c.get(route).status_code==403
    info=get(team.mw,route)
    assert info["evidence"]["metrics"]==r["result"]["metrics"]
    assert "qc_sha" not in json.dumps(info) and "program" not in json.dumps(info)
    downloaded=team.mw.get(route+"/download")
    assert sha(downloaded.content)==parcel["sha"]
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as z:
        manifest=json.loads(z.read("manifest.json"))
        assert manifest["digest"]==r["digest"] and manifest["batch"]=="FINAL"
        assert not any(n.endswith((".sas",".log",".csv")) for n in z.namelist())
        assert {".docx",".xlsx",".rtf"}<={Path(n).suffix for n in z.namelist()}
        for name,digest in manifest["files"].items():
            assert sha(z.read(name))==digest
        report=Document(io.BytesIO(z.read("T14.2.1.docx")))
        assert "受控交付" in report.sections[0].footer.paragraphs[0].text
        text=" ".join(cell.text for tb in report.tables for row in tb.rows for cell in row.cells)
        assert "模拟验证记录" not in text and "ADSL.csv" not in text
    cite=dict(rev=1,reference="CSR v0.4",section="11.2 主要终点")
    assert team.mw.post(route+"/uses",json=cite).status_code==409
    query=post(team.mw,route,action="issue",rev=1,note="对引用位置有疑问")
    assert query["status"]=="disputed" and team.mw.get(route+"/download").status_code==409
    back=post(team.lead,route,action="resolve",rev=query["rev"],note="引用位置为 CSR 11.2")
    ack=post(team.mw,route,action="ack",rev=back["rev"],note="签收用于 CSR")
    cite["rev"]=ack["rev"]
    for other in (team.pm,team.reviewer,team.lead):
        assert other.post(route+"/uses",json=cite).status_code==403
    first=post(team.mw,route+"/uses",**cite)
    assert team.mw.post(route+"/uses",json=cite).status_code==409
    cite["rev"]+=1
    assert team.mw.post(route+"/uses",json=cite).status_code==409
    second=post(team.mw,route+"/uses",**dict(cite,section="摘要 表二"))
    lead_copy=get(team.lead,route)
    assert [u["id"] for u in lead_copy["uses"]]==[first["id"],second["id"]]
    assert "CSR v0.4" not in team.pm.get(p+"/work").text
    assert ack["status"]=="acknowledged"
    post(team.admin,p+"/members",uid=team.ids["mw"],grant=False)
    assert team.mw.get(route+"/download").status_code==403
    post(team.admin,p+"/members",uid=team.ids["mw"],grant=True)
    reopened=post(team.lead,path+"/recall",rev=frozen["rev"],note="依新数据更正，撤回副本 REC-01")
    for viewer in (team.mw,team.pm,team.lead):
        visible=get(viewer,p+"/activity")["items"]
        assert any(e["entity"]=="handoff" and e["target"]==parcel["id"] and "召回" in e["label"] for e in visible)
        assert "REC-01" not in str(visible)
    assert not any(e["entity"]=="handoff" for e in get(team.other,p+"/activity")["items"])
    assert reopened["status"]=="open" and team.mw.get(route+"/download").status_code==409
    assert current(team,"tasks",t["id"])["status"]=="invalidated"
    notice=get(team.mw,route)
    assert "evidence" not in notice and notice["status"]=="recalled"
    assert "REC-01" in notice["history"][-1]["note"]
    assert team.mw.post(route+"/uses",json=cite|dict(rev=notice["rev"],section="迟到")).status_code==409
    confirmation=dict(action="confirm_recall",rev=notice["rev"],note="尝试停用")
    assert team.mw.post(route,json=confirmation).status_code==409
    retire=route+f"/uses/{first['id']}/retire"
    close=dict(rev=notice["rev"],note="更正单 MW-001 已移除正文引用")
    assert team.lead.post(retire,json=close).status_code==403
    assert post(team.mw,retire,**close)["closed"]
    assert team.mw.post(retire,json=close).status_code==409
    notice=get(team.mw,route)
    assert sum(bool(x["closed"]) for x in notice["uses"])==1
    blocked=team.lead.post(path+"/publish",json=publish_args(team,bid))
    assert blocked.status_code==409 and "停用" in blocked.json()["error"]
    assert any(x["label"]=="跟踪停用" for x in get(team.lead,"/api/inbox")["items"])
    record=dict(action="offline_recall",rev=notice["rev"],note="线下核销副本",reference="QA-018")
    issuer,other=(team.lead,team.admin) if notice["issuer"]==team.ids["lead"] else (team.admin,team.lead)
    assert other.post(route,json=record).status_code==409
    post(team.admin,p+"/members",uid=team.ids["mw"],grant=False)
    assert issuer.post(route,json=record).status_code==403
    assert other.post(route,json=record|dict(reference="")).status_code==422
    assert team.mw.post(route,json=record).status_code==403
    outcome=post(other,route,**record)
    assert outcome["status"]=="retired"
    assert all(x["closed"] for x in get(team.lead,route)["uses"])
    last=get(team.lead,route)["history"][-1]
    assert "线下" in last["label"] and "QA-018" in last["note"] and last["author"]==get(other,"/api/state")["user"]["name"]
    assert not any(x["label"]=="跟踪停用" for x in get(team.lead,"/api/inbox")["items"])
    post(team.admin,p+"/members",uid=team.ids["mw"],grant=True)
    assert team.mw.get(route+"/download").status_code==409
    assert team.mw.post(route,json=dict(action="confirm_recall",rev=notice["rev"],note="迟到")).status_code==409


def test_triage_across_departments_is_a_proposal_and_never_runs_sas(team):
    p=team.p
    flows=[("mw","请准备 CSR 中的基线特征表和第 12 周 ANCOVA 结果。",["ancova","baseline"]),
           ("pv","按 SOC 和 PT 汇总 TEAE，请另列发生例次。",["ae"]),
           ("dm","请按 USUBJID 查重并检查数据缺失率。",["qc"]),
           ("pm","汇总本周交付进度、阻塞和到期风险。",[])]
    for dept,text,expected in flows:
        c=team.add(dept)
        result=post(c,p+"/triage",text=text)
        assert sorted(result["tools"])==expected
        assert result["department"]==dept and result["next"] and result["checklist"]
        assert result["mode"]==("progress" if dept=="pm" else "proposal")
        assert c.post(p+"/triage",json=dict(text=text,engine=dict(provider="openai",port=11000))).status_code==403
    blocked=post(team.mw,p+"/triage",text="先做生存分析，再做多因素 Cox 回归")
    assert blocked["tools"]==[] and blocked["mode"]=="manual"
    assert not get(team.admin,p+"/work")["requests"] and not get(team.admin,p)["runs"]


def test_triage_bundled_llm_is_local_and_does_not_invent_results(tmp_path):
    import os
    if os.getenv("STATDESK_TEST_LLM")!="1":
        pytest.skip("set STATDESK_TEST_LLM=1 to run the local Qwen model")
    from statdesk.api import create_app
    from statdesk.runtime import MODEL,LocalRuntime
    runtime=LocalRuntime(Path(os.getenv("STATDESK_TEST_RUNTIME",ROOT/".checks"/"local")))
    try:
        with TestClient(create_app(tmp_path/"triage.sqlite3",runtime),base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as c:
            post(c,"/api/setup",name="manager",password=secrets.token_urlsafe(24))
            pid=post(c,"/api/projects",code="AI-DEMO",title="模拟请求")["id"]
            p=f"/api/projects/{pid}"
            for text,tool in [("请按 SOC 和 PT 汇总 TEAE。","ae"),("查重与缺失率质控","qc"),
                              ("基线校正的第十二周 ANCOVA","ancova")]:
                result=post(c,p+"/triage",text=text,engine={"provider":"bundled","model":MODEL})
                print(result["model"],result["suggestion"],result["tools"],flush=True)
                assert MODEL in result["model"] and result["tools"]==[tool]
                assert result["usage"]["completion_tokens"]>0 and "numbers" not in result
            assert not get(c,p+"/work")["requests"]
    finally:
        runtime.stop()


def test_brief_dashboard_and_delegation_exclude_clinical_data_and_withdrawn_tasks(team):
    import io
    from openpyxl import load_workbook
    b,req=plan_team(team)
    p=team.p
    task=post(team.lead,p+"/tasks",**assignment(team,b,req,title="=1+1",due="2020-01-01"))
    assert team.mw.get(p+"/brief").status_code==403
    assert team.mw.get(p+"/brief.xlsx").status_code==403
    brief=get(team.pm,p+"/brief")
    assert brief["batches"][0]["planned"]==1 and brief["batches"][0]["approved"]==0
    assert brief["overdue"]==brief["blocked"]==[task["id"]]
    assert brief["tasks"][0]["risks"]==["待交接数据"]
    assert "body" not in brief and "第 12 周变化量" not in team.pm.get(p+"/brief").text
    assert any(r["target"]==task["id"] and r["entity"]=="task" for r in get(team.analyst,"/api/inbox")["items"])
    wb=load_workbook(io.BytesIO(team.pm.get(p+"/brief.xlsx").content))
    assert "交付清单" in wb.sheetnames and "批次进度" in wb.sheetnames
    assert not any(c.data_type=="f" for sheet in wb for row in sheet for c in row)
    post(team.analyst,p+f"/tasks/{task['id']}",action="block",rev=1,note="内部敏感说明")
    assert get(team.pm,p+"/brief")["blocked"]==[task["id"]]
    replacement=team.add("newwriter","mw")
    route=p+f"/requests/{req['id']}/delegate"
    change=dict(rev=2,uid=team.ids["newwriter"],note="交接单 MW-001")
    assert team.lead.post(route,json=change|dict(uid=team.ids["pm"])).status_code==403
    assert team.pm.post(route,json=change).status_code==403
    assert post(team.lead,route,**change)["uid"]==team.ids["newwriter"]
    assert not get(team.mw,p+"/work")["requests"]
    assert get(replacement,p+"/work")["requests"][0]["id"]==req["id"]
    post(team.lead,p+f"/tasks/{task['id']}",action="withdraw",rev=current(team,"tasks",task["id"])["rev"],note="取消范围")
    summary=get(team.pm,p+"/brief")
    assert summary["batches"][0]["planned"]==0 and summary["batches"][0]["withdrawn"]==1
    assert not summary["blocked"] and not summary["overdue"]
    post(team.admin,p+"/members",uid=team.ids["analyst"],grant=False)
    assert not get(team.analyst,"/api/inbox")["items"]


def complete_practice(team):
    from io import BytesIO
    from openpyxl import load_workbook
    p=team.p
    workbook=load_workbook(BytesIO(team.pm.get(p+"/brief.xlsx").raise_for_status().content))
    assert all("演练" in ws["A1"].value for ws in workbook)
    project=get(team.lead,p+"/work")
    pending=next(t for t in project["transfers"] if t["status"]=="pending")
    accept(team,pending)
    project=get(team.lead,p+"/work")
    for task in project["tasks"]:
        if task["status"]=="blocked":
            post(team.lead,p+f"/tasks/{task['id']}",rev=task["rev"],action="resume",note="ADAE 已验收")
            task=current(team,"tasks",task["id"])
        r=run_output(team,task)
        assert r["result"]["sas"]["rc"]==0
        assert r["result"]["sas"]["training"] is True
        program=team.lead.get(p+f"/runs/{r['id']}/export/sas").raise_for_status().content.decode("utf-8-sig")
        assert "模拟数据" in program
        if task["tool"]=="ancova":
            assert "T14.2.1   /   模拟数据" in program
        if task["tool"]=="ae":
            assert r["result"]["numbers"]["events"]==114
        if task["tool"]=="qc":
            assert r["result"]["numbers"]["duplicates"]==0
        url=p+f"/tasks/{task['id']}"
        post(team.analyst,url+"/review",**review_args(team,r,"submit","模拟主程检查"))
        reference=team.reviewer.get(url+"/numeric.csv?practice=true").raise_for_status().content
        check=ok(team.reviewer.post(url+"/numeric",content=reference,
                 headers={"Content-Type":"application/octet-stream"},
                 params={"rid":r["id"],"rev":current(team,"tasks",task["id"])["rev"]}))
        assert check["status"]=="match" and all(v[-1]=="MATCH" for v in check["rows"])
        args=signoff(team,r)
        post(team.reviewer,url+"/review",**(args|dict(program="verify_training.sas",
             reference="HZN-204 演练数值核对 #"+str(check["id"]),qc_sha=check["archive_sha"])))
        print(task["department"],task["output"],r["result"]["sas"]["procedure"],flush=True)
    pending={b["id"] for b in project["batches"]}
    def ready_batches():
        return {i["target"] for i in get(team.lead,"/api/inbox")["items"] if i["entity"]=="batch"}
    assert ready_batches()==pending
    for b in project["batches"]:
        post(team.lead,p+f"/batches/{b['id']}/publish",**publish_args(team,b["id"]))
        pending.remove(b["id"])
        assert ready_batches()==pending


def test_four_departments_share_batches_not_each_others_results(tmp_path):
    """Rehearse the seeded UI scenario against SAS and verify each audience's projection."""
    from statdesk.training import practice
    require_live_sas()
    with practice(tmp_path) as app,ExitStack() as stack:
        team=SimpleNamespace()
        for role in ("lead","analyst","reviewer","dm","mw","pv","pm"):
            c=stack.enter_context(TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}))
            post(c,"/api/training/switch",role=role)
            setattr(team,role,c)
        pid=get(team.lead,"/api/state")["projects"][0]["id"]
        p=team.p=f"/api/projects/{pid}"
        complete_practice(team)
        expected={"pv":"T14.3.1","mw":"T14.2.1","dm":"QC-01","pm":"DESIGN-01"}
        for dept,output in expected.items():
            actor=getattr(team,dept)
            visible=get(actor,p+"/work")["handoffs"]
            assert len(visible)==(4 if dept=="pm" else 1)
            for h in visible:
                route=p+f"/handoffs/{h['id']}"
                if h["output"]!=output:
                    assert actor.get(route).status_code==403
                    continue
                item=get(actor,route)
                if dept=="pm":
                    assert "evidence" not in item and actor.get(route+"/download").status_code==403
                else:
                    assert item["manifest"]["output"]==output
                    assert item["manifest"]["training"] is True
                    assert item["evidence"]["training"] is True
                    assert item["evidence"]["digest"]==item["manifest"]["digest"]
                    assert actor.get(route+"/download").is_success
                post(actor,route,action="ack",rev=1,note="核对模拟交接单")
        assert sum(b["accepted"] for b in get(team.pm,p+"/brief")["batches"])==4
        safety=get(team.pv,p+"/work")["handoffs"][0]
        sr=p+f"/handoffs/{safety['id']}"
        record=post(team.pv,sr+"/uses",rev=safety["rev"],reference="PV-RECON-v1",section="TEAE 对账")
        batch=get(team.lead,p+f"/batches/{safety['bid']}")
        post(team.lead,p+f"/batches/{batch['id']}/recall",rev=batch["rev"],note="更正数据截止日期")
        post(team.pv,sr+f"/uses/{record['id']}/retire",rev=get(team.pv,sr)["rev"],note="对账表旧版停用")
        assert post(team.pv,sr,action="confirm_recall",rev=get(team.pv,sr)["rev"],note="已通知引用人")["status"]=="retired"
        design=next(b for b in get(team.lead,p+"/work")["batches"] if b["code"]=="DESIGN")
        post(team.lead,p+f"/batches/{design['id']}/recall",rev=design["rev"],note="更正设计假设")
        retired=next(h for h in get(team.pm,p+"/work")["handoffs"] if h["uid"]==get(team.pm,"/api/state")["user"]["id"])
        assert post(team.pm,p+f"/handoffs/{retired['id']}",action="confirm_recall",rev=retired["rev"],note="停止引用")["status"]=="retired"


def test_department_queries_are_targeted_and_hold_signoff_and_issue(team):
    require_live_sas()
    t=prepare_output(team)
    secret="模拟问题，仅指定 DM 和统计团队可见"
    p=team.p
    r=run_output(team,t)
    review=p+f"/tasks/{t['id']}/review"
    post(team.analyst,review,**review_args(team,r,"submit","提交测试"))
    q_url=p+"/queries"
    ask=dict(tid=t["id"],target=team.ids["dm"],topic="data",due=t["due"],note=secret,
             rev=current(team,"tasks",t["id"])["rev"])
    assert team.pm.post(q_url,json=ask).status_code==403
    assert team.analyst.post(q_url,json=ask|dict(target=team.ids["mw"])).status_code==403
    q=post(team.reviewer,q_url,**ask)
    url=q_url+f"/{q['id']}"
    assert get(team.dm,url)["history"][0]["note"]==secret
    assert team.add("secondDm","dm").get(url).status_code==403
    assert secret not in team.pm.get(p+"/work").text
    assert team.mw.get(url).status_code==403
    assert get(team.pm,p+"/brief")["blocked"]==[t["id"]]
    assert any(x["entity"]=="query" for x in get(team.dm,"/api/inbox")["items"])
    approval=signoff(team,r)
    assert team.reviewer.post(review,json=approval).status_code==409
    response=dict(action="answer",note="已核对传输批号，无需更正",rev=q["rev"])
    assert team.lead.post(url,json=response).status_code==403
    reply=post(team.dm,url,**response)
    assert team.dm.post(url,json=response).status_code==409
    close=dict(action="resolve",rev=reply["rev"],note="核对一致",impact="none")
    assert team.dm.post(url,json=close).status_code==403
    assert post(team.lead,url,**close)["status"]=="resolved"
    post(team.reviewer,review,**(approval|review_args(team,r,"approve","问题已关闭")))
    check2=post(team.lead,q_url,**(ask|dict(rev=current(team,"tasks",t["id"])["rev"])))
    assert team.lead.post(p+f"/batches/{t['bid']}/publish",json=publish_args(team,t["bid"])).status_code==409
    route=q_url+f"/{check2['id']}"
    post(team.admin,p+"/members",uid=team.ids["dm"],grant=False)
    sent=post(team.lead,route,rev=1,action="handover",note="临时交接",target=team.ids["secondDm"])
    post(team.secondDm,route,rev=sent["rev"],action="answer",note="需修订输出")
    post(team.lead,route,rev=sent["rev"]+1,action="resolve",impact="rerun",note="修订口径")
    result=current(team,"tasks",t["id"])
    assert result["status"]=="invalidated" and result["rid"] is None


def test_package_check_and_trace_export_reject_corruption(team,app):
    require_live_sas()
    from statdesk import storage
    import zipfile,io,json
    from statdesk.data import sha
    t=prepare_output(team)
    r=run_output(team,t)
    approve(team,r)
    p=team.p
    post(team.lead,p+f"/batches/{t['bid']}/publish",**publish_args(team,t["bid"]))
    route=p+"/trace"
    assert team.pm.get(route).status_code==403
    assert team.reviewer.get(route).status_code==403
    assert team.analyst.get(route).status_code==403
    assert team.dm.get(route).status_code==403
    report=team.lead.get(route)
    assert report.is_success,report.text[:120]
    with zipfile.ZipFile(io.BytesIO(report.content)) as z:
        manifest=json.loads(z.read("manifest.json"))
        assert manifest["project"]=="VAL-2" and manifest["checked"]["runs"]==2
        assert manifest["checked"]["parcels"]==1 and manifest["checked"]["quality"]==1
        assert all(sha(z.read(name))==digest for name,digest in manifest["files"].items())
        index=json.loads(z.read("runs.json"))
        assert index[0]["digest"]==r["digest"]
        assert all("result" not in row and "plan" not in row for row in index)
        assert not any(b'HZN-001' in z.read(name) for name in z.namelist())
        assert "sessions.json" not in z.namelist()
        assert "password" not in z.read("people.json").decode()
    hid=get(team.mw,p+"/work")["handoffs"][0]["id"]
    with storage.connect(app.state.path) as db:
        db.execute("UPDATE parcels SET content=? WHERE hid=?",(b"wrong",hid))
    assert team.lead.get(route).status_code==409
    assert team.mw.get(p+f"/handoffs/{hid}/download").status_code==409


def test_bulk_plan_dry_run_is_versioned_atomic_and_audited(team):
    from io import BytesIO
    from openpyxl import load_workbook
    b,r=plan_team(team)
    url=team.p+f"/requests/{r['id']}/tasks.xlsx?bid={b['id']}"
    assert team.pm.get(url).status_code==403
    response=team.lead.get(url)
    assert response.status_code==200
    book=load_workbook(BytesIO(response.content))
    sheet=book.active
    assert sheet["B2"].value==r["title"]
    sheet["A2"]="t14.2.1"
    sheet["D2"]="FAS"
    sheet["E2"]="ADSL"
    sheet["G2"]="analyst"
    sheet["H2"]="reviewer"
    sheet.append(["T14.2.1","基线特征","baseline","FAS","ADSL",None,"analyst","reviewer",r["due"],"normal"])

    def raw():
        target=BytesIO()
        book.save(target)
        return target.getvalue()

    def send(body,confirmed="",actor=None):
        return (actor or team.lead).post(url+("&confirm="+confirmed if confirmed else ""),
            content=body,headers={"content-type":"application/octet-stream"})

    assert send(raw(),actor=team.analyst).status_code==403
    dup=send(raw())
    assert dup.status_code==409 and "3" in dup.json()["error"]
    sheet["A3"]="T14.1.1"
    sheet["H3"]="analyst"
    assert send(raw()).status_code==422
    sheet["H3"]="reviewer"
    sheet["G3"]="=LOWER(A2)"
    assert send(raw()).status_code==400
    sheet["G3"]="analyst"
    body=raw()
    check=ok(send(body))
    assert [i["output"] for i in check["rows"]]==["T14.2.1","T14.1.1"]
    sheet["A3"]="T14.1.2"
    assert send(raw(),check["sha"]).status_code==409
    assert not get(team.lead,team.p+"/work")["tasks"]
    a,c=parallel(lambda:send(body,check["sha"]),lambda:send(body,check["sha"],team.admin))
    assert sorted([a.status_code,c.status_code])==[200,409]
    w=get(team.lead,team.p+"/work")
    assert len(w["tasks"])==2 and w["batches"][0]["rev"]==b["rev"]+1
    assert w["requests"][0]["status"]=="accepted" and w["requests"][0]["rev"]==r["rev"]+1
    history=get(team.lead,team.p+f"/batches/{b['id']}")["history"]
    assert check["sha"] in history[-1]["note"]
    assert send(body).status_code==409


def test_portfolio_is_scoped_tracks_other_projects_and_distinguishes_due_from_ready(team):
    b,r=plan_team(team)
    p=team.p
    post(team.lead,p+"/tasks",**assignment(team,b,r,due="2020-01-01"))
    url="/api/portfolio"
    for actor in (team.mw,team.analyst,team.reviewer):
        assert actor.get(url).status_code==403
    before=get(team.pm,url)
    assert len(before["projects"])==1
    assert before["projects"][0]["overdue"]==before["projects"][0]["blocked"]==1
    assert "待交接数据" in get(team.pm,p+"/brief")["tasks"][0]["risks"]
    pid=post(team.admin,"/api/projects",code="VAL-X",title="内部项目")["id"]
    alt=f"/api/projects/{pid}"
    for role in ("lead","mw","analyst","reviewer"):
        post(team.admin,alt+"/members",uid=team.ids[role],grant=True)
    other=post(team.lead,alt+"/batches",**BATCH)
    req=request(team.mw,alt,body="独立说明勿共享")
    task=post(team.lead,alt+"/tasks",**assignment(team,other,req))
    assert get(team.pm,url)==before
    assert get(team.pm,p+"/work/version")["inbox"]==get(team.pm,"/api/inbox")["revision"]
    post(team.admin,alt+"/members",uid=team.ids["pm"],grant=True)
    token=get(team.pm,p+"/work/version")
    projects=get(team.pm,url)
    assert len(projects["projects"])==2 and "独立说明" not in str(projects) and "FAS" not in str(projects)
    assert next(x for x in projects["people"] if x["name"]=="analyst")["primary"]==2
    assert next(x for x in projects["people"] if x["name"]=="reviewer")["review"]==2
    post(team.analyst,alt+f"/tasks/{task['id']}",action="block",rev=1,note="详细情况只共享给统计团队")
    now=get(team.pm,p+"/work/version")
    assert now["revision"]==token["revision"] and now["inbox"]!=token["inbox"]
    assert any(i["pid"]==pid and i["label"]=="协调阻塞" for i in get(team.pm,"/api/inbox")["items"])
    post(team.admin,alt+"/members",uid=team.ids["pm"],grant=False)
    assert get(team.pm,url)==before


@pytest.mark.parametrize("route",["/work","/work/version","/brief","/brief.xlsx","/inbox","/portfolio"])
def test_schedule_change_during_read_keeps_one_revision(team,monkeypatch,route):
    """Commit a real PM edit between reading the revision and assembling the rows."""
    from io import BytesIO
    from openpyxl import load_workbook
    from statdesk import reporting,work
    b,r=plan_team(team)
    p=team.p
    t=post(team.lead,p+"/tasks",**assignment(team,b,r))
    target=p+f"/tasks/{t['id']}"
    module=work if route.startswith("/work") else reporting
    hook="project_updates" if route=="/inbox" else "revision"
    read=getattr(module,hook)
    before=get(team.pm,p+"/work/version")
    new_date="2027-04-15"

    def after_version(*args):
        version=read(*args)
        monkeypatch.setattr(module,hook,read)
        post(team.pm,target,rev=t["rev"],action="schedule",note="调整交付安排",due=new_date,priority="high")
        return version

    monkeypatch.setattr(module,hook,after_version)
    if route=="/brief.xlsx":
        response=team.lead.get(p+route).raise_for_status()
        assert f"_v{before['revision']}.xlsx" in response.headers["content-disposition"]
        book=load_workbook(BytesIO(response.content))
        assert book.worksheets[1]["H2"].value==t["due"]
    elif route=="/work/version":
        assert get(team.lead,p+route)=={**before,"uid":team.ids["lead"]}
    elif route=="/inbox":
        inbox=get(team.analyst,"/api/inbox")
        assert inbox["revision"]==before["inbox"]
        assert next(i["due"] for i in inbox["items"] if i["entity"]=="task")==t["due"]
    else:
        data=get(team.lead,("/api" if route=="/portfolio" else p)+route)
        if route=="/portfolio":
            data=data["projects"][0]
        assert data["revision"]==before["revision"]
        assert (data["due"] if route=="/portfolio" else data["tasks"][0]["due"])==t["due"]
    refreshed=get(team.lead,p+"/work")
    assert refreshed["revision"]>before["revision"]
    assert refreshed["tasks"][0]["due"]==new_date


def test_progress_export_rechecks_membership_before_returning_workbook(team,monkeypatch):
    from openpyxl import Workbook
    team.add("pm")
    save=Workbook.save

    def revoke(*args):
        save(*args)
        post(team.admin,team.p+"/members",uid=team.ids["pm"],grant=False)

    monkeypatch.setattr(Workbook,"save",revoke)
    assert team.pm.get(team.p+"/brief.xlsx").status_code==403


def test_batch_controls_are_visible_to_statistics_and_locked_even_when_amending(team):
    b,_=plan_team(team,require_numeric=True,separate_signer=True)
    url=team.p+f"/batches/{b['id']}"
    assert b["require_numeric"] and b["separate_signer"]
    assert "require_numeric" not in get(team.pm,team.p+"/work")["batches"][0]
    change=dict(rev=b["rev"],source="SAP v2",shell=b["shell"],cutoff=b["cutoff"],note="方案更新")
    assert team.lead.post(url,json=change|{"require_numeric":False}).status_code==422
    assert team.admin.post(url,json=change|{"separate_signer":False}).status_code==422
    post(team.lead,url,**change)
    revised=get(team.reviewer,url)
    assert revised["require_numeric"] and revised["separate_signer"]
    assert "数值" in revised["history"][0]["note"] and "签发" in revised["history"][0]["note"]
    standard=post(team.lead,team.p+"/batches",**(BATCH|{"code":"DRY"}))
    assert not standard["separate_signer"] and not standard["require_numeric"]


def test_separate_signer_batch_disallows_lead_who_reviewed_it(team,app):
    from statdesk import storage
    require_live_sas()
    t=prepare_output(team,separate_signer=True)
    t=post(team.lead,team.p+f"/tasks/{t['id']}",action="reassign",owner=t["owner"],
           reviewer=team.ids["lead"],rev=t["rev"],note="由负责人独立复核，另指定签发人")
    team.reviewer=team.lead
    r=run_output(team,current(team,"tasks",t["id"]))
    assert approve(team,r)["status"]=="approved"
    path=team.p+f"/batches/{t['bid']}/publish"
    plan=publish_args(team,t["bid"])
    for actor,eligible in [(team.lead,False),(team.admin,True)]:
        pending=[i["target"] for i in get(actor,"/api/inbox")["items"] if i["entity"]=="batch"]
        assert (t["bid"] in pending)==eligible
    assert team.lead.post(path,json=plan).status_code==403
    assert not get(team.mw,team.p+"/work")["handoffs"]
    assert post(team.admin,path,**plan)["status"]=="released"
    receipt,=get(team.mw,team.p+"/work")["handoffs"]
    assert team.lead.get(team.p+"/trace").is_success
    with storage.connect(app.state.path) as db:
        db.execute("UPDATE handoffs SET issuer=? WHERE id=?",(team.ids["lead"],receipt["id"]))
    assert team.lead.get(team.p+"/trace").status_code==409


def test_external_qc_uses_sas_and_stops_approval_for_an_unresolved_difference(team,app,monkeypatch,tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from statdesk import numeric
    import csv
    import io
    import zipfile
    from statdesk.data import sha
    from statdesk import storage
    require_live_sas()
    t=prepare_output(team,require_numeric=True)
    r=run_output(team,t)
    p=team.p
    rid=r["id"]
    url=p+f"/tasks/{t['id']}"
    post(team.analyst,url+"/review",**review_args(team,r,"submit","交叉核对"))
    actor=team.reviewer
    approval=signoff(team,r)
    refusal=actor.post(url+"/review",json=approval)
    assert refusal.status_code==409 and "数值" in refusal.json()["error"]
    template=url+"/numeric.csv"
    raw=actor.get(template).raise_for_status().content
    rows=list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    assert rows[0]==["key","value","run_digest"]
    assert len(rows)==8 and all(row[1]=="" and row[2]==r["digest"] for row in rows[1:])
    assert team.analyst.get(template).status_code==403 and team.mw.get(template).status_code==403
    assert actor.get(template+"?practice=true").status_code==403

    def upload(content,who=actor,rev=None):
        return who.post(url+"/numeric",params=dict(rid=rid,rev=rev or current(team,"tasks",t["id"])["rev"]),
                        headers={"Content-Type":"application/octet-stream"},content=content)
    assert upload(raw).status_code==422
    # Published reference numbers used as a controlled fixture. Reverse the key order.
    def qc_file():
        return ("key,value,run_digest\n"+"".join(
            f"{k},{r['result']['numbers'][k]},{r['digest']}\n" for k,_,_ in rows[:0:-1])).encode()
    correct=qc_file()
    assert upload(correct,team.lead).status_code==403
    assert upload(correct.replace(r["digest"].encode(),b"0"*64)).status_code==409
    assert upload(correct.replace(b"df,",b"p,")).status_code==422
    assert upload(correct.replace(b"df,143",b"df,=143")).status_code==422
    assert upload(correct+b"age,1,x\n").status_code==422
    assert upload(correct,rev=1).status_code==409
    assert get(actor,url)["numeric"]==[]
    with monkeypatch.context() as m:
        m.setenv("STATDESK_SAS_EXE",str(tmp_path/"no-SAS.exe"))
        assert upload(correct).status_code==503
    assert get(actor,url)["numeric"][0]["status"]=="failed"
    changed=correct.replace(b"df,143",b"df,142")
    first=ok(upload(changed))
    assert first["status"]=="mismatch" and first["source_sha"]==sha(changed)
    assert len(first["rows"])==7 and [x[0] for x in first["rows"] if x[-1]=="DIFF"]==["df"]
    assert first["job"] and first["archive_sha"]
    approval.update(rev=current(team,"tasks",t["id"])["rev"])
    assert actor.post(url+"/review",json=approval).status_code==409
    original=numeric.compare
    entered,release=Event(),Event()
    def delayed(*args):
        entered.set()
        assert release.wait(30)
        return original(*args)
    with ThreadPoolExecutor(max_workers=1) as executor,monkeypatch.context() as m:
        m.setattr(numeric,"compare",delayed)
        worker=executor.submit(upload,correct)
        try:
            assert entered.wait(20)
            assert actor.post(url+"/review",json=approval).status_code==409
            assert upload(correct).status_code==409
        finally:
            release.set()
        second=ok(worker.result(timeout=150))
    assert second["status"]=="match" and all(x[-1]=="MATCH" for x in second["rows"])
    path=url+f"/numeric/{second['id']}"
    assert team.mw.get(path).status_code==403
    blob=team.lead.get(path).raise_for_status().content
    assert sha(blob)==second["archive_sha"]
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        assert b"proc compare" in z.read("analysis.sas").lower()
        assert b"SD_NUMERIC SYSINFO=0" in z.read("analysis.log")
        assert b"df" in z.read("checks.tsv")
    assert actor.post(url+"/review",json=approval).status_code==409
    approval.update(rev=current(team,"tasks",t["id"])["rev"])
    assert post(actor,url+"/review",**approval)["status"]=="approved"
    assert upload(correct).status_code==409
    details=get(team.lead,url)
    assert [v["status"] for v in details["numeric"]]==["match","mismatch","failed"]
    assert details["reviews"][0]["numeric_id"]==second["id"]
    with storage.connect(app.state.path) as db:
        db.execute("UPDATE numeric_checks SET archive=? WHERE id=?",(b"damaged",second["id"]))
    assert team.lead.get(path).status_code==409
    assert team.lead.get(p+"/trace").status_code==409
    assert team.lead.post(p+f"/batches/{t['bid']}/publish",json=publish_args(team,t["bid"])).status_code==409
