"""Synthetic department requests. Expected tools are a software regression set, not a model score."""
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from statdesk import agent
from statdesk.training import practice

# Role, utterance, intended action, unambiguous supported methods.
REQUESTS=[
    ("mw","请列出 T14.1.1 基线表；T14.2.1 第十二周 ANCOVA。","proposal",["baseline","ancova"]),
    ("mw","按 SAP v2.0 对 CHG 做 ANCOVA，比较两组调整均值。","proposal",["ancova"]),
    ("mw","暂时不做生存分析，只需要基线汇总。","proposal",["baseline"]),
    ("mw","不要运行 MMRM。","clarify",[]),
    ("mw","请做 MMRM，不需要 Welch t 检验。","proposal",["mmrm"]),
    ("mw","Do not run Cox. Please prepare Kaplan-Meier curves.","proposal",["survival"]),
    ("mw","请用 Cox 比例风险模型分析事件。","manual",[]),
    ("mw","Sample size for a time-to-event endpoint","manual",[]),
    ("mw","Please compute sample size for two proportions.","manual",[]),
    ("mw","请拟定统计分析计划 SAP 初稿。","proposal",["sap"]),
    ("mw","请按组给出第 12 周应答率和 Fisher 检验。","proposal",["binary"]),
    ("mw","Compare two independent groups using Welch's t-test.","proposal",["welch"]),
    ("mw","Stratified log-rank test for time to relapse","manual",[]),
    ("mw","Multiple imputation followed by ANCOVA","manual",[]),
    ("mw","请给我一个结果。","clarify",[]),
    ("pm","请给本周工作进度与到期清单。","progress",[]),
    ("pm","Which outputs are overdue?","progress",[]),
    ("pm","估计两独立组连续终点的样本量。","proposal",["size"]),
    ("pm","两组非劣效样本量估算","manual",[]),
    ("dm","核查 ADSL 缺失率和 USUBJID 重复。","proposal",["qc"]),
    ("dm","Please check duplicate subject identifiers and missing values.","proposal",["qc"]),
    ("dm","请绘制生存曲线。","clarify",[]),
    ("pv","请按 SOC 和 PT 汇总 TEAE。","proposal",["ae"]),
    ("pv","Summarize treatment-emergent adverse events by SOC and PT.","proposal",["ae"]),
    ("pv","请上报 SAE 个例","external",[]),
    ("pv","请立即上报 SAE","external",[]),
    ("pv","Submit an individual case safety report","external",[]),
    ("pv","Please report a serious adverse event immediately.","external",[]),
    ("pv","汇总 SAE 发生人数与例次，不含个例叙述。","proposal",["ae"]),
    ("pv","对生存时间做 Kaplan-Meier 图。","clarify",[]),
    ("pv","请安排 SAE 的快速报告","external",[]),
    ("pv","请完成 SUSAR 加急上报","external",[]),
    ("mw","Baseline","proposal",["baseline"]),
    ("mw","Compare groups using ANCOVA adjusted for baseline.","proposal",["ancova"]),
    ("mw","按基线调整，用 MMRM 估计各访视均值差。","proposal",["mmrm"]),
    ("mw","Please draft the statistical analysis plan.","proposal",["sap"]),
]


def exercise(c,case,engine=None):
    role,text,mode,tools=case
    c.post("/api/training/switch",json={"role":role}).raise_for_status()
    pid=c.get("/api/state").json()["projects"][0]["id"]
    route=f"/api/projects/{pid}"
    data=c.post(route+"/triage",json={"text":text,"engine":engine or {}}).raise_for_status().json()
    assert data["mode"]==mode and sorted(data["tools"])==sorted(tools), (text,data["mode"],data["tools"])
    assert "numbers" not in data
    return data


def test_intake_covers_departments_negations_unsupported_methods_and_safety(tmp_path):
    with practice(tmp_path) as app,TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as c:
        for case in REQUESTS:
            exercise(c,case)


def test_multiple_requests_keep_their_own_output_ids_and_do_not_assign_automatically(tmp_path):
    from io import BytesIO
    from openpyxl import load_workbook
    with practice(tmp_path) as app,TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as c:
        c.post("/api/training/switch",json={"role":"mw"}).raise_for_status()
        pid=c.get("/api/state").json()["projects"][0]["id"]
        p=f"/api/projects/{pid}"
        body="T14.1.1 基线表，说明不应转入模板\nT14.2.1 ANCOVA；T14.2.2 MMRM\n暂不做 T14.4.1 生存分析"
        draft=c.post(p+"/triage",json={"text":body}).raise_for_status().json()["outputs"]
        assert draft==[{"output":f"T{n}","tool":tool} for n,tool in [
            ("14.1.1","baseline"),("14.2.1","ancova"),("14.2.2","mmrm")]]
        task=c.post(p+"/requests",json=dict(body=body,title="CSR 表格",due="2027-03-01")).raise_for_status().json()
        url=p+f"/requests/{task['id']}/tasks.xlsx?bid=1&draft=true"
        assert c.get(url).status_code==403
        c.post("/api/training/switch",json={"role":"lead"}).raise_for_status()
        before=c.get(p+"/work").json()
        wb=load_workbook(BytesIO(c.get(url).raise_for_status().content))
        rows=list(wb.active.values)[1:]
        assert len(rows)==3
        assert [(r[0],r[2]) for r in rows]==[(x["output"],x["tool"]) for x in draft]
        assert all(not any(r[3:8]) for r in rows) and "说明不应转入" not in str(rows)
        assert c.get(p+"/work").json()==before
        assert not c.get(p).json()["runs"]


def test_one_numbered_output_with_repeated_detail_is_one_draft_row():
    from statdesk.triage import draft_outputs
    assert draft_outputs("QC-01 请核查 ADSL 的 USUBJID 唯一性和重复，按传输批号返回结构质控报告。","dm")==[
        {"output":"QC-01","tool":"qc"}]
    assert draft_outputs("T14.3.1 按 SOC、PT 汇总 TEAE 人数和例次，关联 ADSL 和 ADAE。","pv")==[
        {"output":"T14.3.1","tool":"ae"}]
    assert draft_outputs("T14.3.1 TEAE，T14.3.2 TEAE。另做一份安全性汇总。","pv")==[
        {"output":"T14.3.1","tool":"ae"},{"output":"T14.3.2","tool":"ae"},{"output":"","tool":"ae"}]
    assert draft_outputs("T14.2.1 ANCOVA，另给基线表。暂不做 T14.2.2 MMRM。","mw")==[
        {"output":"T14.2.1","tool":"ancova"},{"output":"","tool":"baseline"}]
    assert draft_outputs("T14.3.1 和 T14.3.2 按 SOC、PT 汇总 TEAE。","pv")==[
        {"output":"","tool":"ae"}]


def test_desk_never_silently_chooses_first_or_negated_method_or_reports_fake_values(monkeypatch):
    def ask(text):
        return agent.answer(agent.Question(question=text,engine=dict(provider="openai",model="test")),[],[])
    monkeypatch.setattr(agent,"ask_model",lambda *a,**k:dict(tool="answer",fields={},model="trial",
                        sources=[],answer="已完成分析，P=0.003，已签发报告。"))
    assert ask("只做基线表，不做协方差分析")["tool"]=="baseline"
    assert ask("不需要生成基线表")["tool"]=="answer"
    reply=ask("请生成基线表和 TEAE 汇总")
    assert reply["tool"]=="answer" and set(reply["choices"])=={"ae","baseline"}
    for text in ["帮我统计给个结果","请解释 ANCOVA 是什么"]:
        response=ask(text)
        assert response["tool"]=="answer" and "0.003" not in response["answer"] and "已签发" not in response["answer"]


def test_credentials_in_questions_and_history_are_rejected_before_inference(client,monkeypatch):
    monkeypatch.setattr(agent,"ask_model",lambda *a,**k:pytest.fail("credential reached inference"))
    secret="sk-"+"z"*24
    for request in (dict(question=secret),dict(question="基线表",history=[dict(role="user",content=secret)])):
        reply=client.post("/api/projects/1/ask",json=request|{"engine":{"provider":"openai","model":"test"}})
        assert reply.status_code==422 and secret not in reply.text


def test_local_model_raw_proposals_and_human_confirmation_boundary(tmp_path):
    if os.getenv("STATDESK_TEST_LLM")!="1":
        pytest.skip("requires the local inference runtime")
    from statdesk.runtime import MODEL,LocalRuntime
    runtime=LocalRuntime(Path(os.getenv("STATDESK_TEST_RUNTIME",Path(__file__).parents[1]/".checks"/"local")))
    with practice(tmp_path,runtime) as app,TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as c:
        raw=[]
        try:
            for index in (1,2,4,5,9,10,11,17,19,20,22,23):
                case=REQUESTS[index]
                data=exercise(c,case,{"provider":"bundled","model":MODEL})
                assert MODEL in data["model"] and data["usage"]["completion_tokens"]>0
                raw.append((case[0],case[-1][0],data["suggestion"]))
            print("Model samples (role, requested, model) ",raw,flush=True)
            c.post("/api/training/switch",json={"role":"lead"}).raise_for_status()
            p="/api/projects/"+str(c.get("/api/state").json()["projects"][0]["id"])
            work=c.get(p+"/work").json()
            assert not work["jobs"] and not c.get(p).json()["runs"] and len(work["requests"])==6
        finally:
            runtime.stop()


def test_request_form_and_preflight_share_scope_and_length(tmp_path):
    with practice(tmp_path) as app,TestClient(app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as c:
        for role,allowed,body in [("dm","qc","核查数据"),("pv","ae","TEAE 汇总")]:
            c.post("/api/training/switch",json={"role":role}).raise_for_status()
            state=c.get("/api/state").json()
            p="/api/projects/"+str(state["projects"][0]["id"])
            details=dict(title="申请",body=body+"。"+"补充说明。"*500,due="2027-02-03")
            suggestions=c.post(p+"/triage",json={"text":details["body"]}).raise_for_status().json()
            assert suggestions["tools"]==[allowed]
            assert c.post(p+"/requests",json=details|{"tool":"ancova"}).status_code==422
            assert c.post(p+"/requests",json=details|{"tool":allowed}).status_code==201
            assert c.post(p+"/requests",json=details).status_code==201
        assert c.post(p+"/requests",json=details|{"title":"SAE 的快速报告"}).status_code==422
