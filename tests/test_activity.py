"""Personal project activity is metadata, never an alternative way to read private notes."""
from test_team import build_team as build_team, assignment, get, parallel, plan_team, post, request


def test_read_cursor_is_personal_monotonic_and_limited_to_what_was_available(team):
    p=team.p
    a=team.add("mw")
    b=team.add("second","mw")
    assert get(a,p+"/activity")["items"]==[]
    r=request(a,p)
    first=get(a,p+"/activity")
    assert first["unread"]==1 and not first["next"]
    old=first["items"][0]["id"]
    post(team.admin,p+f"/requests/{r['id']}",action="clarify",rev=1,note="仅在详情显示的要求")
    v=get(a,p+"/work/version")
    assert first["revision"]<v["revision"]==get(a,p+"/activity")["revision"]
    assert get(a,p+"/work")["activity"]=={"read":0,"unread":2}
    assert b.post(p+"/activity/read",json={"through":old}).status_code==403
    assert post(a,p+"/activity/read",through=old)=={"read":old,"unread":1}
    assert get(a,p+"/work/version")==v|{"read":old}
    assert get(b,p+"/activity")["unread"]==0
    page=get(a,p+"/activity?limit=1")
    current=page["items"][0]["id"]
    assert current>old and page["next"]==current and page["items"][0]["label"]=="请补充资料"
    assert "仅在详情显示的要求" not in str(page)
    earlier=get(a,p+f"/activity?before={current}")
    assert [x["id"] for x in earlier["items"]]==[old] and earlier["next"] is None
    assert a.post(p+"/activity/read",json={"through":current+1}).status_code==403
    mark=lambda key:post(a,p+"/activity/read",through=key)
    parallel(lambda:mark(current),lambda:mark(old))
    assert mark(old)=={"read":current,"unread":0}
    assert get(team.admin,p+"/work")["activity"]["unread"]>=2
    assert get(a,p+"/work")["revision"]==v["revision"]
    assert get(a,p+"/work")["requests"][0]["status"]=="clarify"
    post(team.admin,p+f"/requests/{r['id']}/delegate",rev=2,uid=team.ids["second"],note="职责调整")
    assert not get(a,p+"/activity")["items"]
    assert get(b,p+"/activity")["items"][0]["label"]=="移交申请与后续交付"
    post(team.admin,p+"/members",uid=team.ids["second"],grant=False)
    assert b.get(p+"/activity").status_code==b.post(p+"/activity/read",json={"through":old}).status_code==403


def test_activity_shares_schedule_changes_and_limits_departments(team):
    b,r=plan_team(team)
    p=team.p
    dm=team.add("dm")
    pv=team.add("pv")
    task=post(team.lead,p+"/tasks",**assignment(team,b,r))
    url=p+f"/tasks/{task['id']}"
    move=post(team.pm,url,rev=1,action="schedule",note="内部排期备注",priority="urgent",due="2027-03-04")
    q=post(team.reviewer,p+"/queries",tid=task["id"],rev=move["rev"],target=team.ids["dm"],
           topic="data",note="内部核对备注",due="2027-03-02")
    for c in [team.lead,team.pm,team.mw,team.analyst]:
        rows=get(c,p+"/activity")["items"]
        assert "内部" not in str(rows) and r["body"] not in str(rows) and "ADSL" not in str(rows)
        row=next(i for i in rows if i["label"]=="调整排期")
        assert row["target"]==task["id"] and row["entity"]=="task"
        assert row["schedule"]=={"old_due":task["due"],"new_due":move["due"],
                                 "old_priority":"high","new_priority":"urgent"}
        if c in (team.pm,team.mw):
            assert "query" not in {i["entity"] for i in rows}
        if c==team.mw:
            assert not any("author" in i for i in rows)
    dm_rows=get(dm,p+"/activity")["items"]
    assert [(i["entity"],i["target"]) for i in dm_rows]==[("query",q["id"])]
    assert "内部" not in str(dm_rows)
    assert get(pv,p+"/activity")["items"]==[]
    assert get(team.mw,p+"/work")["activity"]["unread"]==len(get(team.mw,p+"/activity")["items"])
    assert get(team.lead,url)["history"][1]["note"].endswith("内部排期备注")
