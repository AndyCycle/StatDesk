"""Opt-in regression suite. Every statistic below comes through the actual licensed SAS process."""
import csv
import io
import json
import zipfile

from docx import Document
from openpyxl import load_workbook
from striprtf.striprtf import rtf_to_text
import pytest

from conftest import require_live_sas
from statdesk import storage
from statdesk.data import sha,read_table
from statdesk.sas_engine import execute,SASFailure
from statdesk.analysis import analyse
from statdesk.plan import Plan
from statdesk.demo import demo_tables

DEMO="/api/projects/1"
BASE=dict(dataset_id=1,subject="USUBJID",group="TRT01P",flag="FASFL",flag_value="Y")
ENDPOINT=BASE|dict(value="CHG",control="安慰剂组")
ANCOVA=ENDPOINT|dict(tool="ancova",base="BASE",unit="mmHg")
SIZE=dict(tool="size",alpha=.05,power=.8,sd=10,delta=5,dropout=.1)
MMRM=ANCOVA|dict(tool="mmrm",dataset_id=3,visit="AVISIT",where={"PARAMCD":"SBP"},
                  visits=["第 4 周","第 8 周","第 12 周"],target_visit="第 12 周")
CASES={
    "mmrm":(MMRM,dict(subjects=152,observations=450,difference=-1.92218724309021,se=1.40294183084795,
                      df=149.235459599452,lower=-4.69438297871553,upper=.8500084925351,p=.17270966494633)),
    "qc":(dict(tool="qc",dataset_id=1,subject="USUBJID",group="TRT01P"),
          dict(n_missing=44,duplicates=0,selected=160,missing_keys=0)),
    "baseline":(BASE|dict(tool="baseline",continuous=["AGE","BMI","BASE"],categorical=["SEX"]),
                dict(subjects=152,groups=2)),
    "ancova":(ANCOVA,dict(difference=-2.03820300326571,df=143,se=1.43479675148226,
                          lower=-4.87435454753573,upper=.79794854100431,p=.15762385980111)),
    "welch":(ENDPOINT|dict(tool="welch"),dict(difference=-2.01369863013698,p=.16512594461216,df=143.023115939634)),
    "binary":(ENDPOINT|dict(tool="binary",value="RESP",event="Y",other="N"),
              dict(difference=.12328767123287,lower=-.01568227142075,upper=.25671758582012,
                   p=.12021325705808,control_events=13,test_events=22)),
    "survival":(ENDPOINT|dict(tool="survival",value="AVAL",censor="CNSR",event="0",other="1",unit="天",risk_times=[0,14,28,42,56,70,84]),
                dict(events=107,censored=45,chi_square=2.86160719227994,p=.09071681706929)),
    "ae":(BASE|dict(tool="ae",ae_id=2,flag="SAFFL",group="TRT01A",teae="TRTEMFL",teae_value="Y",
                    soc="AEBODSYS",term="AEDECOD",ae_subject="USUBJID"),
          dict(subjects=158,affected=58,events=114,outside=0)),
    "size":(SIZE,dict(evaluable_per_arm=64,enroll_per_arm=72,total=144,power=.80145955792225)),
    "sap":(dict(tool="sap",source="Protocol v1.0",sap={"objective":"研究目的","endpoint":"收缩压变化值"}),
           dict(pending=10)),
}


@pytest.fixture(autouse=True)
def licensed_sas():
    require_live_sas()


def post(client,path,body=None):
    response=client.post(path,json=body or {})
    assert response.is_success, response.text[:220]
    return response.json()


def exported(client,url,kind):
    response=client.get(url+"/export/"+kind)
    assert response.status_code==200 and "attachment" in response.headers["content-disposition"]
    return response.content


@pytest.mark.parametrize("key",CASES)
def test_methods_refdata_and_exports(client,key):
    args,expected=CASES[key]
    record=post(client,DEMO+"/runs",args)
    url=DEMO+"/runs/"+str(record["id"])
    result=record["result"]
    meta=result["sas"]
    assert meta["engine"]=="SAS" and meta["version"].startswith("9.04")
    assert meta["rc"]==meta["errors"]==meta["warnings"]==0
    assert meta["steps"][-1]=="finish"
    for name,value in expected.items():
        assert result["numbers"][name]==pytest.approx(value,rel=1e-9,abs=1e-12)
    if key=="ancova":
        assert result["numbers"]["included"]==[73,73]
        assert result["numbers"]["excluded"]==[3,3]
        assert result["numbers"]["groups"]==["安慰剂组","试验组"]
    if key=="baseline":
        assert result["tables"][0]["rows"][1][:4]==["AGE","均值 (SD)","57.46 (14.17)","56.74 (11.91)"]
        assert result["tables"][0]["headers"][-1]=="总体 (N=152)"
    if key=="survival":
        for series in result["chart"]["series"]:
            assert series["risk"][0]==[0,76] and [t for t,n in series["risk"]]==[0,14,28,42,56,70,84]
            assert series["points"][0][:2]==[0,1]
            assert all(point[1] is not None for point in series["points"])
    if key=="ae":
        assert meta["procedure"]=="SQL"
        assert result["tables"][0]["rows"][0]==["任何 TEAE","合计","31 (39.2%) [63]","27 (34.2%) [51]","58 (36.7%) [114]"]
    blob=exported(client,url,"zip")
    assert sha(blob)==record["archive_sha"]
    with zipfile.ZipFile(io.BytesIO(blob)) as evidence:
        assert not any(n.startswith("input") for n in evidence.namelist())
        manifest=json.loads(evidence.read("manifest.json"))
        assert manifest["job"]==meta["job"] and manifest["inputs"]==record["inputs"]
        for filename,digest in manifest["files"].items():
            assert sha(evidence.read(filename))==digest
        assert sha(exported(client,url,"sas"))==meta["program_sha"]
        assert sha(exported(client,url,"log"))==meta["log_sha"]
        assert evidence.read("tfl.html")==exported(client,url,"html")
        assert b"</html>" in evidence.read("tfl.html").lower()
        if key in {"ancova","welch","survival","binary","size","mmrm"}:
            assert b"</html>" in evidence.read("procedures.html").lower()
        if key=="mmrm":
            assert b"Convergence criteria met" in evidence.read("conv.tsv")
            assert len(evidence.read("cov.tsv").decode().splitlines())==6
            assert len(result["tables"][1]["rows"])==6
            assert result["tables"][2]["rows"][-1][0]=="第 12 周"
    assert json.loads(exported(client,url,"json"))==record
    word=Document(io.BytesIO(exported(client,url,"docx")))
    assert word.tables and meta["output_id"] in word.sections[0].header.paragraphs[0].text
    excel=load_workbook(io.BytesIO(exported(client,url,"xlsx")))
    assert excel["概览"]["A1"].value==record["title"]
    assert not any(c.data_type=="f" for sheet in excel for row in sheet for c in row)
    if key=="survival":
        assert excel["KM 1"].max_column==5 and excel["KM 2"].max_row>10
    rtf=exported(client,url,"rtf").decode("ascii")
    assert rtf.startswith(r"{\rtf1") and rtf.endswith("}") and meta["job"] in rtf
    assert rtf.count("{")==rtf.count("}") and r"\trhdr" in rtf
    assert "模拟数据" in rtf_to_text(rtf)
    if "figure" in result:
        png=client.get(url+"/export/png").content
        assert png.startswith(b"\x89PNG") and png.hex() in rtf and len(word.inline_shapes)==1
    else:
        assert client.get(url+"/export/png").status_code==404
    assert client.post(url+"/replay-package",json={"confirm_data":False}).status_code==422
    replay=client.post(url+"/replay-package",json={"confirm_data":True})
    assert replay.status_code==200
    with zipfile.ZipFile(io.BytesIO(replay.content)) as z:
        assert z.read("original.zip")==blob
        assert sha(z.read("replay/analysis.sas"))==meta["program_sha"]
        for part,digest in manifest["staged"].items():
            assert sha(z.read("replay/"+part))==digest
    assert client.post(url+"/review",json={"action":"submit"}).status_code in (403,422)
    print(key,meta["job"],meta["procedure"],"RC",meta["rc"],flush=True)


def test_sas_readers_from_native_sas_dataset():
    program="""libname local '.';
data local.table;
 length USUBJID $12 TRT01P $12;
 USUBJID='A-001'; TRT01P='A'; BASE=84.1; CHG=-3.2;output;
 USUBJID='A-002'; TRT01P='B'; BASE=75; CHG=.;output;
run;
libname trans xport 'table.xpt';
data trans.table; set local.table;run;
libname trans clear;
%step(files);"""
    def collect(path):
        return [read_table(n,(path/n).read_bytes()) for n in ("table.sas7bdat","table.xpt")]
    a,b=execute([],lambda _:program,collect)
    assert a==b
    assert a["rows"]==[dict(USUBJID="A-001",TRT01P="A",BASE="84.1",CHG="-3.2"),
                        dict(USUBJID="A-002",TRT01P="B",BASE="75",CHG="")]


def test_connection_and_reproduction(client):
    assert "ttest" in post(client,DEMO+"/sas/check")["steps"]
    item=post(client,DEMO+"/runs",ANCOVA)
    rid=item["id"]
    original=DEMO+"/runs/"+str(rid)
    repeated=post(client,original+"/reproduce")
    assert repeated["parent"]==rid and repeated["id"]!=rid
    assert repeated["result"]["numbers"]==item["result"]["numbers"]
    assert repeated["result"]["sas"]["job"]!=item["result"]["sas"]["job"]
    assert len(repeated["result"]["sas"]["compared"])==9
    package=client.post(DEMO+"/runs/"+str(repeated["id"])+"/replay-package",json={"confirm_data":True})
    with zipfile.ZipFile(io.BytesIO(package.content)) as z:
        assert "replay/ref_numbers.tsv" in z.namelist()
    assert client.get(original).json()==item
    source=exported(client,original,"zip")
    different=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(source)) as z, zipfile.ZipFile(different,"w") as z2:
        for name in z.namelist():
            z2.writestr(name,z.read(name) if name!="numbers.tsv" else b"difference\t999\n")
    with pytest.raises(SASFailure,match="PROC COMPARE"):
        analyse(Plan(**ANCOVA),[demo_tables()[0][1]],[],dict(code="TEST",demo=1),"demo",
                reference=(item["digest"],different.getvalue()))


def test_project_import_review_and_integrity(client,users,app):
    members={u["role"]:u["id"] for u in client.get("/api/accounts").json()}
    project=post(client,"/api/projects",{"code":"VAL-01","title":"权限验证项目"})
    url="/api/projects/"+str(project["id"])
    for role in ("reviewer","analyst"):
        post(client,url+"/members",{"uid":members[role],"grant":True})
    post(client,"/api/login",users["analyst"])
    table=demo_tables()[0][1]
    stream=io.StringIO(newline="")
    writer=csv.DictWriter(stream,fieldnames=table["columns"])
    writer.writeheader()
    writer.writerows(table["rows"])
    raw=stream.getvalue().encode("utf-8-sig")
    def upload():
        return client.post(url+"/files?kind=table&name=ADSL.csv",content=raw,
                           headers={"Content-Type":"application/octet-stream"})
    sent=upload()
    assert sent.status_code==201,sent.text[:180]
    assert upload().status_code==409
    fid=sent.json()["id"]
    info=client.get(url).json()["files"][0]["info"]
    assert info["missing"]==44 and info["sas"]["rc"]==0
    evidence=client.get(url+f"/files/{fid}/sas")
    with zipfile.ZipFile(io.BytesIO(evidence.content)) as z:
        assert json.loads(z.read("manifest.json"))["sha"]==sha(raw)
        assert "profile1.tsv" in z.namelist() and "input1.tsv" not in z.namelist()
    assert client.get(DEMO+f"/files/{fid}/sas").status_code==404
    args=ANCOVA|dict(dataset_id=fid,source="VAL-01 SAP v1.0",population="FAS",cutoff="2026-12-01",
                    output_id="T14.2.1",title="=2+3")
    item=post(client,url+"/runs",args)
    rid=item["id"]
    endpoint=url+f"/runs/{rid}"
    assert client.get(DEMO+f"/runs/{rid}/export/zip").status_code==404
    assert load_workbook(io.BytesIO(exported(client,endpoint,"xlsx")))["概览"]["A1"].data_type=="s"
    assert post(client,endpoint+"/review",{"action":"submit"})["state"]=="pending"
    assert client.post(endpoint+"/review",json={"action":"approved","comment":"self","checked":True}).status_code==403
    post(client,"/api/login",users["reviewer"])
    assert client.post(endpoint+"/replay-package",json={"confirm_data":True}).status_code==403
    approval={"action":"approved","comment":"模拟独立复核流程，核对测试编号 VAL-01。"}
    assert not client.post(endpoint+"/review",json=approval).is_success
    assert client.post(endpoint+"/review",json={"action":"returned","comment":""}).status_code==400
    approved=post(client,endpoint+"/review",approval|{"checked":True})
    assert approved["state"]=="approved" and approved["reviewer_name"]=="reviewer"
    assert approved["digest"]==item["digest"]
    assert client.post(endpoint+"/review",json=approval|{"checked":True}).status_code==409
    assert any(x["action"]=="确认复核清单" for x in client.get(url+"/audit").json())
    with storage.connect(app.state.path) as db:
        db.execute("UPDATE evidence SET archive=? WHERE rid=?",(b"changed",rid))
    assert client.get(endpoint+"/export/zip").status_code==409
    with storage.connect(app.state.path) as db:
        db.execute("UPDATE runs SET digest='changed' WHERE id=?",(rid,))
    assert client.get(endpoint).status_code==409


@pytest.mark.parametrize("body,reason",[
    (ANCOVA|{"dataset_id":3},"BAD_ID"),
    (ANCOVA|{"where":{"TRT01P":"安慰剂组"}},"CONTROL"),
    (ANCOVA|{"flag_value":"not in data"},"NO_ROWS"),
    (ANCOVA|{"value":"SEX"},"BAD_NUMBER"),
    (CASES["binary"][0]|{"event":"1","other":"0"},"BAD_CODES"),
    (MMRM|dict(visits=["第 1 周","第 12 周"]),"VISIT_CELL"),
    (MMRM|dict(base="AVAL"),"VISIT_CONST")
])
def test_sas_rejections_are_auditable(client,body,reason):
    r=client.post(DEMO+"/runs",json=body)
    assert r.status_code==422,r.text[:100]
    assert not client.get(DEMO).json()["runs"]
    event=client.get(DEMO+"/audit").json()[0]
    assert event["action"]=="SAS 阻断"
    job=event["detail"][:16]
    assert "SD_FAIL:"+reason in client.get(DEMO+"/failures/"+job).text


def test_visit_subset_and_reverse_direction(client):
    body=ANCOVA|dict(dataset_id=3,control="试验组",where={"PARAMCD":"SBP","AVISIT":"第 12 周"})
    n=post(client,DEMO+"/runs",body)["result"]["numbers"]
    assert n["difference"]==pytest.approx(2.03820300326571,abs=1e-9)
    assert n["p"]==pytest.approx(.15762385980111,abs=1e-9)
    assert n["lower"]==pytest.approx(-.79794854100431,abs=1e-9)
    assert n["upper"]==pytest.approx(4.87435454753573,abs=1e-9)
    assert n["groups"]==["试验组","安慰剂组"]


def test_primary_endpoint_from_original_csv():
    """Second SAS code path: derive change again, dummy-code treatment, fit with PROC REG."""
    import tempfile
    from pathlib import Path
    from statdesk.sas_engine import read_rows
    folder=Path(__file__).parents[1]/"examples"/"HZN-204"
    with tempfile.TemporaryDirectory() as tmp:
        csv_path=Path(tmp)/"ADSL.csv"
        csv_path.write_bytes((folder/"ADSL.csv").read_bytes())
        code=f"filename adslcsv '{csv_path}' encoding='utf-8';\n"
        code+=(folder/"verify_ancova.sas").read_text(encoding="utf-8")+"\n%step(independent);"
        rows=execute([],lambda _:code,lambda p:read_rows(p,"qc_ancova",7))
    assert len(rows)==1
    n,nt,*stats=rows[0]
    assert (n,nt)==("146","73")
    expected=CASES["ancova"][1]
    for key,stat in zip(["difference","se","lower","upper","p"],stats,strict=True):
        assert float(stat)==pytest.approx(expected[key],abs=1e-10)
    print("PROC REG raw CSV confirm",rows[0],flush=True)
