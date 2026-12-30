"""Progress questions use project records, scoped to the same grants as the work board."""
from datetime import date, timedelta

from test_team import build_team as build_team, assignment, current, get, plan_team, post, request


def test_explicit_progress_search_treats_a_bare_table_number_as_read_only(team,monkeypatch):
    import pytest
    from statdesk import triage
    monkeypatch.setattr(triage,"classify",lambda *a:pytest.fail("search reached the model"))
    batch,item=plan_team(team)
    p=team.p
    task=post(team.lead,p+"/tasks",**assignment(team,batch,item))
    before=get(team.pm,p+"/work")
    for client,text,expected in [(team.pm,"T14.2.1",[task["id"]]),(team.mw,"ANCOVA",[task["id"]]),
                                 (team.pm,"T14.2.9",[])]:
        result=post(client,p+"/triage",text=text,progress_only=True,engine=dict(provider="bundled",model="unused"))
        assert result["mode"]=="progress" and not result["tools"] and not result["suggestion"]
        assert [r["id"] for r in result["progress"]["tasks"]]==expected
    assert post(team.pm,p+"/triage",text="请提交 SAE 个例报告",progress_only=True)["mode"]=="external"
    after=get(team.pm,p+"/work")
    for k in ("requests","tasks","jobs"):
        assert before[k]==after[k]


def test_progress_question_returns_current_permitted_work_and_never_calls_model(team,monkeypatch):
    import pytest
    from statdesk import triage
    monkeypatch.setattr(triage,"classify",lambda *a:pytest.fail("progress was sent to a model"))
    b,r=plan_team(team)
    p=team.p
    yesterday=(date.today()-timedelta(days=1)).isoformat()
    tomorrow=(date.today()+timedelta(days=1)).isoformat()
    one=post(team.lead,p+"/tasks",**assignment(team,b,r,due=yesterday))
    other=team.add("writer","mw")
    alt=request(other,p,title="另一位同事的需求",body="内部申请明确保密",tool="baseline")
    two=post(team.lead,p+"/tasks",**assignment(team,current(team,"batches",b["id"]),alt,
             output="T14.1.2",tool="baseline",due=tomorrow))

    def ask(c,text):
        result=post(c,p+"/triage",text=text,engine=dict(provider="bundled",model="example"))
        assert result["mode"]=="progress" and not result["outputs"] and result["suggestion"] is None
        return result["progress"]

    first=ask(team.pm,"Which tables are late and who is responsible?")
    assert first["scope"]=="project" and [t["id"] for t in first["tasks"]]==[one["id"]]
    row=first["tasks"][0]
    assert row["owner"]=="analyst" and row["reviewer"]=="reviewer" and row["due"]==yesterday
    assert row["risks"]==["待交接数据"]
    for text in ("统计周会前请更新延期和受阻的输出清单","各项目受阻或逾期的表"):
        combined=ask(team.pm,text)
        assert {t["id"] for t in combined["tasks"]}=={one["id"],two["id"]}
        assert any("或" in v for v in combined["filters"])
    assert [t["id"] for t in ask(team.pm,"逾期且受阻的表格")["tasks"]]==[one["id"]]
    assert [t["id"] for t in ask(team.pm,"基线表的结果什么时候可以收到？")["tasks"]]==[two["id"]]
    assert "ADSL" not in str(first) and "内部申请" not in str(first)
    assert ask(other,"项目进度")["scope"]=="own"
    assert ask(other,"T14.2.1 进度如何？")["tasks"]==[]
    safe=ask(team.mw,"项目进度")
    assert "owner" not in str(safe) and "另一位" not in str(safe)
    assert "内部申请" not in str(ask(team.lead,"有哪些阻塞项？"))
    assert [t["id"] for t in ask(team.pm,"未来七天哪些输出到期？")["tasks"]]==[two["id"]]
    assert [t["id"] for t in ask(team.pm,"基线表进度如何？")["tasks"]]==[two["id"]]
    assert [t["id"] for t in ask(team.pm,"REQ-"+str(r["id"])+" 进度如何？")["tasks"]]==[one["id"]]
    assert ask(team.pm,"哪些表待签收？")["tasks"]==[]
    assert ask(team.pm,"哪些表待审核？")["tasks"]==[]
    assert ask(team.pm,"Which tables are due today?")["tasks"]==[]
    assert [t["id"] for t in ask(team.pm,"哪些表到期未交付？")["tasks"]]==[one["id"]]
    post(team.pm,p+f"/tasks/{one['id']}",rev=one["rev"],action="schedule",note="重新排期",priority="high",due=tomorrow)
    latest=ask(team.pm,"请查逾期的交付任务")
    assert latest["revision"]>first["revision"] and not latest["tasks"]
    work=get(team.lead,p+"/work")
    old=(date.today()-timedelta(days=15)).isoformat()
    post(team.pm,p+f"/tasks/{two['id']}",rev=two["rev"],action="schedule",note="历史逾期",priority="normal",due=old)
    three=post(team.lead,p+"/tasks",**assignment(team,work["batches"][0],current(team,"requests",r["id"]),
                                                output="T14.2.6",due=date.today().isoformat()))
    combined=ask(team.pm,"本周到期及延期的任务")
    assert {two["id"],three["id"]}<={x["id"] for x in combined["tasks"]}
    previous=ask(team.pm,"本周到期和上周的逾期项")
    assert two["id"] not in {t["id"] for t in previous["tasks"]}
    assert three["id"] in {t["id"] for t in previous["tasks"]}
    assert [x["id"] for x in ask(team.pm,"各项目今天应该交但尚未发出的表？")["tasks"]]==[three["id"]]
    assert [x["id"] for x in ask(team.pm,"逾期未发出的表？")["tasks"]]==[two["id"]]
    assert ask(team.pm,"Show outstanding deliverables across my studies")["scope"]=="portfolio"
    assert [x["id"] for x in ask(team.pm,"T14.2.6 已经发出了吗，有人签收了吗？")["tasks"]]==[three["id"]]
    other_id=post(team.admin,"/api/projects",code="NEXT",title="第二项目")["id"]
    q=f"/api/projects/{other_id}"
    for name in ("analyst","reviewer","mw"):
        post(team.admin,q+"/members",uid=team.ids[name],grant=True)
    extra=post(team.admin,q+"/batches",code="FINAL2",source="SAP 2.0",shell="TFL 1",cutoff="2027-01-01")
    x=post(team.admin,q+"/tasks",**assignment(team,extra,request(team.mw,q),due=old))
    multi="请核对各项目应交未交的输出"
    assert "NEXT" not in str(ask(team.pm,multi))
    post(team.admin,q+"/members",uid=team.ids["pm"],grant=True)
    cross=ask(team.pm,multi)
    assert cross["scope"]=="portfolio" and {task["project"] for task in cross["tasks"]}=={"VAL-2","NEXT"}
    assert x["id"] in {t["id"] for t in cross["tasks"]}
    next_monday=date.today()+timedelta(days=7-date.today().weekday())
    post(team.pm,q+f"/tasks/{x['id']}",rev=x["rev"],action="schedule",note="第二项目调期",
         priority="high",due=next_monday.isoformat())
    for msg in ("两个项目里下周有哪些表到期？","Which tables are due next week across all studies?"):
        nxt=ask(team.pm,msg)
        assert nxt["scope"]=="portfolio"
        expected={x["id"],one["id"]} if tomorrow==next_monday.isoformat() else {x["id"]}
        assert {task["id"] for task in nxt["tasks"]}==expected
    assert [task["id"] for task in ask(team.pm,"哪些逾期的表尚未发出？")["tasks"]]==[two["id"]]
    assert [t["id"] for t in ask(team.pm,"基线表复核完了吗？")["tasks"]]==[two["id"]]
    assert [t["id"] for t in ask(team.pm,"上周提交的基线表到哪一步了？")["tasks"]]==[two["id"]]
    assert [t["id"] for t in ask(team.pm,"哪些表未按期发给医学写作？")["tasks"]]==[two["id"]]
    assert ask(team.pm,"哪些表未按期发给安全性团队？")["tasks"]==[]
    assert ask(team.mw,"哪些表需要发给 DM，现在进度如何？")["tasks"]==[]
    assert ask(team.mw,multi)["scope"]=="own" and "NEXT" not in str(ask(team.analyst,multi))
    post(team.admin,q+"/members",uid=team.ids["pm"],grant=False)
    assert "NEXT" not in str(ask(team.pm,multi))
    assert not get(team.lead,p+"/work")["jobs"]
    assert not get(team.lead,p)["runs"]
