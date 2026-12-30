"""Run the released 1.1 and current editions on a NEW synthetic workspace and a cold copy."""
import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

import httpx


def launch(program,folder):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1",0))
        port=probe.getsockname()[1]
    command=[str(program)] if program else [sys.executable,str(Path(__file__).parents[1]/"run.py")]
    proc=subprocess.Popen([*command,"--data",str(folder),"--no-browser","--port",str(port)],
                          creationflags=subprocess.CREATE_NO_WINDOW,
                          env={**os.environ,"LOCALAPPDATA":str(folder.parent)})
    return proc,f"http://127.0.0.1:{port}"


@contextmanager
def edition(program,folder,version):
    proc,address=launch(program,folder)
    try:
        with httpx.Client(base_url=address,headers={"x-statdesk":"1"},trust_env=False,timeout=300) as client:
            until=time.monotonic()+60
            while True:
                assert proc.poll() is None and time.monotonic()<until,"Test server failed to start"
                try:
                    state=client.get("/api/health",timeout=3).raise_for_status().json()
                    break
                except httpx.ConnectError:
                    time.sleep(.25)
            assert state["application"]=="StatDesk" and state["version"]==version
            yield client
            client.post("/api/shutdown",json={}).raise_for_status()
            assert proc.wait(timeout=20)==0
    finally:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=20)


def verify(old,new,base):
    before,after=base/"original",base/"upgrade"
    owner={"name":"trial-owner","password":secrets.token_urlsafe(24)}
    runs="/api/projects/1/runs"
    plan=dict(dataset_id=1,subject="USUBJID",group="TRT01P",flag="FASFL",flag_value="Y",
              value="CHG",control="安慰剂组",tool="ancova",base="BASE",unit="mmHg")
    with edition(old,before,"1.1.0") as c:
        c.post("/api/setup",json=owner).raise_for_status()
        project=c.post("/api/projects",json={"code":"MIG-01","title":"虚构迁移演练"}).raise_for_status().json()
        record=c.post(runs,json=plan).raise_for_status().json()
        url=runs+"/"+str(record["id"])
        archive=c.get(url+"/export/zip").raise_for_status().content
        assert hashlib.sha256(archive).hexdigest()==record["archive_sha"]
        qc=c.post(runs,json=dict(tool="qc",dataset_id=1,subject="USUBJID",group="TRT01P")).raise_for_status().json()
        qc_url=runs+"/"+str(qc["id"])
        qc_zip=c.get(qc_url+"/export/zip").raise_for_status().content
        assert hashlib.sha256(qc_zip).hexdigest()==qc["archive_sha"]
    saved=before/"workspace.sqlite3"
    digest=hashlib.sha256(saved.read_bytes()).digest()
    shutil.copytree(before,after)
    with edition(new,after,"2.1.0") as c:
        c.post("/api/login",json=owner).raise_for_status()
        p="/api/projects/"+str(project["id"])
        assert c.get(p+"/work").raise_for_status().json()["tasks"]==[]
        assert c.get(url).raise_for_status().json()==record
        assert c.get(url+"/export/zip").raise_for_status().content==archive
        assert c.post(url+"/reproduce",json={}).status_code==409
        second,_=launch(new,after)
        try:
            assert second.wait(timeout=20)==1
            if new:
                message=(base/"StatDesk"/"startup.log").read_text(encoding="utf-8")
                assert "工作区" in message
        finally:
            if second.poll() is None:
                second.terminate()
                second.wait(timeout=20)
        latest=c.post(runs,json=record["plan"]).raise_for_status().json()
        assert latest["id"]!=record["id"] and latest["version"]=="2.1.0"
        assert latest["result"]["numbers"]==record["result"]["numbers"]
        assert c.get(url).raise_for_status().json()==record
        assert c.post(qc_url+"/reproduce",json={}).status_code==409
        updated=c.post(runs,json=qc["plan"]).raise_for_status().json()
        assert updated["id"]!=qc["id"] and updated["version"]=="2.1.0"
        mapped=dict(qc["result"]["numbers"])
        mapped["flag_fasfl"]=mapped.pop("flagc004")
        mapped["flag_saffl"]=mapped.pop("flagc005")
        assert mapped==updated["result"]["numbers"]
        assert updated["result"]["tables"]==qc["result"]["tables"]
        assert c.get(qc_url).raise_for_status().json()==qc
        assert c.get(qc_url+"/export/zip").raise_for_status().content==qc_zip
    assert hashlib.sha256(saved.read_bytes()).digest()==digest
    print("1.1.0 to 2.1.0 passed for cold copy, account, project, archives, cross-version refusal, one queue, ANCOVA and QC flag mapping")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("old",type=Path,help="Trusted local 1.1.0 StatDesk.exe")
    parser.add_argument("--new",type=Path,help="Trusted 2.1.0 StatDesk.exe, defaults to source")
    args=parser.parse_args()
    with TemporaryDirectory(prefix="statdesk-migration-") as work:
        verify(args.old,args.new,Path(work))
