"""Paired trial operations. Counts and paired differences must come from the local SAS program."""
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from conftest import require_live_sas
from statdesk import DeskError, pilot

EXAMPLE=Path(__file__).parents[1]/"examples"/"pilot"/"sample.csv"


def test_pilot_validates_one_record_per_delivery_before_running_sas(tmp_path,monkeypatch):
    def no_sas(*a,**kw):
        pytest.fail("Invalid inputs must not start SAS")
    monkeypatch.setattr(pilot.sas_engine,"execute",no_sas)
    header,one,*rest=EXAMPLE.read_text("utf-8-sig").splitlines()
    assert (EXAMPLE.parent/"template.csv").read_text("utf-8-sig").strip()==header
    f=tmp_path/"trial.csv"
    dest=tmp_path/"report.zip"
    for line in (one+"\n"+one,one.replace("DM","XX"),one.replace("DM","=1+1"),
                 one+"\n"+one.replace("SAMPLE-01","Q002"),
                 one.replace("NEW",""),one.replace("ACCEPTED","OPEN",1),
                 one.replace("120","-1",1),one.replace("120","1.5",1),one+",extra",
                 one.replace("MATCH",""),one.replace("SAMPLE-01","包含姓名"),""):
        f.write_text(header+"\n"+line,encoding="utf-8")
        with pytest.raises(DeskError):
            pilot.assess(f,dest)
        assert not dest.exists()
    f.write_bytes(b"\xff\x00")
    with pytest.raises(DeskError):
        pilot.assess(f,dest)


def test_pilot_does_not_replace_evidence_or_substitute_another_engine(tmp_path,monkeypatch):
    dest=tmp_path/"report.zip"
    dest.write_bytes(b"approved")
    with pytest.raises(DeskError,match="已存在"):
        pilot.assess(EXAMPLE,dest)
    assert dest.read_bytes()==b"approved"
    monkeypatch.setenv("STATDESK_SAS_EXE",str(tmp_path/"not-installed.exe"))
    with pytest.raises(DeskError,match="SAS"):
        pilot.assess(EXAMPLE,tmp_path/"new.zip")
    assert not (tmp_path/"new.zip").exists()


def test_pilot_report_and_sas_archive_account_for_all_pairs(tmp_path):
    require_live_sas()
    dest=tmp_path/"pilot.zip"
    pilot.assess(EXAMPLE,dest)
    with ZipFile(dest) as z:
        manifest=json.loads(z.read("manifest.json"))
        assert manifest["engine"]=="SAS" and manifest["rc"]==0 and manifest["sample"]
        assert manifest["input_sha256"]==sha256(EXAMPLE.read_bytes()).hexdigest()
        assert not any(s.startswith("input") for s in z.namelist())
        assert all(sha256(z.read(k)).hexdigest()==v for k,v in manifest["files"].items())
        text=z.read("tfl.html").decode("utf-8")
        assert "虚构" in text and "配对" in text and "SAMPLE-01" not in text
        assert "现行未签收" in text and "平台未签收" in text and manifest["job"] in text
        assert b"PROC SUMMARY" in z.read("analysis.sas").upper()
        rows=list(csv.reader(io.StringIO(z.read("pilot_summary.tsv").decode("utf-8-sig")),delimiter="\t"))
    actual={tuple(r[:2]):r[2:] for r in rows}
    assert actual["ALL","ALL"]==["8","7","7","1","1","2","1","1","3","1","4","0","0"]
    assert actual["DM","NEW"]==["1","1","1","0","0","0","0","0","0","0","1","30","20"]
    assert actual["DM","REVISION"][3:5]==["1","0"]
    assert actual["MW","REVISION"][3:5]==["0","1"]
    assert actual["PV","REVISION"][-3:]==["0","NE","NE"]
    assert actual["MW","NEW"][-3:]==["1","-30","-20"]
    assert len(actual)==13


def test_pilot_with_no_comparable_pair_still_reports_unfinished_work(tmp_path):
    require_live_sas()
    source=tmp_path/"trial.csv"
    source.write_text((EXAMPLE.parent/"template.csv").read_text("utf-8-sig").strip()+
                      "\nQ001,DM,NEW,OPEN,15,60,0,OPEN,10,90,1,UNCHECKED,0\n"
                      "Q002,PV,REVISION,ACCEPTED,120,130,0,ACCEPTED,5,6,1,MATCH,1\n",encoding="utf-8-sig")
    dest=tmp_path/"pilot.zip"
    pilot.assess(source,dest)
    with ZipFile(dest) as z:
        assert not json.loads(z.read("manifest.json"))["sample"]
        total=z.read("pilot_summary.tsv").decode("utf-8-sig").splitlines()[0]
        assert total.split("\t")==["ALL","ALL","2","1","1","1","1","0","2","0","1","1","0","NE","NE"]
        assert "虚构工时示例" not in z.read("tfl.html").decode("utf-8")
