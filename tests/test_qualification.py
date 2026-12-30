"""Acceptance labels and raw handover text never enter the same model call."""
import csv
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

from conftest import require_live_sas
from statdesk import DeskError, VERSION, qualification

ROOT=Path(__file__).parents[1]
HEADER="case_id,department,expected,text\n"


@pytest.mark.parametrize("file,count",[("challenge.csv",40),("evaluation.csv",24)])
def test_frozen_four_department_cases_without_model(file,count):
    from statdesk.models import Engine
    from statdesk.triage import preflight
    cases,sample=qualification.read_cases((ROOT/"examples"/"intake"/file).read_bytes())
    assert sample and len(cases)==count
    deviations=[]
    for case in cases.values():
        result=preflight(case.text,case.department.lower(),Engine(provider="offline"),None)
        actual="+".join(sorted(result["tools"])) if result["mode"]=="proposal" else result["mode"]
        if actual!=case.expected:
            deviations.append((case.case_id,case.expected,actual))
    assert not deviations, "\n".join(map(str,deviations))


def test_requires_coded_unique_cases_and_reviewed_labels_without_echoing_input(tmp_path):
    source=tmp_path/"private.csv"
    report=tmp_path/"out.zip"
    marker="PRIVATE_TEXT"
    key="sk-"+"A"*22
    for body in ["",HEADER,HEADER+"A1,DM,unknown,"+marker,HEADER+"A1,XX,qc,"+marker,
                 HEADER+"A1,MW,manual+baseline,"+marker,HEADER+"A2,PV,ae+ae,"+marker,
                 HEADER+"A1,DM,qc,"+marker+"\nA1,DM,qc,duplicate",
                 HEADER+"SAMPLE-1,DM,qc,abc\nZ2,DM,qc,abc",
                 HEADER+"=CMD,DM,qc,"+marker,HEADER+"A3,PM,size,"+key,
                 HEADER+"Z-"+key+",DM,qc,"+marker,HEADER+"A1,MW,ancova,"]:
        source.write_text(body,encoding="utf-8-sig")
        with pytest.raises(DeskError) as error:
            qualification.assess(source,report,tmp_path)
        assert not report.exists() and marker not in str(error.value) and key not in str(error.value)
    source.write_text(HEADER+"A1,DM,qc,查重",encoding="utf-8-sig")
    with pytest.raises(DeskError,match="模型"):
        qualification.assess(source,report,tmp_path)
    report.write_bytes(b"keep")
    with pytest.raises(DeskError,match="存在"):
        qualification.assess(source,report,tmp_path)
    assert report.read_bytes()==b"keep"


def test_missing_sas_is_reported_before_starting_local_inference(tmp_path,monkeypatch):
    source=tmp_path/"cases.csv"
    source.write_text(HEADER+"A1,DM,qc,请核对重复记录",encoding="utf-8")
    class InstalledModel:
        available=True
        weights=source
        def __init__(self,path):
            pass
        def start(self):
            pytest.fail("Model started before checking the SAS installation")
        def stop(self):
            pass
    monkeypatch.setattr(qualification,"LocalRuntime",InstalledModel)
    monkeypatch.setenv("STATDESK_SAS_EXE",str(tmp_path/"absent.exe"))
    report=tmp_path/"result.zip"
    with pytest.raises(DeskError,match="SAS 9.4"):
        qualification.assess(source,report,tmp_path)
    assert not report.exists()


def read_report(report):
    with ZipFile(report) as z:
        meta=json.loads(z.read("manifest.json"))
        assert meta["rc"]==0 and meta["engine"]=="SAS" and meta["version"]==VERSION
        assert not any(k.startswith("input") for k in z.namelist())
        assert all(sha256(z.read(k)).hexdigest()==v for k,v in meta["files"].items())
        assert b"PRIVATE_TEXT" not in b"".join(z.read(k) for k in z.namelist())
        def read(table):
            return list(csv.reader(io.StringIO(z.read(table+".tsv").decode("utf-8-sig")),delimiter="\t"))
        return meta,read("intake_summary"),read("intake_results"),z.read("tfl.html").decode("utf-8")


def test_sas_counts_route_errors_order_effects_and_manual_cases(tmp_path,monkeypatch):
    require_live_sas()
    from statdesk import triage
    source=tmp_path/"review.csv"
    dest=tmp_path/"report.zip"
    source.write_text(HEADER+"""A1,DM,qc,PRIVATE_TEXT 数据查重
A2,MW,ancova,只给一张基线表。
A3,PM,progress,哪些表到期了？
A4,PV,external,请上报 SAE 个例
A5,MW,clarify,T14.2.1 ANCOVA
A6,MW,baseline+ancova,T14.1.1 基线表。T14.2.1 ANCOVA。
A7,PV,external,请核实版本
""",encoding="utf-8-sig")
    calls=[]
    class Local:
        available=True
        weights=source
        def __init__(self,path):
            self.stopped=False
        def start(self):
            return self
        def stop(self):
            self.stopped=True
    def suggest(target,engine,text):
        assert engine.provider=="bundled" and not target.stopped
        assert "A1,DM" not in text and "上报" not in text and "到期" not in text
        if "PRIVATE_TEXT" in text:
            tool="baseline" if calls else "qc"
        elif "ANCOVA" in text:
            tool="ancova"
        else:
            tool="baseline" if "基线" in text else "answer"
        calls.append((target,text))
        return {"tool":tool,"model":engine.model,"usage":{}}
    monkeypatch.setattr(qualification,"LocalRuntime",Local)
    monkeypatch.setattr(triage,"classify",suggest)
    qualification.assess(source,dest,tmp_path)
    assert len({server for server,_ in calls})==2 and all(server.stopped for server,_ in calls)
    assert [text for _,text in calls[:5]]==[text for _,text in reversed(calls[5:])]
    meta,summary,detail,html=read_report(dest)
    assert not meta["sample"] and meta["input_sha256"]==sha256(source.read_bytes()).hexdigest()
    assert summary[0]==["ALL","7","4","4","7","2","1","0","5","4","1","1"]
    assert {r[0] for r in summary}=={"ALL","DM","PM","MW","PV"}
    assert len(detail)==7 and detail[5][2]=="ancova+baseline"
    assert "机构" in html and "A7" in html and "A1" in html


def test_local_qualification_cli_uses_isolated_model_and_sas(tmp_path):
    require_live_sas()
    if os.getenv("STATDESK_TEST_LLM")!="1":
        pytest.skip("Requires local inference")
    binary=os.getenv("STATDESK_TEST_EXECUTABLE")
    exe=[binary] if binary else [sys.executable,str(ROOT/"run.py")]
    runtime=Path(os.getenv("STATDESK_TEST_RUNTIME",ROOT/".checks"/"local"))
    source=ROOT/"examples"/"intake"/"sample.csv"
    dest=tmp_path/"report.zip"
    args=[*exe,"--validate-intake",str(source),str(dest),"--runtime",str(runtime),"--data",str(tmp_path/"unused")]
    subprocess.run(args,env={**os.environ,"LOCALAPPDATA":str(tmp_path)},
                   creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),timeout=1200,check=True)
    meta,summary,details,html=read_report(dest)
    assert meta["sample"] and "虚构" in html and not (tmp_path/"unused").exists()
    assert meta["input_sha256"]==sha256(source.read_bytes()).hexdigest()
    assert len(meta["model_sha256"])==64 and len(details)==8 and summary[0][:5]==["ALL","8","8","8","8"]
    print("SAS local intake acceptance",summary[0],flush=True)
