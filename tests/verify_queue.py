"""Opt-in queue exercise on a disposable database with four programmers and licensed local SAS."""
from datetime import datetime
import time

import pytest

from conftest import require_live_sas
from roster_trial import wave
from test_live_sas import CASES
from test_team import (BATCH,accept,assignment,build_team as build_team,current,get,ok,payload,
                       post,request,transfer)


def test_four_programmers_submit_four_department_jobs_together(team):
    require_live_sas()
    for role in ("lead","reviewer","dm","mw","pm","pv","analyst"):
        team.add(role)
    p=team.p
    batch=post(team.lead,p+"/batches",**BATCH)
    assignments={}
    for role,owner,tool,output,population in (
        ("dm","analyst","qc","QC-01","全部"),
        ("mw","second","ancova","T14.2.1","FAS"),
        ("pv","third","ae","T14.3.1","安全集"),
        ("pm","fourth","size","DESIGN-01",""),
    ):
        if owner!="analyst":
            team.add(owner,"analyst")
        item=request(getattr(team,role),p,title="模拟交付 "+output,body="核对 "+output,tool=tool,reference=output)
        config=assignment(team,current(team,"batches",batch["id"]),item,owner=team.ids[owner],
                          output=output,tool=tool,population=population,primary=None if tool=="size" else "ADSL",
                          secondary="ADAE" if tool=="ae" else None)
        task=post(team.lead,p+"/tasks",**config)
        assignments[role]=(owner,task["id"],tool,output)
    for alias in ("ADSL","ADAE"):
        accept(team,ok(transfer(team,current(team,"batches",batch["id"]),alias)))

    commands={role:payload(team,current(team,"tasks",tid)) for role,(_,tid,_,_) in assignments.items()}
    programmers={(role,):getattr(team,owner) for role,(owner,_,_,_) in assignments.items()}
    programmers["retry",]=team.analyst
    commands["retry"]=commands["dm"]
    replies=wave(programmers,lambda key,actor:actor.post(p+"/jobs",json=commands[key]))
    assert all(response.status_code==202 for response in replies.values()),{
        key:response.status_code for key,response in replies.items()}
    ids={key:ok(response)["id"] for (key,),response in replies.items()}
    assert ids["dm"]==ids.pop("retry") and len(set(ids.values()))==4

    deadline=time.monotonic()+500
    queued=False
    while True:
        work=get(team.lead,p+"/work")
        jobs={j["id"]:j for j in work["jobs"]}
        assert set(jobs)==set(ids.values())
        states=[j["status"] for j in jobs.values()]
        assert states.count("running")<=1
        queued|="queued" in states
        if not {"queued","running"}.intersection(states):
            break
        assert time.monotonic()<deadline,states
        time.sleep(.5)
    assert queued and states.count("done")==4,states
    intervals=sorted((datetime.fromisoformat(j["started"]),datetime.fromisoformat(j["finished"]))
                     for j in jobs.values())
    assert all(end<=start for (_,end),(start,_) in zip(intervals,intervals[1:]))
    assert len({j["rid"] for j in jobs.values()})==4
    assert get(team.pm,p+"/work")["jobs"]==[]

    sas_jobs=set()
    for role,(owner,tid,tool,output) in assignments.items():
        job=jobs[ids[role]]
        assert (job["uid"],job["tid"],job["output"])==(team.ids[owner],tid,output)
        task=next(row for row in work["tasks"] if row["id"]==tid)
        assert task["status"]=="draft" and task["rid"]==job["rid"]
        url=p+f"/runs/{job['rid']}"
        assert getattr(team,role).get(url).status_code==403
        record=get(getattr(team,owner),url)
        control=record["control"]
        assert control["current"] and control["tid"]==tid and control["job_id"]==job["id"]
        result=record["result"]
        meta=result["sas"]
        assert meta["engine"]=="SAS" and meta["rc"]==meta["errors"]==meta["warnings"]==0
        sas_jobs.add(meta["job"])
        for key,value in CASES[tool][1].items():
            assert result["numbers"][key]==pytest.approx(value,rel=1e-9,abs=1e-12)
        print(role,output,tool,meta["procedure"],"RC",meta["rc"],flush=True)
    assert len(sas_jobs)==4
