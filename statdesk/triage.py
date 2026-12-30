"""Map incoming work to supported SAS workflows without granting the model write access."""
import os
import re

from fastapi import APIRouter, Request
from pydantic import Field

from . import storage as store
from .access import DB, User, ProjectId, PARTNERS, REQUEST_LIMITS, lock_project
from .agent import (OFFLINE_HINTS, SAFETY_CASE, NEGATION, stated_methods, unsupported,
                    ask_model, positive_request, positive_sentences)
from .coordination import Form, check
from .models import Engine, local_target

router=APIRouter()
OUTPUT_CODE=re.compile(r"(?<![a-z0-9])(?:[TLF]\d+(?:\.\d+)+|(?:QC|DESIGN)-\d+)(?![a-z0-9])",re.I)

GUIDE={
    "mw":("注明 CSR 章节和表壳编号，引用时逐项核对签发清单。",
          ["报告章节及用途","方案与 SAP 版本","目标访视、分析集与比较方向","表壳、图注和输出格式"]),
    "dm":("登记传输编号及快照，将质控差异返回数据管理确认。",
          ["传输批号与截止日期","表名、粒度与联合键","分析集标记和关联关系","差异登记与关闭依据"]),
    "pv":("确认安全集与事件口径，按约定核对汇总表。个例报告继续走机构安全性系统。",
          ["安全集与实际治疗组","数据截止日和编码版本","治疗期事件定义与窗口","发生人数、例次与核对负责人"]),
    "pm":("核对交付范围、优先级、责任人和依赖，按批次跟踪承诺日期。",
          ["里程碑和计划日期","范围与交付物清单","主程、复核人和替补","未解决依赖与升级路径"]),
    "stats":("按需求拆分输出，确定数据版本并分派主程与独立复核人。",
             ["批准的方案、SAP 与表壳版本","分析集和截止日期","分析方法、方向和缺失处理","交付编号与接收人"]),
}


class Brief(Form):
    text: str = Field(min_length=1)
    engine: Engine = Field(default_factory=Engine)


def engine_access(engine,user,state):
    if engine.provider=="managed":
        check(state.team_mode and state.managed,"未启用服务器指定的本地模型。",403)
        return state.managed
    if state.team_mode:
        check(engine.provider in ("offline","bundled","intranet"),"共享服务仅开放由机构配置的模型。",403)
        if engine.provider=="intranet":
            check(os.getenv("STATDESK_LAN_URL","").startswith("https://"),"团队内网模型需要 HTTPS。",403)
    if user["role"] in PARTNERS:
        check(engine.provider in ("offline","bundled"),"协作账户仅可使用离线规则或机构指定的本地模型。",403)
    return engine


def draft_outputs(text,department):
    """Preserve explicit output codes. Subject sets, owners and tables always need confirmation."""
    sentences=list(positive_sentences(text))
    positive="；".join(sentences)
    if re.search(SAFETY_CASE,text,re.I) or unsupported(positive):
        return []
    permitted=REQUEST_LIMITS.get(department)
    methods=stated_methods(positive)
    rows=[]
    for sentence in sentences:
        # A comma can introduce more detail about the same numbered output (e.g. TEAE, ADAE).
        single=len(OUTPUT_CODE.findall(sentence))==1 and len(stated_methods(sentence))==1
        for clause in [sentence] if single else sentence.split("；"):
            explicit=OUTPUT_CODE.findall(clause)
            mentioned=[k for k in stated_methods(clause) if k in methods and (not permitted or k==permitted)]
            code=explicit[0].upper() if len(explicit)==len(mentioned)==1 else ""
            for tool in mentioned:
                row={"output":code,"tool":tool}
                if row not in rows:
                    rows.append(row)
    return rows


@router.post("/triage")
def triage(project: ProjectId,body: Brief,user: User,db: DB,request: Request):
    engine=body.engine
    if request.app.state.training:
        check(engine.provider in ("offline","bundled"),"演练仅开放内置本机模型和离线规则。",403)
    engine=engine_access(engine,user,request.app.state)
    dept=user["role"] if user["role"] in PARTNERS else "stats"
    text=body.text
    positive=positive_request(text)
    following,guide=GUIDE[dept]
    result={"department":dept,"next":following,"checklist":guide,"tools":[],"hints":[],
            "suggestion":None,"model":"离线工具","mode":"proposal","conflict":False,"outputs":[]}
    if re.search(SAFETY_CASE,text,re.I):
        result.update(mode="external",next="本平台不受理个例报告。请按机构流程使用专用安全性系统。",checklist=[])
    elif unsupported(positive):
        result.update(mode="manual",next="涉及模板未覆盖的方法。保留原问题，由统计师确认方法与验证方案。")
    elif re.search(r"进度|周报|排期|阻塞|延期|到期|项目状态|overdue|milestones?|project status",positive,re.I) and not stated_methods(positive):
        result.update(mode="progress",next="打开进度简报，检查受阻、到期和待签收项。")
    else:
        outputs=draft_outputs(text,dept)
        methods=list(dict.fromkeys(o["tool"] for o in outputs))
        if engine.provider!="offline":
            db.commit()
            response=ask_model(local_target(engine,request.app.state.runtime),engine.model,text,[],[],
                               limit=320,structured=engine.structured)
            result.update(model=response["model"],usage=response["usage"],suggestion=response["tool"])
        result.update(tools=methods,outputs=outputs,hints=[OFFLINE_HINTS[k] for k in methods],
                      conflict=result["suggestion"] not in (None,"answer",*methods))
        if re.search(NEGATION,text,re.I):
            result["hints"].append("含明确排除词的分句未自动拆分，请人工核对遗漏与范围。")
        if not methods:
            result.update(mode="clarify",next="请说明希望核对的对象、交付物及分析方法，或保留原文请统计负责人澄清。")
    lock_project(db,project,user)
    store.audit(db,project,user["id"],"需求预检",f"{engine.provider} · {result['mode']} · 规则 {','.join(result['tools'])} · 模型 {result['suggestion'] or '未调用'}")
    return result
