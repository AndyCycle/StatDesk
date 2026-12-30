"""A separate loopback-only rehearsal using the bundled, synthetic HZN-204 inputs."""
from contextlib import contextmanager
from datetime import date, timedelta
import json
from pathlib import Path
import tempfile

from fastapi import Request, Response

from . import storage as store
from .access import DB, LABELS
from .api import create_app, authenticate
from .coordination import Form, check
from .planning import Batch, Assignment, Progress, ConfirmedScope, create_batch, assign, confirm_scope, update_task
from .transfers import Proposal, Disposition, decide, propose
from .intake import Intake, create_request
from .work import Decision, decide as intake_decision

PEOPLE={"lead":"林统计","analyst":"周主程","reviewer":"陈复核","dm":"梁数据","mw":"顾写作","pm":"沈项目","pv":"宋安全"}


class Switch(Form):
    role: str


def seed(path):
    with store.connect(path) as db:
        db.execute("INSERT INTO users(name,role,enabled) VALUES('练习库','admin',0)")
        pid=db.execute("INSERT INTO projects(code,title) VALUES(?,?) RETURNING id",
                       ("HZN-204-TR","降压治疗研究 · 多部门模拟项目")).fetchone()["id"]
        people={}
        for role,name in PEOPLE.items():
            person=dict(db.execute("INSERT INTO users(name,role) VALUES(?,?) RETURNING id,role,name",
                                   (name,role)).fetchone())
            people[role]=person
            db.execute("INSERT INTO members VALUES(?,?)",(pid,person["id"]))
        lead,dm=people["lead"],people["dm"]
        for file in db.execute("SELECT * FROM files WHERE pid=1 ORDER BY id").fetchall():
            store.add_file(db,pid,dm["id"] if file["kind"]=="table" else lead["id"],file["kind"],
                           file["name"],file["sha"],json.loads(file["content"]),json.loads(file["info"]))
        db.commit()
        today=date.today()
        def batch(code,**controls):
            result=create_batch(pid,Batch(code=code,source="SAP v1.1",shell="TFL v2.0",
                                         cutoff=today-timedelta(days=6),**controls),db,lead)
            db.commit()
            return result["id"]

        bid=batch("DRY-01",require_numeric=True,separate_signer=True,require_scope=True)
        final=batch("DESIGN")
        def current(b):
            return db.execute("SELECT rev FROM batches WHERE id=?",(b,)).fetchone()["rev"]

        requests=[
            ("mw","主要终点 · 第 12 周收缩压变化","供 CSR 11.2 引用，按 FAS 对 CHG 做 ANCOVA，以 BASE 校正。","ancova","T14.2.1","FAS","ADSL",2,"high"),
            ("dm","锁库前受试者数据质控","请核对 USUBJID 唯一性、分析标记与缺失，按传输批次回复。","qc","QC-01","全部受试者","ADSL",-1,"urgent"),
            ("pv","治疗期不良事件汇总","安全集按实际治疗和 SOC、PT 汇总 TEAE 人数与例次，供安全性对账。","ae","T14.3.1","安全集","ADSL",3,"high"),
            ("pm","设计讨论 · 两组样本量","按讨论稿估算等比例两组连续终点样本量，项目经理仅接收完成回执。","size","DESIGN-01","",None,5,"normal"),
            ("mw","受试者基线特征","按分析集提供年龄、性别和基线值汇总。","baseline","","",None,6,"normal"),
            ("pv","安全性附表需求澄清","需确认治疗期定义和编码版本后安排附表。","ae","","",None,4,"normal"),
        ]
        expected=[]
        for i,(role,title,body,tool,output,population,primary,days,priority) in enumerate(requests,1):
            due=today+timedelta(days=days)
            item=create_request(pid,Intake(title=title,body=body,tool=tool,due=due,priority=priority,
                                           reference=f"TR-{i:02d}"),db,people[role])
            db.commit()
            if output:
                b=final if tool=="size" else bid
                if b==bid:
                    expected.append(dict(iid=item["id"],request_rev=item["rev"]+1,output=output,tool=tool))
                t=assign(pid,Assignment(bid=b,batch_rev=current(b),iid=item["id"],rev=item["rev"],
                        output=output,title=title,tool=tool,population=population,primary=primary,
                        secondary="ADAE" if tool=="ae" else None,owner=people["analyst"]["id"],
                        reviewer=people["reviewer"]["id"],priority=priority,due=due),db,lead)
                db.commit()
                if tool in ("ancova","ae"):
                    action,note=("start","开始核对访视和分析集") if tool=="ancova" else ("block","等待 ADAE 验收")
                    update_task(pid,t["id"],Progress(action=action,note=note,rev=t["rev"]),db,people["analyst"])
                    db.commit()
            elif role=="pv":
                intake_decision(pid,item["id"],Decision(action="clarify",note="请补充编码版本、窗口与表壳。",rev=1),db,lead)
                db.commit()
        versions={str(t["id"]):t["rev"] for t in db.execute("SELECT id,rev FROM tasks WHERE bid=?",(bid,))}
        confirm_scope(pid,bid,ConfirmedScope(rev=current(bid),versions=versions,items=expected,
                      note="模拟表壳 TFL v2.0，核对三项交付"),db,lead)
        db.commit()
        for alias in ("ADSL","ADAE"):
            fid=db.execute("SELECT id FROM files WHERE pid=? AND name=?",(pid,alias+".csv")).fetchone()["id"]
            prop=propose(db,pid,bid,dm,Proposal(alias=alias,reference="DM-TR-01",rev=current(bid)),fid)
            db.commit()
            if alias=="ADSL":
                decide(pid,prop["id"],Disposition(action="accept",note="模拟核对已验收",rev=1),db,lead)
                db.commit()
        return people


@contextmanager
def practice(root=None,runtime=None):
    with tempfile.TemporaryDirectory(prefix="StatDesk_training_",dir=root) as temp:
        path=Path(temp)/"practice.db"
        app=create_app(path,runtime)
        people=seed(path)
        app.state.training={k:LABELS[k] for k in people}
        app.state.cookie="statdesk_training"

        @app.post("/api/training/switch")
        def switch(body: Switch,db: DB,request: Request,response: Response):
            check(body.role in people,"请选用演练角色。",422)
            token=request.cookies.get(app.state.cookie)
            if token:
                db.execute("DELETE FROM sessions WHERE hash=?",(store.sha(token.encode()),))
            return authenticate(db,response,people[body.role]["id"],cookie=app.state.cookie)

        yield app


# Frozen synthetic values from examples/HZN-204/verify_training.sas, generated from the original CSVs.
BENCHMARK={
    "ancova":{"difference":"-2.03820300326571","se":"1.43479675148227","df":"143","t":"-1.42055172703734",
              "lower":"-4.87435454753573","upper":"0.79794854100431","p":"0.15762385980028"},
    "qc":{"selected":"160","n_missing":"44","missing_keys":"0","duplicates":"0","noid":"0",
          "nogroup":"0","conflicts":"0","flag_fasfl":"0","flag_saffl":"0"},
    "ae":{"subjects":"158","affected":"58","events":"114","outside":"0"},
    "size":{"evaluable_per_arm":"64","enroll_per_arm":"72","total":"144","power":"0.80145955792225"},
}


def example_values(db,run,keys):
    tool=run["tool"]
    plan=run["plan"]
    expected={
        "ancova":dict(subject="USUBJID",group="TRT01P",flag="FASFL",flag_value="Y",
                      control="安慰剂组",base="BASE",value="CHG",unit="mmHg"),
        "qc":dict(subject="USUBJID",group="TRT01P"),
        "ae":dict(subject="USUBJID",group="TRT01A",flag="SAFFL",flag_value="Y",ae_subject="USUBJID",
                  teae="TRTEMFL",teae_value="Y",soc="AEBODSYS",term="AEDECOD"),
        "size":dict(alpha=.05,power=.8,sd=10,delta=5,dropout=.1)
    }
    message="模拟基准只适用于 HZN-204 四项预设分析的原始数据和参数。请上传本版独立核对表。"
    check(tool in expected and BENCHMARK[tool].keys()==keys.keys() and
          all(plan.get(k)==v for k,v in expected[tool].items()) and not plan.get("where"),message)
    if tool=="qc":
        check(not plan.get("flag") and plan.get("keys",["USUBJID"])==["USUBJID"],message)
    for source,name in zip(run["inputs"],["ADSL.csv","ADAE.csv"]):
        original=db.execute("SELECT sha FROM files WHERE pid=1 AND name=?",(name,)).fetchone()
        check(source["sha"]==original["sha"],message)
    return BENCHMARK[tool]
