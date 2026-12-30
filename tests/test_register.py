"""Round-trip external tickets between four departments and the statistics team."""
from datetime import date
from io import BytesIO
from zipfile import ZipFile
import json

from openpyxl import load_workbook

from test_team import build_team as build_team, get, ok, parallel, post

ROUTE="/register.xlsx"
ROW=["Mw-017","CSR 11.2","按 SAP 2.1 输出 T14.2.1 ANCOVA",date(2027,2,1),"high","ancova","CSR-02"]


def register(c,p,*rows,edit=None):
    r=c.get(p+ROUTE)
    assert r.status_code==200
    wb=load_workbook(BytesIO(r.content))
    assert wb.active.max_row==1 and "外部单号" in wb.active["A1"].value
    for row in rows:
        wb.active.append(row)
    if edit:
        edit(wb.active)
    out=BytesIO()
    wb.save(out)
    return out.getvalue()


def send(c,p,data,token=""):
    return c.post(p+ROUTE,content=data,params={"confirm":token},
                  headers={"Content-Type":"application/octet-stream"})


def test_preview_confirm_concurrent_replay_and_receipts(team):
    mw=team.add("mw")
    p=team.p
    assert mw.get(p+ROUTE+"?example=true").status_code==403
    data=register(mw,p,ROW,["0002","第二张表","输出基线表","2027-02-02","normal","baseline"])
    before=get(mw,p+"/work")
    peek=ok(send(mw,p,data))
    assert peek["errors"]==[] and peek["sha"] and peek["token"]
    assert [(r["line"],r["external_id"],r["action"],r["due"]) for r in peek["rows"]]==[
        (2,"MW-017","new","2027-02-01"),(3,"0002","new","2027-02-02")]
    assert get(mw,p+"/work")==before
    changed=register(mw,p,["Mw-017","其它标题",*ROW[2:]])
    assert send(mw,p,changed,peek["token"]).status_code==409
    apply=lambda:ok(send(mw,p,data,peek["token"]))
    a,b=parallel(apply,apply)
    assert sorted(r["created"] for r in [a,b])==[0,2]
    assert [r["iid"] for r in a["rows"]]==[r["iid"] for r in b["rows"]]
    ids=[r["iid"] for r in apply()["rows"]]
    w=get(mw,p+"/work")
    assert len(w["requests"])==2 and not w["tasks"] and not w["jobs"]
    assert [r["external_id"] for r in w["requests"]]==["0002","MW-017"]
    assert len(get(mw,p+f"/requests/{ids[0]}")["history"])==1
    assert ok(send(mw,p,changed))["errors"][0]["line"]==2
    assert {r["action"] for r in ok(send(mw,p,data))["rows"]}=={"existing"}
    post(team.admin,p+f"/requests/{ids[0]}",rev=1,action="clarify",note="内部补充信息")
    receipt=load_workbook(BytesIO(mw.get(p+"/receipts.xlsx").content)).active
    rows=list(receipt.values)
    assert len(rows)==3 and "MW-017" in str(rows) and f"REQ-{ids[0]}" in str(rows)
    assert "待补充" in str(rows) and "内部补充信息" not in str(rows) and ROW[2] not in str(rows)
    with ZipFile(BytesIO(team.admin.get(p+"/trace").content)) as package:
        links=json.loads(package.read("intake_links.json"))
        assert [(l["iid"],l["sha"],l["line"]) for l in links]==[(ids[0],peek["sha"],2),(ids[1],peek["sha"],3)]


def test_conflicting_owner_cannot_take_or_enumerate_tickets(team):
    p=team.p
    a,b=team.add("mw"),team.add("intern","mw")
    data=register(a,p,ROW)
    ab=register(a,p,["OK-1",*ROW[1:]],ROW)
    keys=[ok(send(c,p,d))["token"] for c,d in [(a,data),(b,ab)]]
    assert send(b,p,data,keys[0]).status_code==409
    first=ok(send(a,p,data,keys[0]))["rows"][0]
    assert send(b,p,ab,keys[1]).status_code==409
    assert not get(b,p+"/work")["requests"]
    conflict=ok(send(b,p,ab))
    assert not conflict["token"] and [r["line"] for r in conflict["errors"]]==[3]
    assert "REQ-" not in str(conflict) and "MW-017" not in str(conflict)
    pm=team.add("pm")
    assert "external_id" not in get(pm,p+"/work")["requests"][0]
    post(team.admin,p+f"/requests/{first['iid']}/delegate",uid=team.ids["intern"],rev=1,note="接手")
    assert send(a,p,data,keys[0]).status_code==409
    assert ok(send(b,p,data))["rows"][0]["iid"]==first["iid"]
    for c,n in [(pm,1),(a,1),(b,2),(team.admin,2)]:
        assert load_workbook(BytesIO(c.get(p+"/receipts.xlsx").content)).active.max_row==n
    post(team.admin,p+"/members",uid=team.ids["intern"],grant=False)
    assert send(b,p,ab,keys[1]).status_code==403
    assert b.get(p+"/receipts.xlsx").status_code==403


def test_register_flags_every_bad_line_without_logging_free_text_or_inserting(team):
    p,c=team.p,team.admin
    secret="sk-"+"x"*24
    data=register(c,p,ROW,[],["MW-017",*ROW[1:]],["F","=1+1",*ROW[2:]],
                  ["D",*ROW[1:3],"2027-02-29","urgent"],[123,*ROW[1:]],
                  ["S",*ROW[1:-1],"提交 SAE"],["Q",secret,*ROW[2:]],
                  ["A","A","A",20270115,"urgent"],["K","K","K","2027-01-12","asap"],
                  ["MW-"+secret,*ROW[1:]])
    peek=ok(send(c,p,data))
    assert [r["line"] for r in peek["errors"]]==list(range(4,13))
    assert [r["line"] for r in peek["rows"]]==[2] and not peek["token"]
    assert secret not in str(peek) and secret not in str(get(c,p+"/audit"))
    assert not get(c,p+"/work")["requests"]
    assert send(c,p,register(c,p,ROW,edit=lambda s:setattr(s.row_dimensions[2],"hidden",True))).status_code==422
    assert send(c,p,register(c,p,*([ROW]*101))).status_code==422
    assert send(c,p,b"invalid").status_code==422
    assert send(c,p,register(c,p)).status_code==422


def test_project_and_department_scopes_and_methods_are_consistent(team):
    p=team.p
    other=post(team.admin,"/api/projects",code="VAL-3",title="另一项目")["id"]
    q=f"/api/projects/{other}"
    mw=team.add("mw")
    post(team.admin,q+"/members",uid=team.ids["mw"],grant=True)
    sheet=register(mw,p,ROW)
    assert send(mw,q,sheet).status_code==409
    for role,tool in [("mw","ancova"),("dm","qc"),("pv","ae"),("pm","")]:
        c=mw if role=="mw" else team.add(role)
        if role!="mw":
            assert send(c,p,sheet).status_code==409
        if role in ("dm","pv"):
            assert ok(send(c,p,register(c,p,ROW)))["errors"]
        raw=register(c,p,["Mw-017","部门核对","核对流程","2027-01-14","normal",tool])
        peek=ok(send(c,p,raw))
        assert ok(send(c,p,raw,peek["token"]))["created"]==1
    items=get(team.admin,p+"/work")["requests"]
    assert {i["department"] for i in items}=={"mw","dm","pv","pm"}
    assert all(i["external_id"]=="MW-017" for i in items)
    assert not get(mw,q+"/work")["requests"]
