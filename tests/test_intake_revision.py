"""Extraction is advisory. A contradictory clarification cannot silently change a draft."""
from io import BytesIO

from openpyxl import load_workbook

from test_team import BATCH, build_team as build_team, get, post, request


def test_time_to_progression_and_quality_of_life_are_clinical_endpoints():
    from statdesk.triage import draft_outputs, evidence
    assert draft_outputs("T14.2.3 估计无进展生存期的 Kaplan-Meier 曲线。","mw")==[
        {"output":"T14.2.3","tool":"survival"}]
    assert draft_outputs("T14.2.4 生活质量量表评分使用 MMRM。","mw")==[
        {"output":"T14.2.4","tool":"mmrm"}]
    assert draft_outputs("汇总重复给药后的 TEAE。","mw")==[{"output":"","tool":"ae"}]
    assert evidence("ADVERSE EVENTS ADJUSTED FOR AGE, ADAE")==[{"label":"数据集","text":"ADAE"}]


def test_duplicate_and_safety_phrasings_require_clinical_context():
    from statdesk.triage import draft_outputs
    assert draft_outputs("核查同一受试者是否占了两行。","dm")==[{"output":"","tool":"qc"}]
    assert not draft_outputs("同一个受试者在第 12 周访视。","dm")
    assert draft_outputs("请按 PT 汇总事件总次数和人数。","pv")==[{"output":"","tool":"ae"}]
    assert not draft_outputs("检查 PT 的单位与时间。","pv")


def test_unsupported_designs_and_individual_safety_requests_do_not_reach_model_or_draft(team):
    pm,pv=team.add("pm"),team.add("pv")
    p=team.p
    for text in ["估算两组率比较的样本量","按 2:1 随机的两组均值比较需要多少样本量？",
                 "请估算单臂研究样本量","Power calculation for unequal allocation of two groups"]:
        assert post(pm,p+"/triage",text=text)["mode"]=="manual"
    assert post(pm,p+"/triage",text="1:1 随机，估算两独立组均值比较样本量")["tools"]==["size"]
    for text in ["为一名受试者创建 ICSR 并递交","请代为填报一份 SAE","Prepare an expedited safety report for this patient",
                 "Please file the follow-up ICSR","Please submit this ICSR","请转报一例严重不良事件的随访报告",
                 "请将该 SAE 的补充报告录入系统"]:
        result=post(pv,p+"/triage",text=text,engine={"provider":"bundled","model":"unused"})
        assert result["mode"]=="external" and result["suggestion"] is None
        assert pv.post(p+"/requests",json=dict(title="安全性",body=text,due="2027-01-01")).status_code==422
    assert post(pv,p+"/triage",text="按组统计 SAE 发生人数，不含个例叙述。")["tools"]==["ae"]
    assert post(pv,p+"/triage",text="请按组统计随访期间的严重不良事件。")["tools"]==["ae"]
    for text in ["暴露校正后每百人年不良事件发生率","Exposure-adjusted incidence rate of TEAE",
                 "ANCOVA and multiplicity adjustment","请按三比一分配估计样本量"]:
        result=post(team.admin,p+"/triage",text=text,engine={"provider":"bundled","model":"unused"})
        assert result["mode"]=="manual" and not result["outputs"] and result["suggestion"] is None
    assert post(pm,p+"/triage",text="按 1 比 1 分组估计样本量")["tools"]==["size"]


def test_short_handover_notes_do_not_turn_holds_or_timesheets_into_work(team):
    lead=team.add("lead")
    ask=lambda msg:post(lead,team.p+"/triage",text=msg)
    assert ask("Please list non-unique subject and visit keys in ADVS.")["tools"]==["qc"]
    assert ask("图 F14.3.1 画一个 K-M 曲线")["tools"]==["survival"]
    for msg in ["暂缓安全性汇总，待编码确认。","先别跑 ANCOVA","Please hold off on the MMRM.",
                "请撤回基线表请求。","Cancel the ANCOVA output."]:
        paused=post(lead,team.p+"/triage",text=msg,engine={"provider":"bundled","model":"unused"})
        assert paused["mode"]=="clarify" and paused["suggestion"] is None
    assert ask("上周报的工时和预算有差距，为什么？")["mode"]=="clarify"


def test_quality_vocabulary_progress_and_missing_value_treatment(team):
    p=team.p
    dm,pm=team.add("dm"),team.add("pm")
    for text in ["检查空值比例","核对主键唯一性","Compare null rates in ADSL","Is the composite key unique?"]:
        assert post(dm,p+"/triage",text=text)["tools"]==["qc"]
    for text in ["不用检查主键唯一性。","Do not check for duplicate rows."]:
        assert post(dm,p+"/triage",text=text)["mode"]=="clarify"
    for text in ["用均值填补空值后再统计","Impute missing values before analysis"]:
        assert post(dm,p+"/triage",text=text)["mode"]=="manual"
    for text in ["Which tables are late and who is responsible?", "请列出本周逾期的表", "TEAE 汇总表现在进度如何？",
                 "Who owns the delayed outputs?", "Is the ANCOVA table overdue?"]:
        result=post(pm,p+"/triage",text=text)
        assert result["mode"]=="progress" and not result["tools"]
    assert post(pm,p+"/triage",text="Summarize late onset adverse events")["tools"]==["ae"]
    assert post(pm,p+"/triage",text="请在周报前提供基线表")["tools"]==["baseline"]


def test_proposal_quotes_only_present_nonexcluded_identifiers(team):
    p=team.p
    mw=team.add("mw")
    text="按 SAP v2.1，T14.2.1 使用 FAS、ADSL 和 ADQS，给出第 12 周 ANCOVA。不要用 PPS 或 T14.2.2。"
    result=post(mw,p+"/triage",text=text)
    assert result["tools"]==["ancova"]
    evidence=result["evidence"]
    assert evidence and all(e["text"] in text for e in evidence)
    assert {"SAP v2.1","第 12 周","T14.2.1","FAS","ADSL","ADQS"}<={e["text"] for e in evidence}
    assert "PPS" not in str(evidence) and "T14.2.2" not in str(evidence)
    assert result["reference"]=="SAP v2.1"
    assert not post(mw,p+"/triage",text="SAP v1.1 和 SAP v2.0 比较，给出基线表")["reference"]
    assert not get(mw,p+"/work")["requests"]


def test_applicant_replies_are_used_and_superseding_instructions_need_review(team):
    p=team.p
    mw,lead=team.add("mw"),team.add("lead")
    b=post(lead,p+"/batches",**BATCH)
    req=request(mw,p,body="按 SAP v2.1 给出 T14.2.1 ANCOVA。")
    url=p+f"/requests/{req['id']}"
    draft=url+f"/tasks.xlsx?bid={b['id']}&draft=true"
    before=lead.get(draft).raise_for_status().content
    post(lead,url,rev=1,action="clarify",note="需加 T15.1.1 生存分析吗？")
    assert mw.post(url,json=dict(action="reply",rev=2,note="请帮忙上报 SAE")).status_code==422
    post(mw,url,rev=2,action="reply",note="另加 T14.1.1 基线表，排期同前。")
    r=get(lead,url)
    assert r["body"]==req["body"] and not r["draft_warnings"]
    assert r["outputs"]==[{"output":"T14.2.1","tool":"ancova"},{"output":"T14.1.1","tool":"baseline"}]
    assert r["sources"][1]["event"]==r["history"][-1]["id"]
    assert "outputs" not in get(mw,url)
    rows=list(load_workbook(BytesIO(lead.get(draft).raise_for_status().content)).active.values)
    assert [row[0] for row in rows[1:]]==["T14.2.1","T14.1.1"]
    assert lead.post(draft,content=before,headers={"Content-Type":"application/octet-stream"}).status_code==409
    post(lead,url,rev=3,action="clarify",note="请再确认方法")
    post(mw,url,rev=4,action="reply",note="T14.2.1 改为 MMRM，不做基线表。")
    r=get(lead,url)
    assert not r["outputs"] and r["draft_warnings"] and len(r["sources"])==3
    assert lead.get(draft).status_code==422
    assert not get(lead,p+"/work")["tasks"]
