"""Restore into a separate empty database in the temporary test container only."""
import os
import re
import secrets
import subprocess

import pytest
from fastapi.testclient import TestClient
from conftest import require_live_sas
from test_team import build_team as build_team, prepare_output, run_output, publish_args, post, get
from https_trial import review_independently
from test_register import register, send as send_register, ROW
from statdesk import storage
from statdesk.api import create_app
from statdesk.database import shared_workspace
from statdesk.delivery import parcel
from statdesk.data import sha


def test_database_restore_keeps_decisions_and_sas_evidence_not_sessions(team,app,tmp_path):
    require_live_sas()
    src=app.state.path
    container=os.getenv("STATDESK_PG_TEST_CONTAINER")
    if not isinstance(src,storage.Postgres) or not container:
        pytest.skip("requires the temporary test server")
    assert re.fullmatch("[0-9a-f]{64}",container) and re.fullmatch("trial_[0-9a-f]{16}",src.schema)
    t=prepare_output(team,require_numeric=True,separate_signer=True)
    sheet=register(team.mw,team.p,ROW)
    token=send_register(team.mw,team.p,sheet).raise_for_status().json()["token"]
    linked=send_register(team.mw,team.p,sheet,token).raise_for_status().json()["rows"][0]
    req=get(team.lead,team.p+f"/requests/{t['iid']}")
    scope=post(team.lead,team.p+f"/batches/{t['bid']}/scope",**publish_args(team,t["bid"]),
               items=[dict(output=t["output"],iid=req["id"],request_rev=req["rev"],tool=t["tool"])])
    assert not scope["differences"]
    r=run_output(team,t)
    review=review_independently(team,t["id"],r,tmp_path)
    proof=get(team.lead,team.p+f"/tasks/{t['id']}")["numeric"][0]
    post(team.lead,team.p+f"/batches/{t['bid']}/publish",**publish_args(team,t["bid"]))
    h=get(team.mw,team.p+"/work")["handoffs"][0]
    receipt=team.p+f"/handoffs/{h['id']}"
    ack=post(team.mw,receipt,action="ack",note="模拟签收",rev=1)
    ref=post(team.mw,receipt+"/uses",rev=ack["rev"],reference="CSR v0.1",section="11.2")
    # Keep credentials only for this isolated test. Sign in again after restoring.
    verifier=dict(name="restorecheck",password=secrets.token_urlsafe(24))
    uid=post(team.admin,"/api/accounts",role="reviewer",**verifier)["id"]
    post(team.admin,team.p+"/members",uid=uid,grant=True)
    seen=get(team.mw,team.p+"/activity")["items"][0]["id"]
    post(team.mw,team.p+"/activity/read",through=seen)
    name="recovery_"+secrets.token_hex(5)
    def pg(*args,stdin=None):
        return subprocess.run(["docker","exec","-i",container,*args],input=stdin,capture_output=True,
                              check=True,timeout=75).stdout
    dump=pg("pg_dump","-U","postgres","-Fc","--schema="+src.schema,
            "--exclude-table-data="+src.schema+".sessions","postgres")
    pg("createdb","-U","postgres",name)
    pg("pg_restore","-U","postgres","--exit-on-error","--no-owner","--no-privileges","-d",name,stdin=dump)
    dest=storage.Postgres(src.dsn.rsplit("/",1)[0]+"/"+name,src.schema)
    from statdesk.trace import verify_database
    assert verify_database(src)==verify_database(dest)
    with storage.connect(dest) as db:
        assert not db.execute("SELECT 1 FROM sessions").fetchone()
        assert db.execute("SELECT through_id FROM activity_reads WHERE pid=? AND uid=?",
                          (team.pid,team.ids["mw"])).fetchone()["through_id"]==seen
        assert db.execute("SELECT iid FROM intake_links WHERE external_id='MW-017'").fetchone()["iid"]==linked["iid"]
        assert db.execute("SELECT eid FROM batch_scopes WHERE bid=?",(t["bid"],)).fetchone()["eid"]==scope["event"]
        rules=db.execute("SELECT require_numeric,separate_signer FROM batches WHERE id=?",(t["bid"],)).fetchone()
        assert rules["require_numeric"] and rules["separate_signer"]
        assert storage.get_run(db,team.pid,r["id"])["digest"]==r["digest"]
        restored=db.execute("SELECT * FROM handoffs WHERE id=?",(h["id"],)).fetchone()
        assert restored["status"]=="acknowledged" and sha(parcel(db,restored))==h["sha"]
        assert db.execute("SELECT * FROM citations WHERE id=?",(ref["id"],)).fetchone()==ref
        assert db.execute("SELECT count(*) AS n FROM work_events").fetchone()["n"]>0
        qc=db.execute("SELECT * FROM quality WHERE rid=?",(r["id"],)).fetchone()
        assert qc["qc_sha"]==review["qc_sha"] and qc["numeric_id"]==proof["id"]
        record=db.execute("SELECT * FROM numeric_checks WHERE id=?",(proof["id"],)).fetchone()
        assert record["status"]=="match" and sha(record["archive"])==proof["archive_sha"]
    print("pg_dump and pg_restore passed with independent verification",flush=True)
    origin="https://restore.example.test:19443"
    url=team.p+f"/runs/{r['id']}"
    with shared_workspace(dest) as restored_path:
        service=create_app(restored_path,origin=origin)
        with TestClient(service,base_url=origin,headers={"Origin":origin,"x-statdesk":"1"}) as c:
            assert get(c,"/api/state")["user"] is None
            post(c,"/api/login",**verifier)
            observed=get(c,url)
            assert observed["digest"]==r["digest"]
            repeated=post(c,url+"/reproduce")
            assert repeated["id"]!=r["id"] and repeated["result"]["numbers"]==r["result"]["numbers"]
            meta=repeated["result"]["sas"]
            assert meta["job"]!=r["result"]["sas"]["job"] and meta["rc"]==meta["warnings"]==meta["errors"]==0
            assert meta["compared"]
            assert get(c,url)["digest"]==r["digest"]
            print("Restored SAS replay, compared tables",meta["compared"],flush=True)
