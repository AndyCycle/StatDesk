"""An explicitly confirmed output list must match the batch at the instant of issue."""
from io import BytesIO
import json
from zipfile import ZipFile

from conftest import require_live_sas
from test_team import (build_team as build_team, approve, assignment, current, get, ok, parallel, plan_team, post,
                       prepare_output, publish_args, request, run_output)


def item(req,code,tool="ancova"):
    return {"iid":req["id"],"request_rev":req["rev"],"output":code,"tool":tool}


def test_scope_requirement_can_be_locked_when_a_batch_is_opened(team):
    p,c=team.p,team.admin
    b=post(c,p+"/batches",code="LOCKED",source="SAP-03",shell="TFL-5",cutoff="2027-01-01",require_scope=True)
    url=p+f"/batches/{b['id']}"
    assert get(c,p+"/work")["batches"][0]["scope"]["pending"]
    assert "核对交付范围" in [x["label"] for x in get(c,"/api/inbox")["items"]]
    check=c.post(url+"/publish",json={"rev":1,"versions":{},"note":"签发"})
    assert check.status_code==409 and "清单" in check.text
    r=request(c,p)
    confirmed=post(c,url+"/scope",rev=1,versions={},items=[item(r,"T14.2.1")],note="确认范围")
    assert not confirmed["pending"] and confirmed["differences"][0]["issue"]=="missing"


def test_confirmed_scope_finds_unplanned_missing_and_reassigned_outputs(team):
    b,r=plan_team(team)
    p=team.p
    url=p+f"/batches/{b['id']}"
    scope=url+"/scope"
    def save(entries,note="本地受控表壳核对"):
        return post(team.lead,scope,**(publish_args(team,b["id"])|dict(items=entries,note=note)))
    def publish(code):
        response=team.lead.post(url+"/publish",json=publish_args(team,b["id"]))
        assert response.status_code==409 and code in response.text
    one=item(r,"T14.2.1")
    two=item(r,"t14.2.2","welch")
    saved=save([one,two])
    assert [x["output"] for x in saved["differences"]]==["T14.2.1","T14.2.2"]
    assert saved["basis_changed"] is False
    assert not get(team.mw,p+"/work")["batches"]
    assert post(team.lead,p+"/tasks",**assignment(team,current(team,"batches",b["id"]),r))["rev"]==1
    pub=get(team.pm,p+"/work")
    assert "本地受控表壳核对" not in str(pub) and b["source"] not in str(pub)
    assert [d["issue"] for d in pub["batches"][0]["scope"]["differences"]]==["missing"]
    publish("T14.2.2")
    r=current(team,"requests",r["id"])
    post(team.lead,p+"/tasks",**assignment(team,current(team,"batches",b["id"]),r,output="T14.2.2",tool="baseline"))
    b=current(team,"batches",b["id"])
    assert b["scope"]["differences"][0]["issue"]=="mismatch"
    publish("T14.2.2")
    r=current(team,"requests",r["id"])
    assert save([item(r,"T14.2.2","baseline")])["differences"][0]["issue"]=="extra"
    entries=[item(r,"T14.2.1"),item(r,"T14.2.2","baseline")]
    assert not save(entries)["differences"]
    publish("复核")
    team.add("successor","mw")
    post(team.lead,p+f"/requests/{r['id']}/delegate",rev=r["rev"],uid=team.ids["successor"],note="转交")
    changes=current(team,"batches",b["id"])["scope"]["differences"]
    assert [x["issue"] for x in changes]==["recipient","recipient"]
    publish("T14.2.1")
    r=current(team,"requests",r["id"])
    assert not save([item(r,"T14.2.1"),item(r,"T14.2.2","baseline")])["differences"]
    b=current(team,"batches",b["id"])
    post(team.lead,url,rev=b["rev"],note="更新表壳",shell="TFL v4",source=b["source"],cutoff=b["cutoff"])
    assert current(team,"batches",b["id"])["scope"]["basis_changed"]
    publish("依据")
    with ZipFile(BytesIO(team.lead.get(p+"/trace").content)) as z:
        records=json.loads(z.read("batch_scopes.json"))
        assert len(records)==4 and records[0]["shell"]=="TFL v3"


def test_supplements_after_confirmation_require_rechecking_even_if_tasks_match(team):
    b,r=plan_team(team)
    p,lead=team.p,team.lead
    url=p+f"/batches/{b['id']}"
    req=p+f"/requests/{r['id']}"
    post(lead,url+"/scope",**publish_args(team,b["id"]),items=[item(r,"T14.2.1")])
    query=post(lead,req,rev=r["rev"],action="clarify",note="还有其他交付物吗？")
    r=post(team.mw,req,rev=query["rev"],action="reply",note="另加 T14.1.1 基线表，排期同前。")
    post(lead,p+"/tasks",**assignment(team,current(team,"batches",b["id"]),r))
    diff=current(team,"batches",b["id"])["scope"]["differences"]
    assert diff==[{"output":"T14.2.1","issue":"supplement"}]
    response=lead.post(url+"/publish",json=publish_args(team,b["id"]))
    assert response.status_code==409 and "补充" in response.text
    r=current(team,"requests",r["id"])
    saved=post(lead,url+"/scope",**publish_args(team,b["id"]),items=[item(r,"T14.2.1"),item(r,"T14.1.1","baseline")])
    assert saved["differences"]==[{"output":"T14.1.1","issue":"missing"}]
    post(lead,p+"/tasks",**assignment(team,current(team,"batches",b["id"]),r,output="T14.1.1",tool="baseline"))
    assert not current(team,"batches",b["id"])["scope"]["differences"]


def test_scope_permissions_versions_collisions_and_interleaved_edits(team):
    b,r=plan_team(team)
    url=team.p+f"/batches/{b['id']}/scope"
    one=item(r,"T14.2.1")
    data=publish_args(team,b["id"])|dict(items=[one])
    send=lambda c,**kw:c.post(url,json=data|kw)
    assert send(team.pm).status_code==send(team.analyst).status_code==403
    assert send(team.lead,items=[]).status_code==422
    assert send(team.lead,items=[one,item(r,"t14.2.1")]).status_code==422
    assert send(team.lead,items=[one|dict(request_rev=42)]).status_code==409
    assert send(team.lead,versions={"3":2}).status_code==409
    dm=team.add("dm")
    wrong=request(dm,team.p,tool="qc",body="核查唯一性")
    assert send(team.lead,items=[item(wrong,"T14.1.1")]).status_code==422
    results=parallel(lambda:send(team.lead),lambda:send(team.admin))
    assert sorted(r.status_code for r in results)==[200,409]
    assert send(team.lead).status_code==409
    assert current(team,"batches",b["id"])["scope"]["items"][0]["output"]=="T14.2.1"


def test_approved_output_alone_cannot_release_an_incomplete_batch(team):
    require_live_sas()
    from openpyxl import load_workbook
    t=prepare_output(team)
    approve(team,run_output(team,t))
    p,bid=team.p,t["bid"]
    url=p+f"/batches/{bid}"
    lead=team.lead
    r=current(team,"requests",t["iid"])
    planned=item(r,t["output"])
    post(lead,url+"/scope",**publish_args(team,bid),items=[planned,item(r,"T14.1.9","baseline")])
    stale=publish_args(team,bid)
    assert lead.post(url+"/publish",json=stale).status_code==409
    inbox=[i["label"] for i in get(lead,"/api/inbox")["items"]]
    assert "核对交付范围" in inbox and "核对签发" not in inbox
    assert not get(team.mw,p+"/work")["handoffs"]
    assert "scope" not in get(team.mw,p+"/work")["batches"][0]
    summary=get(team.pm,p+"/brief")["batches"][0]
    assert summary["expected"]==2 and summary["planned"]==summary["approved"]==1
    assert summary["scope_issues"]==["T14.1.9 缺少输出"]
    wb=load_workbook(BytesIO(team.pm.get(p+"/brief.xlsx").content))
    assert wb["范围核对"]["B2"].value=="T14.1.9 缺少输出"
    saved=post(lead,url+"/scope",**(stale|dict(note="经批准第二张输出改在下个批次交付",items=[planned])))
    assert not saved["differences"]
    assert lead.post(url+"/publish",json=stale).status_code==409
    latest=publish_args(team,bid)
    ok(lead.post(url+"/publish",json=latest))
    assert len(get(team.mw,p+"/work")["handoffs"])==1
    assert lead.post(url+"/scope",json=latest|dict(items=[planned])).status_code==409
    successor=team.add("successor","mw")
    post(lead,p+f"/requests/{r['id']}/delegate",rev=r["rev"],uid=team.ids["successor"],note="下一轮由新同事对接")
    assert not get(team.pm,p+"/brief")["batches"][0]["scope_issues"]
    assert not get(successor,p+"/work")["tasks"]
    assert get(team.mw,p+"/work")["tasks"][0]["applicant"]==team.ids["mw"]
    assert post(team.mw,p+"/triage",text="哪些表待签收？")["progress"]["tasks"][0]["id"]==t["id"]
    assert not post(successor,p+"/triage",text="项目进度")["progress"]["tasks"]
