"""Opt-in acceptance exercise using real TLS clients, live PostgreSQL and licensed SAS."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import secrets
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from statdesk.data import sha
from statdesk.sas_engine import execute
from test_register import register, send as import_tickets, ROW
from test_team import (BATCH, SAMPLE, accept, assignment, current, get, ok, parallel, post,
                       publish_args, request, review_args, run_output, transfer)


def independent_check(folder,numbers):
    original=folder/"ADSL.csv"
    original.write_bytes((SAMPLE/"ADSL.csv").read_bytes())
    program=(SAMPLE/"verify_ancova.sas").read_text(encoding="utf-8")
    code=f"filename adslcsv '{original}' encoding='utf-8';\n{program}\n%step(independent);"
    code+="""
data _null_;
 set independent;
 if upcase(variable)='ACTIVE';
 residual=&rows-3;
 file 'extra.tsv' dsd dlm='09'x;
 put residual tValue :best32.;
run;
%step(extra);
"""
    report,extra=execute([],lambda _:code,lambda work:
                         ((work/"qc_ancova.tsv").read_bytes(),(work/"extra.tsv").read_bytes()))
    n,nt,*results=report.decode("utf-8-sig").strip().split("\t")
    assert (n,nt)==("146","73") and numbers["included"]==[73,73]
    values=dict(zip(["difference","se","lower","upper","p"],results,strict=True))
    values["df"],values["t"]=extra.decode("utf-8-sig").strip().split("\t")
    for key,value in values.items():
        assert float(value)==pytest.approx(numbers[key],abs=1e-10)
    return sha(report),values


def review_independently(team,tid,run,tmp_path):
    p=team.p
    rid=run["id"]
    route=p+f"/tasks/{tid}/review"
    post(team.analyst,route,**review_args(team,run,"submit","模拟交付自查"))
    repeat=post(team.reviewer,p+f"/runs/{rid}/reproduce")
    assert repeat["result"]["sas"]["compared"]
    checksum,values=independent_check(tmp_path,run["result"]["numbers"])
    independent=("key,value,run_digest\n"+"".join(
                  f"{k},{value},{run['digest']}\n" for k,value in values.items())).encode()
    checked=ok(team.reviewer.post(p+f"/tasks/{tid}/numeric",
               params={"rid":rid,"rev":current(team,"tasks",tid)["rev"]},
               headers={"Content-Type":"application/octet-stream"},content=independent))
    assert checked["status"]=="match" and len(checked["rows"])==7
    post(team.reviewer,route,**review_args(team,run,"approve","独立程序符合预期"),
         confirmed=True,compare=repeat["id"],program="HZN-204 / verify_ancova.sas",
         reference="独立验证 qc_ancova.tsv",qc_sha=checksum,resolution="范围、两组人数和七个模型统计量一致")
    reviewed=get(team.lead,p+f"/tasks/{tid}")["reviews"]
    assert len(reviewed)==1 and reviewed[0]["qc_sha"]==checksum and reviewed[0]["numeric_id"]==checked["id"]
    return reviewed[0]


def member_session(stack,admin,address,trust,p,role,name):
    # Expire idle sockets before the listener's five-second keep-alive deadline.
    actor=stack.enter_context(httpx.Client(base_url=address,verify=trust,trust_env=False,timeout=280,
                 limits=httpx.Limits(keepalive_expiry=2),
                 headers={"Origin":address,"x-statdesk":"1"}))
    initial=secrets.token_urlsafe(24)
    uid=post(admin,"/api/accounts",name=name,role=role,password=initial)["id"]
    post(admin,p+"/members",uid=uid,grant=True)
    post(actor,"/api/login",name=name,password=initial)
    assert actor.get(p).status_code==403
    post(actor,"/api/password",current=initial,password=secrets.token_urlsafe(24))
    assert get(actor,"/api/state")["user"]["id"]==uid
    return actor,uid


def exercise_team(admin,address,trust,pid,tmp_path):
    p=f"/api/projects/{pid}"
    team=SimpleNamespace(p=p,ids={})
    roles=("lead","analyst","reviewer","dm","mw","pv","pm")
    partners={"dm":"qc","mw":"ancova","pv":"ae","pm":"size"}
    with ExitStack() as stack:
        for role in roles:
            actor,team.ids[role]=member_session(stack,admin,address,trust,p,role,role)
            setattr(team,role,actor)
        # Four independent writes and three reads start at one barrier.
        gate=Barrier(len(roles),timeout=15)
        keys={role:str(uuid4()) for role in partners}
        def participate(role):
            actor=getattr(team,role)
            gate.wait()
            if role in partners:
                return request(actor,p,key=keys[role],tool=partners[role],title=role+" 模拟任务",body=role+" 仅限本申请正文")
            return get(actor,p+"/work")
        with ThreadPoolExecutor(max_workers=len(roles)) as pool:
            responses=dict(zip(roles,pool.map(participate,roles),strict=True))
        # Simulate a user resending the same form after a missing receipt.
        replay=request(team.mw,p,key=keys["mw"],tool="ancova",title="mw 模拟任务",body="mw 仅限本申请正文")
        assert replay==responses["mw"]
        assert len(get(team.lead,p+"/work")["requests"])==4
        assert len(get(team.pm,p+"/work")["requests"])==4
        assert len(get(team.mw,p+"/work")["requests"])==1
        assert team.pv.get(p+f"/requests/{responses['mw']['id']}").status_code==403
        assert "mw 仅限本申请正文" not in team.pm.get(p+"/work").text
        assert not get(team.mw,p)["files"]

        b=post(team.lead,p+"/batches",**BATCH,require_numeric=True,separate_signer=True,require_scope=True)
        assert b["require_numeric"] and b["separate_signer"]
        body=assignment(team,b,responses["mw"])
        url=p+"/tasks"
        a,c=parallel(lambda:team.lead.post(url,json=body),lambda:admin.post(url,json=body))
        assert sorted([a.status_code,c.status_code])==[201,409]
        tid=ok(a if a.is_success else c)["id"]
        assert len(get(team.pm,p+"/brief")["tasks"])==1
        b=current(team,"batches",b["id"])
        accept(team,ok(transfer(team,b)))
        task=current(team,"tasks",tid)
        run=run_output(team,task)
        rid=run["id"]
        assert team.mw.get(p+f"/runs/{rid}").status_code==403
        review_independently(team,tid,run,tmp_path)
        assert team.lead.post(p+f"/batches/{b['id']}/publish",json=publish_args(team,b["id"])).status_code==409
        r=current(team,"requests",task["iid"])
        checked=post(team.lead,p+f"/batches/{b['id']}/scope",**publish_args(team,b["id"]),
                     items=[dict(iid=r["id"],request_rev=r["rev"],output=task["output"],tool=task["tool"])])
        assert not checked["differences"]
        post(team.lead,p+f"/batches/{b['id']}/publish",**publish_args(team,b["id"]))
        handoff=get(team.mw,p+"/work")["handoffs"][0]
        receipt=p+f"/handoffs/{handoff['id']}"
        assert sha(team.mw.get(receipt+"/download").raise_for_status().content)==handoff["sha"]
        due=post(team.pm,p+"/triage",text="哪些输出待签收？")["progress"]
        assert [t["id"] for t in due["tasks"]]==[tid]
        cursor=get(team.mw,p+"/activity")["items"][0]["id"]
        for actor in (team.dm,team.pv,team.pm,team.analyst,team.reviewer):
            assert actor.get(receipt+"/download").status_code==403
        ack=post(team.mw,receipt,action="ack",rev=handoff["rev"],note="模拟章节已核实")
        ref=post(team.mw,receipt+"/uses",rev=ack["rev"],reference="CSR v0.4",section="11.2 主要终点")
        assert get(team.lead,receipt)["uses"]==[ref]
        assert team.pm.get(receipt).status_code==403
        assert ref["reference"] not in team.pm.get(p+"/brief").text
        assert post(team.pm,p+"/triage",text="哪些输出待签收？")["progress"]["tasks"]==[]
        assert get(team.pm,p+"/brief")["batches"][0]["accepted"]==1
        frozen=current(team,"batches",b["id"])
        post(team.lead,p+f"/batches/{b['id']}/recall",rev=frozen["rev"],note="模拟修订，旧版撤回")
        rev=get(team.mw,receipt)["rev"]
        assert team.mw.get(receipt+"/download").status_code==409
        assert team.mw.post(receipt,json=dict(action="confirm_recall",rev=rev,note="仍有引用")).status_code==409
        post(team.mw,receipt+f"/uses/{ref['id']}/retire",rev=rev,note="已撤下旧版引用")
        post(team.mw,receipt,action="confirm_recall",rev=rev+1,note="历史副本已回收")
        assert get(team.lead,receipt)["status"]=="retired"
        assert post(team.mw,p+"/activity/read",through=cursor)["unread"]>0
        assert "模拟修订" not in str(get(team.mw,p+"/activity"))
        assert "VAL-01"==get(team.mw,p)["project"]["code"]
        sheet=register(team.mw,p,ROW)
        token=ok(import_tickets(team.mw,p,sheet))["token"]
        apply=lambda:ok(import_tickets(team.mw,p,sheet,token))
        confirmed=parallel(apply,apply)
        assert sorted(x["created"] for x in confirmed)==[0,1]
        assert confirmed[0]["rows"][0]["iid"]==confirmed[1]["rows"][0]["iid"]
        assert team.mw.get(p+"/receipts.xlsx").raise_for_status().content[:2]==b"PK"
        print("TLS 7 members + administrator, 4 requests / 3 reads, 201+409, GLM/REG, scope, receipts and activity passed",
              flush=True)
