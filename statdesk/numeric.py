"""Compare a reviewer's independent scalar results with the frozen SAS numbers table."""
import csv
import io
import json
import re
import zipfile

from . import VERSION, DeskError, sas_engine as sas, storage as store
from .coordination import check
from .data import sha

HEADER=["key","value","run_digest"]
CONTINUOUS={"p","difference","se","df","t","lower","upper","chi_square","power"}
DECIMAL=re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?")
COUNT=re.compile(r"[0-9]+(?:\.0+)?")


def read_tsv(archive,name):
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        return list(csv.reader(io.StringIO(z.read(name+".tsv").decode("utf-8-sig")),delimiter="\t"))


def original(db,pid,run):
    return dict(read_tsv(store.get_archive(db,pid,run["id"]),"numbers"))


def form(run,keys,sample=None):
    text=io.StringIO(newline="")
    out=csv.writer(text)
    out.writerow(HEADER)
    for k in keys:
        out.writerow([k,sample[k] if sample else "",run["digest"]])
    return text.getvalue().encode("utf-8-sig")


def staged(raw,digest,expected):
    check(len(raw)<=64*1024,"数值核对表上限 64 KB。",413)
    try:
        rows=list(csv.reader(io.StringIO(raw.decode("utf-8-sig")),strict=True))
    except (UnicodeDecodeError,csv.Error):
        raise DeskError("请使用 UTF-8 编码的 CSV 核对表。",422) from None
    check(rows and rows[0]==HEADER and len(rows)==len(expected)+1 and all(len(r)==3 for r in rows),
          "请使用本版核对模板并保留所有列和指标。",422)
    values={}
    for key,value,version in rows[1:]:
        check(key in expected and key not in values,"核对表包含未知或重复指标。",422)
        check(version==digest,"核对表不属于本次分析，请核对版本。")
        pattern=DECIMAL if key in CONTINUOUS else COUNT
        check(len(value)<=32 and pattern.fullmatch(value),f"{key} 须填写原始数值，计数须为非负整数。",422)
        values[key]=value
    return {"columns":["metric","reported","independent"],
            "rows":[{"metric":k,"reported":expected[k],"independent":values[k]} for k in sorted(expected)]}


def compare(table,run,user,source_sha):
    audit={"application":VERSION,"author":user["name"],"procedure":"COMPARE",
           "source_sha":source_sha,"digest":run["digest"],"rid":run["id"]}
    def collect(path):
        (state,count),=sas.read_rows(path,"qc_status",2)
        check(state in ("match","mismatch") and int(count)>=0,"SAS 核对状态无效。")
        check(len(sas.read_rows(path,"checks",5))==len(table["rows"]),"核对输出缺行。")
        return state
    return sas.execute([table],lambda _:sas.template("numeric_check"),collect,audit=audit,require_report=False)


def verify(row):
    check(row["archive"] and sha(row["archive"])==row["archive_sha"],"数值核对存档校验失败。")
    with zipfile.ZipFile(io.BytesIO(row["archive"])) as z:
        meta=json.loads(z.read("manifest.json"))
    check(all(meta[k]==row[k] for k in ("digest","rid","source_sha","job"))
          and read_tsv(row["archive"],"qc_status")[0][0]==row["status"],"数值核对记录与存档不一致。")


def details(row):
    info=dict(row)
    archive=info.pop("archive")
    if archive is not None:
        verify(row)
        info["rows"]=read_tsv(archive,"checks")
    return info


def proof(db,run,reviewer,required):
    row=db.execute("SELECT * FROM numeric_checks WHERE rid=? ORDER BY id DESC LIMIT 1",(run["id"],)).fetchone()
    if row is None:
        check(not required,"本批次要求所有输出通过独立数值核对，请先核对当前版本。")
        return None
    check(row["uid"]==reviewer and row["digest"]==run["digest"] and row["status"]=="match",
          "存在未通过的独立数值核对，请解决差异后重新核对，或退回主程。")
    verify(row)
    return row["id"]
