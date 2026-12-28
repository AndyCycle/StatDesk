"""Opt-in local export of the exact program inputs used for a successful SAS batch."""
import io
import json
import zipfile

from . import DeskError, VERSION
from .analysis import source_tables
from .data import sha
from .plan import Plan
from .sas_engine import stage
from .storage import get_archive, inputs_for


def package(db, item):
    pid=item["pid"]
    plan=Plan(**item["plan"])
    tables,inputs=inputs_for(db,pid,plan)
    if inputs != item["inputs"] or item["version"] != VERSION:
        raise DeskError("输入快照或工作台版本已改变，无法导出原分析包。",409)
    staged={f"input{i}.tsv":stage(t,i)[1] for i,t in enumerate(source_tables(plan,tables),1)}
    if item["result"]["sas"].get("compared"):
        with zipfile.ZipFile(io.BytesIO(get_archive(db,pid,item["parent"]))) as original:
            for name in item["result"]["sas"]["compared"]:
                staged["ref_"+name+".tsv"]=original.read(name+".tsv")
    archive=get_archive(db,pid,item["id"])
    stream=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(archive)) as original,zipfile.ZipFile(stream,"w",zipfile.ZIP_DEFLATED) as z:
        manifest=json.loads(original.read("manifest.json"))
        if manifest.get("staged")!={k:sha(v) for k,v in staged.items()}:
            raise DeskError("原作业未记录完整的输入校验值，或重建输入与作业不一致。已停止导出。",409)
        for name in ("analysis.sas","startup.sas","columns.json","manifest.json"):
            z.writestr("replay/"+name,original.read(name))
        for name,content in staged.items():
            z.writestr("replay/"+name,content)
        z.writestr("original.zip",archive)
        z.writestr("README.txt",INSTRUCTIONS.encode("utf-8-sig"))
    return stream.getvalue()


INSTRUCTIONS = r"""StatDesk / SAS 9.4 · 受控复算包
本包包含该作业使用的行级数据或 SAP 章节。请仅在已获授权的内部环境中解压。
original.zip 是原始 SAS 存档，含源程序、日志、输出、变量映射和 SHA-256 清单。
replay 是独立运行副本，input*.tsv 为 UTF-8 无表头的规范化输入。数值字段按程序转换。
如为同程序复算，还包含 ref_*.tsv 作为 PROC COMPARE 参照。
请保留机构原始数据和数据字典。本包不替代源数据库、定义文件、SAP 或独立验证。

建议将每次作业解压到新的受控英文目录，勿覆盖已有作业。先核对 manifest.json 中 files 与 staged 的散列值。
在 PowerShell 进入 replay 目录，按本机安装位置修改 SAS 可执行文件路径，然后逐行执行以下命令。

$sas = 'E:\SAS\SASHome\SASFoundation\9.4\sas.exe'
$cfg = Join-Path (Split-Path $sas) 'nls\u8\sasv9.cfg'
$dir = New-Item -ItemType Directory -Path ('work_' + [guid]::NewGuid().ToString('N'))
$job = Start-Process -FilePath $sas -WindowStyle Hidden -WorkingDirectory $PWD -Wait -PassThru -ArgumentList "-config ""$cfg"" -sysin analysis.sas -log replay.log -print replay.lst -noterminal -nosplash -nostatuswin -noicon -noxcmd -autoexec startup.sas -sasuser ""$dir"" -work ""$dir"" -locale en_US -encoding UTF-8 -sysparm STATDESK"
$job.ExitCode

检查返回码、replay.log 中全部错误、警告、异常 NOTE 及 SD_BEGIN、SD_STEP、SD_END，逐项与原始存档核对。
程序打印的是原作业来源和时间，重放工作目录和日志须另按本机构流程登记。
打开本包 TSV 时使用纯文本阅读器。避免用电子表格工具自动解析数据、编码及公式。
复算结束后请依照机构 SOP 管理整个解压目录和临时目录。"""
