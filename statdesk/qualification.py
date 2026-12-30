"""Offline intake qualification. Free text and the reference key are kept apart."""
import csv
import hashlib
import io
from typing import Literal

from pydantic import Field

from . import DeskError, VERSION, sas_engine, triage
from .agent import TOOLS
from .coordination import Form
from .data import sha
from .models import Engine
from .runtime import LocalRuntime, MODEL

COLUMNS=["case_id","department","expected","text"]
MODES={"clarify","manual","progress","external"}


class Case(Form):
    case_id: str=Field(pattern=r"^[A-Z][A-Z0-9_-]{0,31}$")
    department: Literal["DM","MW","PM","PV"]
    expected: str
    text: str=Field(min_length=1)


def read_cases(raw):
    cases={}
    try:
        source=csv.reader(io.StringIO(raw.decode("utf-8-sig"),newline=""),strict=True)
        if next(source,None)!=COLUMNS:
            raise DeskError("请保留工单验收模板的列名和顺序。")
        for n,fields in enumerate(source,2):
            try:
                row=Case(**dict(zip(COLUMNS,fields,strict=True)))
            except ValueError:
                raise DeskError(f"第 {n} 条请核对列数、代号、部门、内容及敏感凭据。") from None
            if row.case_id in cases:
                raise DeskError(f"第 {n} 条代号重复，请按一条工单一个代号填写。")
            if row.expected not in MODES:
                tools=row.expected.split("+")
                if not set(tools)<=TOOLS.keys() or len(set(tools))!=len(tools):
                    raise DeskError(f"第 {n} 条请核对预期类别或方法清单。")
                row.expected="+".join(sorted(tools))
            cases[row.case_id]=row
    except (UnicodeDecodeError,csv.Error):
        raise DeskError("请提供 UTF-8 编码的标准 CSV。") from None
    if not cases:
        raise DeskError("请填写已独立标注的验收工单。")
    samples={key.startswith("SAMPLE-") for key in cases}
    if len(samples)>1:
        raise DeskError("虚构示例与机构记录请分开验收。")
    return cases,samples.pop()


def observe(cases,runtime):
    engine=Engine(provider="bundled",model=MODEL)
    results={}
    try:
        for case in cases:
            response=triage.preflight(case.text,case.department.lower(),engine,runtime)
            route=response["mode"]
            if route=="proposal":
                route="+".join(sorted(response["tools"]))
            results[case.case_id]=(route,response["suggestion"] or "not-called")
    finally:
        runtime.stop()
    return results


def assess(source,destination,folder):
    if destination.suffix.lower()!=".zip" or not destination.parent.is_dir():
        raise DeskError("请在已有受控目录指定新的 ZIP 文件。")
    if destination.exists():
        raise DeskError("输出文件已存在，请指定新的 ZIP 文件名。")
    with source.open("rb") as stream:
        raw=stream.read(2_097_153)
    if len(raw)>2_097_152:
        raise DeskError("工单验收单次接受最多 2 MB 的 CSV。")
    cases,sample=read_cases(raw)
    runtime=LocalRuntime(folder)
    if not runtime.available:
        raise DeskError("工单验收需要本机模型及 llama.cpp，请核对本机模型目录。")
    sas_engine.require_installation()
    with runtime.weights.open("rb") as weights:
        fingerprint=hashlib.file_digest(weights,"sha256").hexdigest()
    first=observe(cases.values(),runtime)
    second=observe(reversed(cases.values()),LocalRuntime(folder))
    # Only validated identifiers and category codes enter the SAS input or the report.
    columns=["case_id","department","expected","route1","route2","model1","model2"]
    rows=[dict(zip(columns,(key,case.department,case.expected,first[key][0],second[key][0],
                            first[key][1],second[key][1]),strict=True)) for key,case in cases.items()]
    def program(_):
        title="虚构工单示例" if sample else "机构试用，须独立复核"
        return f"%let intake_title={title};\n"+sas_engine.template("qualification")
    def verify(path):
        summary=sas_engine.read_rows(path,"intake_summary",12)
        detail=sas_engine.read_rows(path,"intake_results",9)
        if summary[0][:2]!=["ALL",str(len(cases))] or [r[0] for r in detail]!=list(cases):
            raise DeskError("工单验收结果与输入代号不一致。")
    audit=dict(version=VERSION,tool="validate-intake",sample=sample,input_sha256=sha(raw),
               model=MODEL,model_sha256=fingerprint)
    _,_,package=sas_engine.execute([{"columns":columns,"rows":rows}],program,verify,audit=audit)
    with destination.open("xb") as output:
        output.write(package)
