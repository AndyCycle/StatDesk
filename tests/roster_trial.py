"""Two synthetic project teams. Test change conflicts and isolation on the real HTTPS listener."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from io import BytesIO
from threading import Barrier

from openpyxl import load_workbook

from https_trial import member_session
from test_team import BATCH,get,ok,parallel,post,request


def wave(members,operation):
    gate=Barrier(len(members),timeout=25)
    def start(key):
        gate.wait()
        return operation(*key,members[key])
    with ThreadPoolExecutor(max_workers=len(members)) as workers:
        return dict(zip(members,workers.map(start,members),strict=True))


def exercise_roster(admin,address,trust):
    with ExitStack() as sessions:
        paths={}
        members={}
        for site in ("A","B"):
            project=post(admin,"/api/projects",code="TRIAL-"+site,title="虚构多人验收 "+site)
            p=paths[site]=f"/api/projects/{project['id']}"
            for alias in ("lead","analyst","reviewer","dm","dm2","mw","mw2","pv","pm","pm2"):
                actor,_=member_session(sessions,admin,address,trust,p,alias.rstrip("2"),site+"-"+alias)
                members[site,alias]=actor

        def submit(site,alias,client):
            tools={"dm":"qc","pv":"ae","mw":"ancova","pm":"size"}
            role=alias.rstrip("2")
            if role in tools:
                return request(client,paths[site],tool=tools[role],title="模拟需求 "+alias,body=f"private-{site}-{alias}")
            return get(client,paths[site]+"/work")
        results=wave(members,submit)

        def assign(site):
            lead=members[site,"lead"]
            p=paths[site]
            item=results[site,"mw"]
            assert len(get(lead,p+"/work")["requests"])==7
            batch=post(lead,p+"/batches",**BATCH)
            url=p+f"/requests/{item['id']}/tasks.xlsx?bid={batch['id']}"
            book=load_workbook(BytesIO(lead.get(url).raise_for_status().content))
            ws=book.active
            ws.delete_rows(2)
            for index in range(1,101):
                ws.append([f"T14.2.{index}","演练输出 "+str(index),"ancova","FAS","ADSL",None,
                           site+"-analyst",site+"-reviewer",item["due"],"normal"])
            stream=BytesIO()
            book.save(stream)
            def upload(query):
                return lead.post(url+query,content=stream.getvalue(),headers={"Content-Type":"application/octet-stream"})
            preview=ok(upload(""))
            assert len(preview["rows"])==100 and not get(lead,p+"/work")["tasks"]
            assert ok(upload("&confirm="+preview["sha"]))==preview
            assert upload("&confirm="+preview["sha"]).status_code==409
            tasks=get(lead,p+"/work")["tasks"]
            assert len({t["output"] for t in tasks})==len(tasks)==100
            return tasks[0]

        pair=parallel(lambda:assign("A"),lambda:assign("B"))
        tasks=dict(zip(paths,pair,strict=True))
        def schedule(site,alias,client):
            if alias in ("pm","pm2"):
                t=tasks[site]
                return client.post(paths[site]+f"/tasks/{t['id']}",json={
                    "action":"schedule","note":"模拟排期 "+alias,"priority":"urgent","rev":t["rev"],
                    "due":"2027-03-09" if alias=="pm" else "2027-03-15"})
            return client.get(paths[site]+"/work")
        conflict=wave(members,schedule)
        observed=wave(members,lambda site,alias,c:get(c,paths[site]+"/work"))
        foreign=wave(members,lambda site,alias,c:c.get(paths["B" if site=="A" else "A"]+"/work").status_code)
        assert set(foreign.values())=={403}
        for site,p in paths.items():
            writes=[conflict[site,pm] for pm in ("pm","pm2")]
            assert sorted(r.status_code for r in writes)==[200,409]
            winner=ok(next(r for r in writes if r.is_success))
            assert winner["rev"]==tasks[site]["rev"]+1
            rows=[v for (other,_),v in observed.items() if other==site]
            assert len({v["revision"] for v in rows})==1
            for (other,alias),body in observed.items():
                if other!=site:
                    continue
                if alias not in ("pm","pm2"):
                    assert conflict[site,alias].is_success
                if alias in ("mw2","dm","dm2","pv"):
                    assert not body["tasks"] and len(body["requests"])==1
                    continue
                assert len(body["tasks"])==100
                saved=next(t for t in body["tasks"] if t["id"]==winner["id"])
                assert all(saved[k]==winner[k] for k in ("due","rev","priority","status"))
                if alias in ("pm","pm2"):
                    assert f"private-{site}-mw" not in str(body)
            brief=get(members[site,"pm"],p+"/brief")
            assert len(brief["tasks"])==100 and brief["batches"][0]["planned"]==100
            history=get(members[site,"lead"],p+f"/tasks/{winner['id']}")["history"]
            assert sum(e["label"]=="调整排期" for e in history)==1
            feed=get(members[site,"pm"],p+"/activity?limit=5")
            assert feed["items"][0]["schedule"]["new_due"]==winner["due"]
            assert feed["unread"]>100 and "private-" not in str(feed)
            assert post(members[site,"pm"],p+"/activity/read",through=feed["items"][0]["id"])["unread"]==0
            assert get(members[site,"pm2"],p+"/activity")["unread"]==feed["unread"]
        print("20 sessions, 14 requests, 2 x 100 plans, 2 schedule conflicts, 20 cross-project denials verified",flush=True)
