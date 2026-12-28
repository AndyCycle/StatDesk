import json

import pytest
from pydantic import ValidationError

from statdesk import DeskError
from statdesk import agent, models
from statdesk.analysis import compile_program
from statdesk.plan import Plan
from statdesk.sas_engine import verify, SASFailure, BACKGROUND

BEGIN = "SD_BEGIN abc SAS=9.04.01M2P07232014 ENC=utf-8\n"
STEP = "SD_STEP finish SYSERR=0 SYSCC=0\n"
END = "SD_END abc SYSCC=0 SYSERR=0\n"


def test_method_labels_match_selected_steps():
    assert Plan(tool="qc").procedure == "SQL"
    assert Plan(tool="qc",keys=["USUBJID"]).procedure == "SQL / SORT"
    assert Plan(tool="baseline",categorical=["SEX"]).procedure == "SQL / SORT"
    assert Plan(tool="baseline",continuous=["AGE"]).procedure == "SUMMARY / SQL"
    assert Plan(tool="ae").procedure == "SQL"


def test_log_id_and_codes():
    assert {"-noterminal","-nosplash","-nostatuswin","-noicon"}<=set(BACKGROUND)
    assert verify(BEGIN+STEP+END,0,"abc")["version"]=="9.04.01M2P07232014"
    with pytest.raises(SASFailure,match="重复"):
        verify("SD_FAIL:BAD_ID\n",2,"abc")


def test_explicit_method_is_kept_and_unsupported_method_cannot_run(monkeypatch):
    def mistaken(*args,**kwargs):
        return {"tool":"welch","fields":{"value":"BASE"},"answer":"untrusted","model":"small","sources":[]}
    monkeypatch.setattr(agent,"ask_model",mistaken)
    def ask(q):
        return agent.answer(agent.Question(question=q,engine={"provider":"openai","model":"small"}),
                            ["FASFL","CHG","TRT01P","BASE"],[])
    response=ask("做协方差分析，分析集 FASFL，校正 BASE，比较 TRT01P 的 CHG")
    assert response["tool"]=="ancova"
    assert response["fields"]=={"flag":"FASFL","group":"TRT01P","value":"CHG","base":"BASE"}
    assert "修正" in response["model"] and "untrusted" not in response["answer"]
    assert ask("做MMRM")["tool"]=="mmrm"
    assert ask("对 ADVS 长表做重复测量混合模型 MMRM，估计第 12 周的组间差。")["tool"]=="mmrm"
    assert ask("检查重复数据")["tool"]=="qc"
    assert ask("用Cox模型做生存分析")["tool"]=="answer"
    assert ask("什么是非劣效检验，如何选择界值")["tool"]=="answer"


@pytest.mark.parametrize("log,rc",[
    ("",0),(BEGIN+STEP,0),(BEGIN+END,0),(BEGIN+STEP+END,1),
    (BEGIN.replace("utf-8","gbk")+STEP+END,0),
    (BEGIN+STEP.replace("SYSERR=0","SYSERR=4")+END,0),
    (BEGIN+STEP+END.replace("abc","cba"),0),
    (BEGIN+STEP+END.replace("SYSCC=0","SYSCC=4"),0),
    (BEGIN+STEP+END+END,0),
    *[(BEGIN+STEP+line+"\n"+END,0) for line in [
        "ERROR 180-322: unexpected statement.","WARNING: data truncated","警告：测试",
        "NOTE: Missing values were generated as a result of performing an operation.",
        "NOTE: Character values have been converted to numeric values at the places given by:",
        "NOTE: Variable T is uninitialized.","NOTE: Invalid data for v."
    ]]
])
def test_log_rejected(log,rc):
    with pytest.raises(SASFailure):
        verify(log,rc,"abc")


def test_plan_and_data_are_not_programs():
    with pytest.raises(ValidationError):
        Plan(tool="qc",code="proc print;run;")
    with pytest.raises(ValidationError):
        Plan(tool="qc",output_id="X/path")
    plan=Plan(tool="ancova",subject="USUBJID",group="ARM",value="CHG",base="BASE",
              control="Placebo",where={"PARAMCD":"';%put MALFORMED;*"},title="A';%put hidden; *")
    code=compile_program(plan,[dict(USUBJID="c001",ARM="c002",CHG="c003",BASE="c004",PARAMCD="c005")],
                         dict(code="EX",demo=True,author="analyst",generated="today"))
    assert "title2 'A'';%put hidden; *';" in code
    assert "MALFORMED" not in code.split("%let filter=")[1].split(";")[0]
    assert "proc glm data=analysis" in code and "cmd.exe" not in code


@pytest.mark.parametrize("url",["https://example.org/v1","https://10.0.0.1@remote.example/v1",
                              "http://127.0.0.1/v1","http://10.0.0.1/foo","https://10.2.3.4/v1?k=1"])
def test_lan_allowlist(monkeypatch,url):
    monkeypatch.setenv("STATDESK_LAN_URL",url)
    with pytest.raises(DeskError):
        models.local_target(models.Engine(provider="intranet"))


def test_model_transports(monkeypatch):
    calls=[]
    def respond(target,path,body=None):
        calls.append((path,body))
        reply={"content":json.dumps({"tool":"qc","answer":"核对主键。"})}
        if path=="/tags":
            return {"models":[{"name":"local"},{"name":"bad:cloud"},{"name":"remote","remote_host":"network"}]}
        if path=="/chat":
            return {"message":reply}
        return {"choices":[{"message":reply,"finish_reason":"stop"}]}
    monkeypatch.setattr(models,"_json",respond)
    assert models.model_names(models.local_target(models.Engine(provider="ollama")))==["local"]
    for provider in ("ollama","openai"):
        q=agent.Question(question="检查数据质量",engine={"provider":provider,"model":"local"})
        assert agent.answer(q,["USUBJID"],[{"text":"internal"}])["tool"]=="qc"
        assert "internal" not in json.dumps(calls[-1])
        if provider=="ollama":
            assert calls[-1][0]=="/chat" and calls[-1][1]["format"]["type"]=="object"
        else:
            assert calls[-1][0]=="/chat/completions" and calls[-1][1]["response_format"]["type"]=="json_schema"
    with pytest.raises(DeskError):
        models.complete(models.Target("ollama","http://127.0.0.1"),"example:cloud",[])


@pytest.mark.parametrize("proposal",[
    {"tool":"submit_sas","answer":"run"},
    {"tool":"qc","answer":"","fields":{}},
    {"tool":"qc","answer":"x","fields":{"subject":"invented"}},
    {"tool":"qc","answer":"x","fields":{"source_code":"USUBJID"}},
])
def test_invalid_model_plans_blocked(monkeypatch,proposal):
    monkeypatch.setattr(agent,"complete",lambda *a:{"payload":proposal})
    with pytest.raises(DeskError):
        agent.ask_model(models.Target("openai","unused"),"test","检查",["USUBJID"],[])


def test_deepseek_receives_only_simulated_questions(monkeypatch,client):
    calls=[]
    def transport(target,path,body=None):
        calls.append((target.base,path,body))
        if not body:
            return {"data":[{"id":"deepseek-flash"}]}
        return {"choices":[{"message":{"content":json.dumps({"tool":"qc","answer":"质控"})}}]}
    monkeypatch.setattr(models,"_json",transport)
    request={"key":"placeholder-value","case":"qc"}
    url="/api/projects/1/test-deepseek"
    assert client.post(url,json={**request,"question":"private text"}).status_code==422
    assert client.post("/api/projects/1/ask",json={"question":"x","engine":{"provider":"deepseek"}}).status_code==422
    assert not calls
    response=client.post(url,json=request)
    assert response.status_code==200 and response.json()["matched"]
    assert [c[:2] for c in calls]==[(models.DEEPSEEK,"/models"),(models.DEEPSEEK,"/chat/completions")]
    context=json.loads(calls[-1][2]["messages"][-1]["content"])
    assert context=={"列名":agent.TEST_COLUMNS,"参考片段":[],"问题":agent.CASES["qc"]}
    assert request["key"] not in response.text+client.get("/api/projects/1/audit").text
