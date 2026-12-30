"""Offline paired pilot assessment. Only coded operational data enter the SAS job."""
import csv
import io
import re

from . import DeskError, VERSION, sas_engine
from .data import sha

COLUMNS=("pair_id department kind usual_status usual_labor usual_elapsed usual_returns "
         "desk_status desk_labor desk_elapsed desk_returns comparison incident").split()
STATES={"ACCEPTED","OPEN"}


def trial_table(raw):
    try:
        source=csv.reader(io.StringIO(raw.decode("utf-8-sig"),newline=""),strict=True)
        if next(source,None)!=COLUMNS:
            raise DeskError("请使用试用评估模板，保留原列名和顺序。")
        rows=[]
        seen=set()
        for i,cells in enumerate(source,2):
            if len(cells)!=len(COLUMNS):
                raise DeskError(f"第 {i} 条记录列数有误。")
            pair,dept,kind,old,labor,elapsed,returns,new,work,duration,redo,check,incident=cells
            if (not re.fullmatch(r"[A-Z][A-Z0-9_-]{0,31}",pair) or pair in seen
                    or dept not in {"DM","MW","PM","PV"} or kind not in {"NEW","REVISION"}):
                raise DeskError(f"第 {i} 条记录请核对唯一配对代号、部门和新增或修订标记。")
            if (old not in STATES or new not in STATES or incident not in {"0","1"}
                    or check not in {"MATCH","DIFFERENT","UNCHECKED"}
                    or ("OPEN" in (old,new) and check!="UNCHECKED")):
                raise DeskError(f"第 {i} 条记录请核对签收、重大偏差和独立比对状态。未签收项填 UNCHECKED。")
            if not all(re.fullmatch("[0-9]{1,7}",n) for n in (labor,elapsed,returns,work,duration,redo)):
                raise DeskError(f"第 {i} 条记录的分钟数和退回次数须为 0 到 9999999 的整数。")
            seen.add(pair)
            rows.append(dict(zip(COLUMNS,cells)))
    except (UnicodeDecodeError,csv.Error):
        raise DeskError("请使用 UTF-8 编码的标准 CSV。") from None
    if not rows:
        raise DeskError("请先填写试用配对记录。")
    samples={pair.startswith("SAMPLE-") for pair in seen}
    if len(samples)>1:
        raise DeskError("示例和现场记录请分开评估。")
    return {"columns":COLUMNS,"rows":rows},samples.pop()


def assess(source,destination):
    if destination.suffix.lower()!=".zip" or not destination.parent.is_dir():
        raise DeskError("请在已有受控目录指定新的 ZIP 文件。")
    if destination.exists():
        raise DeskError("输出文件已存在，请指定新的 ZIP 文件名。")
    with source.open("rb") as stream:
        raw=stream.read(2_097_153)
    if len(raw)>2_097_152:
        raise DeskError("配对评估单次接受最多 2 MB 的 CSV。")
    table,sample=trial_table(raw)
    def program(_):
        title="虚构工时示例，不能据此判断平台表现" if sample else "试用记录，须由机构独立复核"
        return f"%let pilot_title={title};\n"+sas_engine.template("pilot")
    def verify(folder):
        result=sas_engine.read_rows(folder,"pilot_summary",15)
        if result[0][:2]!=["ALL","ALL"]:
            raise DeskError("试用评估输出缺少总体记录。")
    audit=dict(version=VERSION,tool="pilot",sample=sample,input_sha256=sha(raw))
    _,_,package=sas_engine.execute([table],program,verify,audit=audit)
    with destination.open("xb") as handle:
        handle.write(package)
