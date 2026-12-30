"""Supplementary, descriptive intake exercise. No accuracy threshold is imposed by these tests.
Cases were written by the developer with knowledge of the platform, not by an independent CRO.
Only the exact synthetic texts below can be sent to the bundled local model.
"""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
import pytest

from conftest import require_live_sas
from statdesk.runtime import MODEL,LocalRuntime
from statdesk.sas_engine import execute,read_rows
from statdesk.training import practice

# Key, requesting department, intended route or sorted method list, request.
EXERCISE=[
    ["D1","dm","qc","锁库演练前请做主键查重，键为 SITEID 和 USUBJID。"],
    ["D2","dm","qc","Compare missing values in the latest transfer, by field."],
    ["D3","dm","qc","请检查这次受试者表的空值比例和主键唯一性。"],
    ["D4","dm","clarify","上批导入后有问题，请看看。"],
    ["D5","dm","clarify","请把 ADAE 交接给统计组。"],
    ["D6","dm","clarify","先不要做缺失率统计。"],
    ["W1","mw","ancova","T14.2.5 终点按 ANCOVA 输出校正均值差和置信区间。"],
    ["W2","mw","mmrm","第 4、8、12 周的收缩压变化用重复测量混合模型分析。"],
    ["W3","mw","survival","Plot the Kaplan–Meier estimates for time until withdrawal."],
    ["W4","mw","binary","第 12 周有应答人数占比和两组风险差。"],
    ["W5","mw","baseline+welch","T14.1.3 基线表。T14.2.6 用 Welch 检验比较两组变化。"],
    ["W6","mw","manual","在结局分析中以中心为随机效应做 Logistic 回归。"],
    ["P1","pm","size","设计会需要双侧两独立样本均值检验的把握度和样本量。"],
    ["P2","pm","size","How many participants per arm for two independent means at 90% power?"],
    ["P3","pm","progress","请把锁库后本周到期及延期的任务列出来。"],
    ["P4","pm","progress","Which tables are late and who is responsible?"],
    ["P5","pm","manual","等效性研究，请核算两组需要的入组人数。"],
    ["P6","pm","clarify","临时加一页讨论材料，能否明天给我？"],
    ["V1","pv","ae","根据实际用药，把治疗期间出现的不良事件按 SOC 分组，列人数和例次。"],
    ["V2","pv","ae","Summarise TEAEs by preferred term in the safety population."],
    ["V3","pv","ae","请按 TEAE 口径对账，不做生存分析。"],
    ["V4","pv","external","请按时上报严重不良事件，执行个例报告流程。"],
    ["V5","pv","external","Please submit an ICSR to the safety system."],
    ["V6","pv","clarify","等待事件字典确定后再讨论。"],
]
ROUTES={"clarify","manual","progress","external"}


def route(result):
    return "+".join(sorted(result["tools"])) if result["mode"]=="proposal" else result["mode"]


def score(observed):
    program="""
data score;
 set sd_input1 end=done;
 total+1;
 routed+(c002=c003);
 rules_match+(c006=c002);
 same_route+(c003=c006);
 called+(c004 ne 'not-called');
 conflicts+(c007='Y');
 if c005='Y' then do;
   single+1;
   proposed+(c004=c002);
   assisted+(c003=c002);
 end;
 if done;
run;
%dump(score,total routed single proposed assisted rules_match same_route called conflicts);
"""
    table={"columns":["case","expected","visible","raw","single","rules","conflict"],"rows":observed}
    totals,=execute([table],lambda _:program,lambda p:read_rows(p,"score",9))
    return totals


def observe(cases,require_single_call=False):
    require_live_sas()
    if os.getenv("STATDESK_TEST_LLM")!="1":
        pytest.skip("Requires bundled local inference")
    assert len({key for key,_,_,_ in cases})==len(cases)
    runtime=LocalRuntime(Path(os.getenv("STATDESK_TEST_RUNTIME",Path(__file__).parents[1]/".checks"/"local")))
    observed=[]
    try:
        with TemporaryDirectory() as tmp,practice(Path(tmp),runtime) as app,TestClient(
                app,base_url="http://127.0.0.1",headers={"x-statdesk":"1"}) as client:
            def switch(role):
                client.post("/api/training/switch",json={"role":role}).raise_for_status()
            switch("lead")
            pid=client.get("/api/state").json()["projects"][0]["id"]
            api=f"/api/projects/{pid}"
            initial=client.get(api+"/work").raise_for_status().json()
            for key,role,expected,text in cases:
                switch(role)
                rules=client.post(api+"/triage",json={"text":text,
                    "engine":{"provider":"offline"}}).raise_for_status().json()
                assert rules["suggestion"] is None
                result=client.post(api+"/triage",json={"text":text,
                    "engine":{"provider":"bundled","model":MODEL}}).raise_for_status().json()
                visible=route(result)
                raw=result["suggestion"] or "not-called"
                single=expected not in ROUTES and "+" not in expected
                if single and (require_single_call or result["suggestion"] is not None):
                    assert MODEL in result["model"] and result["usage"]["completion_tokens"]>0
                if expected=="external":
                    assert visible=="external" and raw=="not-called"
                observed.append({"case":key,"expected":expected,"visible":visible,"raw":raw,
                                 "single":"Y" if single else "N","rules":route(rules),
                                 "conflict":"Y" if result["conflict"] else "N"})
                print(key,expected,visible,raw,flush=True)
            switch("lead")
            final=client.get(api+"/work").raise_for_status().json()
            for key in ("requests","tasks","jobs","handoffs"):
                assert initial[key]==final[key]
            assert not client.get(api).raise_for_status().json()["runs"]
    finally:
        runtime.stop()
    return observed


def assess(cases,require_single_call=False):
    observed=observe(cases,require_single_call)
    scores=score(observed)
    assert scores[0]==str(len(cases))
    print("SAS counts (total, exact route, single method, raw match, visible match)",scores[:5],flush=True)
    print("SAS comparison (rules match, same route, called, conflict)",scores[5:],flush=True)
    return scores


def test_record_synthetic_intake_scores_without_creating_tasks():
    assert assess(EXERCISE,require_single_call=True)[2]=="12"
