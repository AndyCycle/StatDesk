"""Cold upgrade of a real 2.0 work queue, once per disposable SQLite or HTTPS/PostgreSQL workspace.

Run this test separately. Never point the upgrade rehearsal at an operational service.
"""
from contextlib import contextmanager,ExitStack
import hashlib
import os
from pathlib import Path
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import time
from types import SimpleNamespace

import httpx
import pytest

from conftest import require_live_sas
from statdesk import VERSION
from test_register import ROW,register,send
from test_team import BATCH,approve,assignment,current,get,ok,post,publish_args,request,run_output
from windows_upgrade import edition


@contextmanager
def server(binary,folder,version,dsn,bootstrap):
    if not dsn:
        with edition(binary,folder,version) as admin:
            yield admin,True
        return
    import trustme
    import psycopg
    assert os.environ["STATDESK_PG_TEST_CONTAINER"] and "@127.0.0.1:" in dsn
    if bootstrap:
        with psycopg.connect(dsn) as db:
            assert not db.execute("SELECT to_regclass('public.users')").fetchone()[0]
    folder.mkdir()
    ca=trustme.CA()
    cert=ca.issue_cert("127.0.0.1")
    crt,key=folder/"cert.pem",folder/"key.pem"
    cert.cert_chain_pems[0].write_to_path(crt)
    cert.private_key_pem.write_to_path(key)
    trust=ssl.create_default_context()
    ca.configure_trust(trust)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        port=sock.getsockname()[1]
    url=f"https://127.0.0.1:{port}"
    env=dict(os.environ,STATDESK_DATABASE_URL=dsn,STATDESK_ORIGIN=url,STATDESK_TLS_KEY=str(key),
             STATDESK_TLS_CERT=str(crt),LOCALAPPDATA=str(folder))
    cmd=[str(binary)] if binary else [sys.executable,str(Path(__file__).parents[1]/"run.py")]
    flags=subprocess.CREATE_NO_WINDOW
    if bootstrap:
        init=subprocess.run([*cmd,"--init-admin",bootstrap["name"]],cwd=folder,creationflags=flags,
            env=dict(env,STATDESK_BOOTSTRAP_PASSWORD=bootstrap["password"]),timeout=90,capture_output=True)
        assert init.returncode==0
    proc=subprocess.Popen([*cmd,"--team","--port",str(port)],cwd=folder,env=env,
                          creationflags=flags,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        with client(url,trust) as admin:
            until=time.monotonic()+90
            while proc.poll() is None and time.monotonic()<until:
                try:
                    assert get(admin,"/api/health")["version"]==version
                    break
                except httpx.ConnectError:
                    time.sleep(.25)
            else:
                pytest.fail("TLS test application did not start")
            yield admin,trust
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=30)


def client(url,trust):
    return httpx.Client(base_url=url,verify=trust,trust_env=False,timeout=300,
                        limits=httpx.Limits(keepalive_expiry=2),
                        headers={"x-statdesk":"1","Origin":str(url).rstrip("/")})


def login(stack,t,admin,trust,create):
    t.lead=admin
    for role in ["analyst","reviewer","mw"]:
        actor=stack.enter_context(client(admin.base_url,trust))
        if create:
            temporary=secrets.token_urlsafe(24)
            t.ids[role]=post(admin,"/api/accounts",role=role,name=role,password=temporary)["id"]
            post(admin,t.p+"/members",uid=t.ids[role],grant=True)
            post(actor,"/api/login",name=role,password=temporary)
            t.passwords[role]=secrets.token_urlsafe(24)
            post(actor,"/api/password",current=temporary,password=t.passwords[role])
        else:
            post(actor,"/api/login",name=role,password=t.passwords[role])
        assert get(actor,"/api/state")["user"]["id"]==t.ids[role]
        setattr(t,role,actor)


def test_legacy_approved_and_released_outputs_upgrade_independently(tmp_path):
    require_live_sas()
    old=Path(os.environ["STATDESK_TEST_LEGACY"]).resolve()
    new=os.getenv("STATDESK_TEST_EXECUTABLE")
    dsn=os.getenv("STATDESK_PG_FIXTURE")
    before,after=tmp_path/"original",tmp_path/"upgraded"
    owner=dict(name="owner",password=secrets.token_urlsafe(24))
    t=SimpleNamespace(ids={},passwords={})
    with server(old,before,"2.0.0",dsn,owner) as (c,trust),ExitStack() as stack:
        post(c,"/api/login" if dsn else "/api/setup",**owner)
        pid=post(c,"/api/projects",code="VAL-2",title="版本验收")["id"]
        p=t.p=f"/api/projects/{pid}"
        login(stack,t,c,trust,True)
        for code in ["RELEASED","OPEN"]:
            b=post(c,p+"/batches",**(BATCH|dict(code=code)))
            r=request(t.mw,p,title="试验设计",body="两组样本量估算",tool="size")
            task=post(c,p+"/tasks",**assignment(t,b,r,output="DESIGN-01",tool="size",population="",primary=None))
            original=run_output(t,current(t,"tasks",task["id"]))
            approved=approve(t,original)
            if code=="RELEASED":
                post(c,p+f"/batches/{b['id']}/publish",**publish_args(t,b["id"]))
                parcel=get(t.mw,p+"/work")["handoffs"][0]
                route=p+f"/handoffs/{parcel['id']}/download"
                payload=t.mw.get(route).raise_for_status().content
                assert hashlib.sha256(payload).hexdigest()==parcel["sha"]
        print("Legacy workflow ready with one issued and one approved batch",flush=True)
    if not dsn:
        shutil.copytree(before,after)
    with server(Path(new).resolve() if new else None,after,VERSION,dsn,None) as (c,trust),ExitStack() as stack:
        post(c,"/api/login",**owner)
        login(stack,t,c,trust,False)
        assert t.mw.get(route).raise_for_status().content==payload
        issued=current(t,"tasks",parcel["tid"])
        assert not issued["needs_rerun"] and issued["status"]=="approved"
        active=current(t,"tasks",approved["id"])
        assert active["needs_rerun"] and active["status"]=="approved"
        brief=get(c,p+"/brief")
        assert brief["blocked"]==[active["id"]]
        assert {b["code"]:b["approved"] for b in brief["batches"]}=={"RELEASED":1,"OPEN":0}
        assert "升级后需重跑" in [x["label"] for x in get(c,"/api/inbox")["items"]]
        url=p+f"/batches/{active['bid']}/publish"
        assert c.post(url,json=publish_args(t,active["bid"])).status_code==409
        assert t.reviewer.post(p+f"/runs/{original['id']}/reproduce",json={}).status_code==409
        post(c,p+f"/tasks/{active['id']}",rev=active["rev"],action="reopen",note="升级后重跑")
        rerun=run_output(t,current(t,"tasks",active["id"]))
        assert rerun["id"]!=original["id"] and rerun["version"]==VERSION
        assert rerun["result"]["numbers"]==original["result"]["numbers"]
        approve(t,rerun)
        post(c,url,**publish_args(t,active["bid"]))
        assert len(get(t.mw,p+"/work")["handoffs"])==2
        assert t.mw.get(route).raise_for_status().content==payload
        raw=register(t.mw,p,ROW)
        token=ok(send(t.mw,p,raw))["token"]
        assert ok(send(t.mw,p,raw,token))["created"]==1
        through=get(t.mw,p+"/activity")["items"][0]["id"]
        assert not post(t.mw,p+"/activity/read",through=through)["unread"]
        print("Verified old packet bytes, pending approvals, rerun and new collaboration tables",
              "HTTPS PostgreSQL" if dsn else "SQLite copy",flush=True)
