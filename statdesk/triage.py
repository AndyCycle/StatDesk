"""Map incoming work to supported SAS workflows without granting the model write access."""
import os
import re

from fastapi import APIRouter, Request
from pydantic import Field

from . import storage as store
from .access import DB, User, ProjectId, PARTNERS, REQUEST_LIMITS, lock_project, member
from .database import snapshot
from .agent import (TOOLS, OFFLINE_HINTS, SAFETY_CASE, NEGATION, stated_methods, unsupported,
                    positive_request, positive_sentences)
from .coordination import Form, check
from .models import Engine, complete, local_target
from .reporting import BLOCKED, LATE, MISSED, REVIEW, TODAY, UNISSUED, UNSIGNED, status_answer

router=APIRouter()
ROUTING="""你是临床试验统计任务分类员。根据请求选择最符合的一个类别。排除用户明确不要的分析。只输出 JSON 对象，tool 填类别名称。
qc = 数据质控，缺失、空值、唯一性、主键、重复，data quality or missing values
baseline = 描述基线特征和人口学，baseline demographics
welch = 独立两组均值比较，Welch t-test
ancova = 调整基线的协方差分析，ANCOVA
mmrm = 重复测量混合模型，MMRM
binary = 二分类结局，应答率，风险差，Fisher
survival = 生存曲线或生存时间，Kaplan-Meier，log-rank
ae = 不良事件，TEAE，ADAE，SOC，PT，adverse events
size = 估算样本量和把握度，sample size or power
sap = 起草统计分析计划，draft SAP
answer = 没有明确分析方法的需求"""
ROUTE_SCHEMA={"type":"object","properties":{"tool":{"type":"string","enum":[*TOOLS,"answer"]}},
              "required":["tool"],"additionalProperties":False}
OUTPUT_CODE=re.compile(r"(?<![a-z0-9])(?:[TLF]\d+(?:\.\d+)+|(?:QC|DESIGN)-\d+)(?![a-z0-9])",re.I)
EVIDENCE={
    "资料版本":re.compile(r"(?<![a-z])(?:SAP|Protocol|试验方案|统计分析计划|方案)\s*(?:v(?:ersion)?\.?|版本|第)?\s*\d+(?:\.\d+)*(?:版)?",re.I),
    "输出编号":OUTPUT_CODE,
    "分析集":re.compile(r"(?<![a-z0-9_])(?:FAS|ITT|mITT|PPS|SAF|SS|SAFFL|FASFL|ITTFL|PPROTFL)(?![a-z0-9_])|安全集|全分析集|符合方案集",re.I),
    "数据集":re.compile(r"(?<![a-z0-9_])AD(?:SL|AE|LB|QS|TTE|VS|CM|RS|EX|TR|MH|EG|PC|PP|PRO|IS|CE)(?![a-z0-9_])",re.I),
    "访视":re.compile(r"第\s*\d+\s*[周天月]|(?:week|day|visit)\s*\d+",re.I),
    "字典版本":re.compile(r"MedDRA\s*(?:v(?:ersion)?\.?)?\s*\d+(?:\.\d+)+",re.I),
    "日期":re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)"),
}


def evidence(text):
    """Quote only literal, positive mentions. No values feed a SAS plan."""
    quotes=[]
    for name,pattern in EVIDENCE.items():
        for value in dict.fromkeys(pattern.findall(text)):
            quotes.append({"label":name,"text":value})
    return quotes


def progress_question(text):
    if any(re.search(p,text,re.I) for p in (MISSED,REVIEW,TODAY,UNISSUED,UNSIGNED)):
        return True
    if re.search(r"进度|(?:任务|项目|输出|批次|交付|工作|当前)进展|谁负责|谁在跟进|何时交付|project status|"
                 r"(?:什么时候|何时|哪天|几号)(?:能|可以|会)?(?:拿到|收到|给到|交付|发出|定稿)|"
                 r"(?:复核|审核|审批)(?:完|通过|结束|完成)了?(?:吗|么|没)|(?:等|由)谁(?:复核|审批|审核)|"
                 r"到(?:哪一?步|哪(?:一)?个环节)了|(?:what|which) (?:stage|step) (?:is|are)|"
                 r"(?:查|看|问|核对).{0,15}排期|排期.{0,6}(?:如何|怎样|什么时候|哪天)|"
                 r"(?:发出|签收|交付)了(?:吗|没)|(?:是否|有没有|何时)(?:已经|已)?(?:发出|签收|交付)|"
                 r"\bstatus of .{0,40}(?:tables?|TFL|outputs?|tasks?|deliverables?|milestones?)\b|"
                 r"\b(?:tables?|outputs?|tasks?|deliverables?|milestones?)\b.{0,30}\b(?:late|delayed|blocked|behind schedule|due)\b|"
                 r"\b(?:late|delayed|blocked)\s+(?:tables?|outputs?|tasks?|deliverables?|milestones?)\b",text,re.I):
        return True
    if re.search(LATE+"|"+BLOCKED,text,re.I) and re.search(r"哪些|是否|有没有|交付|任务|项目|表格|输出|overdue|past due",text,re.I):
        return True
    if re.search(r"工时|成本|费用|合同|预算|timesheet|budget|invoice",text,re.I):
        return False
    return not stated_methods(text) and re.search(LATE+"|"+BLOCKED+r"|周报|排期|到期|项目状态|milestones?",text,re.I)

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
    progress_only: bool = False


def classify(target,engine,text):
    messages=[{"role":"system","content":ROUTING},{"role":"user","content":text}]
    result=complete(target,engine.model,messages,64,ROUTE_SCHEMA if engine.structured else None)
    tool=result["payload"].get("tool")
    check(isinstance(tool,str) and (tool=="answer" or tool in TOOLS),
          "本机模型未返回支持的流程代号。请核对模型或使用离线规则。",502)
    return {"tool":tool,"usage":result["usage"],"model":result["model"]}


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
    if re.search(SAFETY_CASE,text,re.I) or unsupported(positive) or progress_question(positive):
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


def request_draft(item,history):
    """Include only applicant supplements. Questions from reviewers cannot add work."""
    texts=[(None,item["body"])]+[(h["id"],h["note"]) for h in history if h["label"]=="补充资料"]
    sources,rows,warnings=[],[],[]
    codes={}
    for event_id,text in texts:
        outputs=draft_outputs(text,item["department"])
        sources.append({"event":event_id,"outputs":outputs})
        if unsupported(positive_request(text)) or re.search(SAFETY_CASE,text,re.I):
            warnings.append("说明中有超出模板范围的内容。")
        explicit={code.upper() for code in OUTPUT_CODE.findall(positive_request(text))}
        if explicit-set(codes)-{r["output"] for r in outputs}:
            warnings.append("原文中有未匹配到方法的输出编号，请核对范围。")
        if event_id and re.search(NEGATION+r"|更正|改为|改用|取代|替换|撤回|作废|以此为准|instead|replace|supersede|correction",text,re.I):
            warnings.append("补充回复中含更正或排除要求。")
        for row in outputs:
            key=row["output"]
            if key and codes.setdefault(key,row["tool"])!=row["tool"]:
                warnings.append(f"{key} 对应多种方法。")
            if row not in rows:
                rows.append(row)
    return {"sources":sources,"outputs":[] if warnings else rows,"draft_warnings":list(dict.fromkeys(warnings))}


def preflight(text,dept,engine,runtime,*,progress_only=False):
    """Suggest a route without reading project records or creating any work."""
    positive=positive_request(text)
    following,guide=GUIDE[dept]
    result={"department":dept,"next":following,"checklist":guide,"tools":[],"hints":[],
            "suggestion":None,"model":"离线工具","mode":"proposal","conflict":False,"outputs":[],
            "reference":"","evidence":[]}
    if re.search(SAFETY_CASE,text,re.I):
        result.update(mode="external",next="本平台不受理个例报告。请按机构流程使用专用安全性系统。",checklist=[])
    elif progress_only or progress_question(positive):
        result.update(mode="progress",next="按已授权的项目范围查询，未提交需求。",
                      checklist=["核对项目范围与筛选条件","区分计划日期、复核状态、发出与签收"])
    elif unsupported(positive):
        result.update(mode="manual",next="涉及模板未覆盖的方法。保留原问题，由统计师确认方法与验证方案。")
    else:
        outputs=draft_outputs(text,dept)
        methods=list(dict.fromkeys(o["tool"] for o in outputs))
        if engine.provider!="offline" and (methods or not re.search(NEGATION,text,re.I)):
            response=classify(local_target(engine,runtime),engine,text)
            result.update(model=response["model"],usage=response["usage"],suggestion=response["tool"])
        result.update(tools=methods,outputs=outputs,hints=[OFFLINE_HINTS[k] for k in methods],
                      conflict=result["suggestion"] not in (None,"answer",*methods))
        if re.search(NEGATION,text,re.I):
            result["hints"].append("含明确排除词的分句未自动拆分，请人工核对遗漏与范围。")
        if not methods:
            result.update(mode="clarify",next="请说明希望核对的对象、交付物及分析方法，或保留原文请统计负责人澄清。")
    if result["mode"] in ("proposal","clarify","manual"):
        result["evidence"]=evidence(positive)
        versions=[e["text"] for e in result["evidence"] if e["label"]=="资料版本"]
        if len(versions)==1:
            result["reference"]=versions[0]
    return result


@router.post("/triage")
def triage(project: ProjectId,body: Brief,user: User,db: DB,request: Request):
    engine=Engine() if body.progress_only else body.engine
    if request.app.state.training:
        check(engine.provider in ("offline","bundled"),"演练仅开放内置本机模型和离线规则。",403)
    engine=engine_access(engine,user,request.app.state)
    dept=user["role"] if user["role"] in PARTNERS else "stats"
    if engine.provider!="offline":
        db.commit()
    result=preflight(body.text,dept,engine,request.app.state.runtime,progress_only=body.progress_only)
    if result["mode"]=="progress":
        positive=positive_request(body.text)
        db.commit()
        snapshot(db)
        member(db,project,user["id"],user["role"])
        outputs=list(dict.fromkeys(k.upper() for k in OUTPUT_CODE.findall(positive)))
        result["progress"]=status_answer(db,project,user,positive,outputs,stated_methods(positive))
        db.commit()
    lock_project(db,project,user)
    store.audit(db,project,user["id"],"需求预检",f"{engine.provider} · {result['mode']} · 规则 {','.join(result['tools'])} · 模型 {result['suggestion'] or '未调用'}")
    return result
