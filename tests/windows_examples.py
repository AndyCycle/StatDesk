"""Explicit packaged demo check. Run with pytest on this file to export virtual role examples."""
from contextlib import ExitStack
from io import BytesIO
import json
import os
from pathlib import Path
from types import SimpleNamespace
import zipfile

import httpx
from openpyxl import load_workbook

from conftest import require_live_sas
from statdesk.data import sha
from test_team import get,post,complete_practice
from windows_upgrade import edition


def test_packaged_training_with_samples(tmp_path):
    require_live_sas()
    program=Path(os.environ["STATDESK_TEST_EXECUTABLE"]).resolve().with_name("StatDesk-Training.exe")
    dest=Path(os.environ["STATDESK_EXAMPLES_DIR"]).resolve()
    assert not dest.exists(),"Use a new empty destination"
    files={}
    with edition(program,tmp_path/"unused","2.0.0") as lead,ExitStack() as clients:
        assert get(lead,"/api/health")["training"]
        team=SimpleNamespace(lead=lead)
        post(lead,"/api/training/switch",role="lead")
        for role in ("analyst","reviewer","dm","mw","pv","pm"):
            client=clients.enter_context(httpx.Client(base_url=lead.base_url,trust_env=False,
                                       timeout=300,headers={"x-statdesk":"1"}))
            post(client,"/api/training/switch",role=role)
            setattr(team,role,client)
        state=get(lead,"/api/state")
        project=state["projects"][0]
        assert project["code"]=="HZN-204-TR" and state["training"]
        p=team.p=f"/api/projects/{project['id']}"
        if os.getenv("STATDESK_TEST_LLM")=="1":
            assert state["bundled"]
            preview=post(team.mw,p+"/triage",text="T14.1.1 基线表；T14.2.1 ANCOVA；T14.2.2 MMRM。",
                         engine={"provider":"bundled","model":state["bundled"]})
            assert [v["output"] for v in preview["outputs"]]==["T14.1.1","T14.2.1","T14.2.2"]
            assert state["bundled"] in preview["model"] and preview["usage"]["completion_tokens"]>0
            print("Packaged offline inference",preview["model"],preview["tools"],flush=True)
        complete_practice(team)
        names={"mw":"MW","pv":"PV","dm":"DM","pm":"PM"}
        for role,label in names.items():
            actor=getattr(team,role)
            uid=get(actor,"/api/state")["user"]["id"]
            handoff,=[h for h in get(actor,p+"/work")["handoffs"] if h["uid"]==uid]
            route=p+f"/handoffs/{handoff['id']}"
            response=actor.get(route+"/download")
            if role=="pm":
                assert response.status_code==403
            else:
                blob=response.raise_for_status().content
                assert sha(blob)==handoff["sha"]
                with zipfile.ZipFile(BytesIO(blob)) as archive:
                    manifest=json.loads(archive.read("manifest.json"))
                    assert manifest["training"] and manifest["department"]==role
                    assert manifest["output"]==handoff["output"]
                    assert set(archive.namelist())=={"manifest.json",*manifest["files"]}
                    for name,digest in manifest["files"].items():
                        assert sha(archive.read(name))==digest
                files[f"{label}-{handoff['output']}.zip"]=blob
            post(actor,route,rev=handoff["rev"],action="ack",note="核对虚构演练交接")
        files["PM-Progress.xlsx"]=team.pm.get(p+"/brief.xlsx").raise_for_status().content
        book=load_workbook(BytesIO(files["PM-Progress.xlsx"]))
        summary,detail=book.worksheets
        assert [w.title for w in (summary,detail)]==["批次进度","交付清单"]
        assert sorted(row[6] for row in list(summary.values)[1:])==[1,3]
        assert detail.max_row==5 and all(c.data_type!="f" for ws in book for row in ws for c in row)
        assert "0.1576" not in str(list(detail.values))
    dest.mkdir(parents=True)
    for name,data in files.items():
        (dest/name).write_bytes(data)
    (dest/"SHA256.txt").write_text("".join(f"{sha(data)}  {name}\n" for name,data in files.items()),encoding="utf-8")
