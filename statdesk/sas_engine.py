"""SAS 9.4 execution boundary. Only server-owned templates are submitted."""
import csv
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid
import zipfile

from . import DeskError, VERSION
from .data import sha, encode

DEFAULT_SAS = r"E:\SAS\SASHome\SASFoundation\9.4\sas.exe"
DEFAULT_BRIDGE = r"E:\SAS\codex-sas-research\sas-bridge.ps1"
TEMPLATES = Path(__file__).parent / "sas"
# SAS is a GUI executable on Windows. CREATE_NO_WINDOW alone only hides a console.
BACKGROUND = ["-noterminal","-nosplash","-nostatuswin","-noicon"]
CHECKS = {
    "NO_ROWS": "筛选后没有数据，请检查分析集、访视与参数。",
    "BAD_NUMBER": "用于分析的变量存在非数值、超长或无效数字，请先质控。",
    "BAD_CODES": "事件标记含未指定的编码，请核对事件与非事件定义。",
    "TIME": "生存时间不能小于零。",
    "RISK_GRID":"最后一个在险时点不能早于最长随访时间。请按方案延长时点范围或留空使用自动刻度。",
    "BAD_ID": "分析集受试者编号有缺失或重复。请按参数和访视筛选到每人一条记录。",
    "BAD_GROUP": "分组存在缺失、名称过长或组数不符，请核对组别。",
    "RESERVED": "总体为保留的汇总列名称，请调整该治疗组名称。",
    "VISIT_KEY": "受试者、治疗组或访视缺失，或同一受试者在同一访视有多条记录。请核对参数和访视。",
    "VISIT_CONST": "同一受试者的治疗组或基线值跨访视不一致，请核对长表。",
    "VISIT_CELL": "部分访视缺少某治疗组的有效观察值，请核对访视顺序、编码和分析集。",
    "CONVERGENCE": "混合模型未收敛、Hessian 矩阵非正定或协方差参数缺失。请复核模型与数据。",
    "CONTROL": "需保留恰好两个组，且必须包含指定对照组。",
    "INSUFFICIENT": "完整观察数不足或无有效组内变异，无法进行该分析。",
    "NO_EVENTS": "没有可比较的事件，无法估计组间差异。请核对事件编码。",
    "SINGULAR": "模型不可估或残差方差为零，请检查共线性与结局变异。",
    "AE_LINK": "治疗期事件缺少编号、无法匹配受试者、编码缺失或受试者主键不唯一。",
    "AE_FLAG": "没有与给定治疗期标志匹配的记录。请确认标志值和数据范围。",
    "LEVELS": "单个分类变量超过 50 个水平或名称过长，请核对变量类型。",
    "QUALITY": "SAS 内部一致性检查未通过，请复核输入及分析计划。",
    "QC_INPUT": "独立核对表包含缺失值或超出 SAS 读取范围的数值。",
    "CROSSCHECK": "两种 SAS 计算路径交叉核对不一致，已阻止入库。请核对分析程序和日志。",
    "REPRO": "PROC COMPARE 发现复算结果与原记录有差异，已阻止发布。请查看作业日志。",
    "EXTREME": "数值超出当前显示精度或方法范围，请核对单位和数值范围。",
}
LOG_PROBLEM = re.compile(
    r"^\s*(?:ERROR|WARNING|FATAL|错误|警告)(?:\s+\d+(?:-\d+)?)?\s*[:：]|"
    r"^\s*NOTE: .*(?:uninitialized|invalid data|invalid argument|missing values were generated|"
    r"division by zero|mathematical operations could not|character values have been converted|"
    r"numeric values have been converted|more than one data set with repeats of by values|"
    r"went to a new line|did not converge|failed to converge|repeats of by values|"
    r"truncated|lost card|unable to transcode|not positive definite|not full rank|"
    r"未初始化|无效数据|非法参数|被截断)", re.I | re.M)


def template(name):
    return (TEMPLATES / (name+".sas")).read_text(encoding="utf-8")


def configuration():
    exe = Path(os.getenv("STATDESK_SAS_EXE", DEFAULT_SAS))
    cfg = Path(os.getenv("STATDESK_SAS_CONFIG", exe.parent/"nls"/"u8"/"sasv9.cfg"))
    return exe, cfg


def status():
    exe,cfg = configuration()
    return {"installed": exe.is_file() and cfg.is_file(), "bridge": bridge_path().is_file(),
            "mode": "SAS 9.4 · 独立批处理", "encoding": "UTF-8"}


def health_check():
    program = """
ods output TTests=sd_test;
proc ttest data=sashelp.class;
 class sex;
 var height;
run;
ods output close;
%step(ttest);
%assert_obs(sashelp.class,19);
%assert_obs(sd_test,2);
"""
    _,meta,_ = execute([], lambda _:program,lambda _:None,audit={},require_report=False)
    return meta


def bridge_path():
    return Path(os.getenv("STATDESK_SAS_BRIDGE", DEFAULT_BRIDGE))


def background_start():
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    return {"creationflags":subprocess.CREATE_NO_WINDOW,"startupinfo":startup}


def bridge_action(file=None):
    """The existing desktop bridge is limited to status and editor display."""
    bridge = bridge_path()
    if not bridge.is_file():
        raise DeskError("未找到 sas-bridge.ps1。请配置 STATDESK_SAS_BRIDGE。")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    cmd = [str(shell), "-NoProfile", "-NonInteractive", "-STA", "-File", str(bridge),
           "-Action", "OpenProgram" if file else "Status"]
    if file:
        cmd += ["-Value", str(file.resolve())]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=30, **background_start())
        if proc.returncode:
            raise DeskError("请打开一个空闲的桌面 SAS 会话，并确认 SAS.Application 和桥接脚本可用。", 409)
        data = json.loads(proc.stdout.decode("utf-8", "replace"))
    except (subprocess.TimeoutExpired, ValueError, OSError):
        raise DeskError("桌面 SAS 桥接未响应，未提交分析。", 502) from None
    return {"pid": data["ProcessId"], "busy": bool(data["Busy"]), "action": data["Action"]}


def literal(text: str) -> str:
    """A UTF-8 SAS hex literal cannot expand macro references or close a statement."""
    if len(text.encode()) > 500:
        raise DeskError("筛选值或字段标签过长。")
    return "'"+text.encode("utf-8").hex().upper()+"'x" if text else "' '"


def stage(table, index):
    cols = table["columns"]
    names = {c: f"c{i:03}" for i,c in enumerate(cols,1)}
    widths = {c:1 for c in cols}
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter="\t", quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    for row in table["rows"]:
        for c in cols:
            value = row[c]
            if "\r" in value or "\n" in value or "\t" in value:
                raise DeskError("分析表含换行或制表符，请先整理为每个单元格一个值。")
            widths[c] = max(widths[c],len(value.encode("utf-8")))
        writer.writerow(row[c] for c in cols)
    definitions = "\n".join(f"  length {names[c]} $ {widths[c]}; label {names[c]}={literal(c)};" for c in cols)
    inputs = "\n    ".join(f"{names[c]} :$"+str(widths[c])+"." for c in cols)
    code = f"""/* Input {index}: {len(cols)} fields. Alias mapping in columns.json. */
data sd_input{index};
{definitions}
  infile 'input{index}.tsv' encoding='utf-8' dsd dlm='09'x truncover lrecl=16777216;
  input {inputs};
run;
%step(import{index});
%assert_obs(sd_input{index},{len(table['rows'])});
"""
    return names, stream.getvalue().encode("utf-8"), code


def read_rows(path, name, length=None):
    file=path/(name+".tsv")
    if not file.is_file():
        raise DeskError(f"SAS 缺少预期输出 {name}，未发布结果。",502)
    with file.open(encoding="utf-8-sig",newline="") as stream:
        rows=list(csv.reader(stream, delimiter="\t",strict=True))
    if not rows or (length and any(len(row)!=length for row in rows)):
        raise DeskError(f"SAS 输出 {name} 的行列不完整，未发布结果。",502)
    return rows


class SASFailure(DeskError):
    def __init__(self, message, job, log):
        super().__init__(message, 422)
        self.job = job
        self.log = log


def verify(log, rc, jid):
    stop = re.search(r"^SD_FAIL:([A-Z_]+)",log,re.M)
    if stop:
        raise SASFailure(CHECKS.get(stop[1],"SAS 输入校验失败。"), jid, log)
    begin = re.findall(rf"^SD_BEGIN {jid} SAS=(\S+) ENC=(\S+)",log,re.M)
    end = re.findall(rf"^SD_END {jid} SYSCC=(\d+) SYSERR=(\d+)",log,re.M)
    steps = re.findall(r"^SD_STEP (\w+) SYSERR=(\d+) SYSCC=(\d+)",log,re.M)
    issue = LOG_PROBLEM.search(log)
    if (rc or len(begin)!=1 or begin[0][1].lower()!="utf-8" or end!=[("0","0")] or not steps or steps[-1][0]!="finish"
            or any(err!="0" or cc!="0" for _,err,cc in steps) or issue):
        hint = "日志存在错误、警告或异常提示" if issue else "缺少正确的作业标记或步骤状态异常"
        raise SASFailure(f"SAS 作业未通过检查（返回码 {rc}，{hint}）。请在操作日志中查看。", jid, log)
    return {"job":jid, "engine":"SAS", "version":begin[0][0], "encoding":begin[0][1], "rc":rc,
            "steps":[s[0] for s in steps], "warnings":0, "errors":0}


def bundle(folder, meta):
    stream = io.BytesIO()
    names = ["analysis.sas", "analysis.log", "startup.sas", "columns.json", "tfl.html", "procedures.html", "figure.png"]
    names += [p.name for p in sorted(folder.glob("*.tsv")) if not p.name.startswith(("input","ref_"))]
    files = {}
    meta["staged"]={p.name:sha(p.read_bytes()) for pattern in ("input*.tsv","ref_*.tsv") for p in folder.glob(pattern)}
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
        for name in names:
            path = folder/name
            if path.is_file():
                data = path.read_bytes()
                z.writestr(name,data)
                files[name]=sha(data)
        z.writestr("manifest.json",json.dumps({**meta,"files":files},ensure_ascii=False,indent=2).encode())
    return stream.getvalue()


def reference_program(folder, reference):
    """Compare frozen reporting datasets, including unrounded outputs and KM coordinates."""
    code = [template("reproduce")]
    with zipfile.ZipFile(io.BytesIO(reference)) as archived:
        names = [n[:-4] for n in archived.namelist() if re.fullmatch(r"[a-z0-9_]+\.tsv", n)]
        if not {"metrics","numbers"} <= set(names):
            raise DeskError("原记录缺少 SAS 输出数据，不能复算。",409)
        for name in names:
            (folder/("ref_"+name+".tsv")).write_bytes(archived.read(name+".tsv"))
            code.append(f"%sd_compare({name});")
    return "\n".join(code), names


def require_installation():
    exe, cfg = configuration()
    if not exe.is_file() or not cfg.is_file():
        raise DeskError("未检测到 SAS 9.4 或 UTF-8 配置。请检查安装路径，分析未运行。",503)
    return exe,cfg


def execute(tables, build, collect, *, audit=None, reference=None, require_report=True):
    exe,cfg=require_installation()
    job = uuid.uuid4().hex[:16]
    with tempfile.TemporaryDirectory(prefix="StatDesk_",dir=os.getenv("STATDESK_SAS_TEMP")) as tmp:
        folder=Path(tmp)
        if not str(folder).isascii():
            raise DeskError("此版本 SAS 要求工作目录使用英文路径。请将 STATDESK_SAS_TEMP 设为可写的英文目录。",503)
        aliases, imports=[],[]
        for i, table in enumerate(tables,1):
            mapping,content,code=stage(table,i)
            aliases.append(mapping)
            (folder/f"input{i}.tsv").write_bytes(content)
            imports.append(code)
        (folder/"columns.json").write_text(encode(aliases),encoding="utf-8")
        plan_code = build(aliases)
        compared = []
        if reference:
            compare_code, compared = reference_program(folder, reference)
            plan_code += "\n" + compare_code
        code = "\n".join([f"/* StatDesk {VERSION} | batch only | {job} */",
                          f"%let sd_job={job};", template("common"), *imports, plan_code,template("end")])
        (folder/"analysis.sas").write_bytes(code.encode("utf-8"))
        (folder/"startup.sas").write_bytes(b"/* StatDesk: isolated initialization. */\r\n")
        cmd = [str(exe),"-config",str(cfg),"-sysin","analysis.sas","-log","analysis.log","-print","analysis.lst",
               *BACKGROUND,"-noxcmd","-autoexec","startup.sas","-sasuser",tmp,"-work",tmp,
               "-locale","en_US","-encoding","UTF-8","-sysparm","STATDESK"]
        start=time.monotonic()
        try:
            env={k:v for k,v in os.environ.items() if not k.upper().startswith("STATDESK_")}
            proc=subprocess.run(cmd,cwd=folder,env=env,**background_start(),timeout=240)
        except subprocess.TimeoutExpired:
            raise SASFailure("独立 SAS 批处理超过 240 秒，已关闭该作业。",job,"SAS batch timeout") from None
        except OSError:
            raise DeskError("无法启动 SAS，请核对程序和执行权限。",503) from None
        logpath=folder/"analysis.log"
        log=logpath.read_text(encoding="utf-8-sig",errors="replace") if logpath.exists() else ""
        meta=verify(log,proc.returncode,job)
        if compared:
            matches = re.findall(r"^SD_MATCH (\w+) SYSINFO=0$",log,re.M)
            if matches != compared:
                raise SASFailure("未获得全部 PROC COMPARE 比较结果。",job,log)
            meta["compared"] = matches
        meta.update(seconds=round(time.monotonic()-start,2),program_sha=sha(code.encode()),log_sha=sha(logpath.read_bytes()))
        try:
            data=collect(folder)
        except (ValueError,KeyError,IndexError,csv.Error,DeskError) as err:
            raise SASFailure(f"SAS 结果结构校验未通过（{err if isinstance(err,DeskError) else type(err).__name__}）。",job,log) from None
        if audit is None:
            return data
        report = folder/"tfl.html"
        if require_report and (not report.is_file() or b"</html>" not in report.read_bytes().lower()):
            raise SASFailure("未生成完整的 SAS ODS 报表，已阻止发布。",job,log)
        return data,meta,bundle(folder, {**meta,**audit})
