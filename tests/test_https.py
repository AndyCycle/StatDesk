"""Opt-in integration smoke check of the actual single-node Windows server and local TLS."""
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import time

import httpx
import pytest

ROOT=Path(__file__).resolve().parents[1]


def test_real_listener_requires_tls_and_allows_authorized_login(tmp_path,request):
    if not os.getenv("STATDESK_PG_FIXTURE") or os.getenv("STATDESK_TEST_HTTPS")!="1":
        pytest.skip("use tests/with_postgres.py with STATDESK_TEST_HTTPS=1")
    import trustme
    import psycopg
    dsn=os.environ["STATDESK_PG_FIXTURE"]
    assert dsn.startswith("postgresql://postgres:") and "@127.0.0.1:" in dsn
    with psycopg.connect(dsn) as db:
        assert db.execute("SELECT to_regclass('public.users')").fetchone()[0] is None
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        port=s.getsockname()[1]
    ca=trustme.CA()
    test_cert=ca.issue_cert("127.0.0.1")
    cert,key=tmp_path/"cert.pem",tmp_path/"key.pem"
    test_cert.cert_chain_pems[0].write_to_path(cert)
    test_cert.private_key_pem.write_to_path(key)
    trust=ssl.create_default_context()
    ca.configure_trust(trust)
    address=f"https://127.0.0.1:{port}"
    cfg=dict(os.environ,STATDESK_DATABASE_URL=dsn,STATDESK_ORIGIN=address,
             STATDESK_TLS_CERT=str(cert),STATDESK_TLS_KEY=str(key))
    use_local=os.getenv("STATDESK_TEST_LLM")=="1"
    if use_local:
        from urllib.parse import urlsplit
        from statdesk.runtime import MODEL,LocalRuntime
        runtime=LocalRuntime(Path(os.getenv("STATDESK_TEST_RUNTIME",ROOT/".checks"/"local")).resolve())
        request.addfinalizer(runtime.stop)
        target=runtime.start()
        port_id=str(urlsplit(target.base).port)
        cfg.update(STATDESK_TEAM_PROVIDER="openai",STATDESK_TEAM_PORT=port_id,STATDESK_TEAM_MODEL=MODEL,
                   STATDESK_LOCAL_KEY_PORT=port_id,STATDESK_LOCAL_KEY=target.key)
    creds={"name":"coordinator","password":secrets.token_urlsafe(24)}
    binary=os.getenv("STATDESK_TEST_EXECUTABLE")
    command=[str(Path(binary).resolve())] if binary else [sys.executable,str(ROOT/"run.py")]
    flags=getattr(subprocess,"CREATE_NO_WINDOW",0)
    init=subprocess.run([*command,"--init-admin",creds["name"]],cwd=tmp_path,
        env={**cfg,"STATDESK_BOOTSTRAP_PASSWORD":creds["password"]},timeout=80,capture_output=True,creationflags=flags)
    assert init.returncode==0
    process=subprocess.Popen([*command,"--team","--port",str(port)],cwd=tmp_path,env=cfg,creationflags=flags,
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        with httpx.Client(base_url=address,verify=trust,trust_env=False,timeout=130,
                          limits=httpx.Limits(keepalive_expiry=2),
                          headers={"Origin":address,"x-statdesk":"1"}) as c:
            deadline=time.monotonic()+90
            while time.monotonic()<deadline and process.poll() is None:
                try:
                    if c.get("/api/health").is_success:
                        break
                except httpx.ConnectError:
                    time.sleep(.3)
            else:
                pytest.fail("Team TLS listener failed to start")
            assert c.get("/").is_success and c.get("/static/app.js").is_success
            assert c.get("/api/state").json()["user"] is None
            assert c.post("/api/login",json=creds).is_success
            assert c.get("/api/state").json()["user"]["role"]=="admin"
            pid=c.post("/api/projects",json={"code":"VAL-01","title":"TLS 验证"}).json()["id"]
            assert c.get(f"/api/projects/{pid}/work").is_success
            if use_local:
                response=c.post(f"/api/projects/{pid}/triage",json={
                    "text":"请对模拟研究的治疗期不良事件按 SOC 和 PT 汇总 TEAE。",
                    "engine":{"provider":"managed"}})
                assert response.is_success
                result=response.json()
                assert result["tools"]==["ae"] and MODEL in result["model"] and result["usage"]["completion_tokens"]>0
                assert not c.get(f"/api/projects/{pid}/work").json()["requests"]
                print("Verified managed Qwen over TLS",result["model"],result["suggestion"],flush=True)
            if os.getenv("STATDESK_TEST_SAS")=="1":
                result=c.post(f"/api/projects/{pid}/sas/check",json={}).json()
                assert result["rc"]==result["errors"]==result["warnings"]==0
                print("Verified SAS over TLS",result["version"],result["job"],flush=True)
                from https_trial import exercise_team
                exercise_team(c,address,trust,pid,tmp_path)
            if os.getenv("STATDESK_TEST_ROSTER")=="1":
                from roster_trial import exercise_roster
                exercise_roster(c,address,trust)
            assert c.post("/api/shutdown",json={}).status_code==403
            assert c.post("/api/logout",json={}).is_success
            assert c.get(f"/api/projects/{pid}").status_code==401
        print("TLS loopback confirmed", "packaged" if binary else "source",flush=True)
    finally:
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=20)
