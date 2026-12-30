"""Versioned TFL assignments. A preview never creates tasks or starts SAS."""
from io import BytesIO
from typing import Annotated

from fastapi import APIRouter, Body
from pydantic import ValidationError

from . import DeskError
from .access import DB, User, ProjectId, read_view, LEADS, REQUEST_LIMITS, require, lock_project
from .coordination import check, event, history
from .data import read_table, sha
from .operations import attachment
from .plan import OUTPUTS
from .agent import TOOLS
from .triage import request_draft
from .planning import (Assignment, PROGRAMMERS, REVIEWERS, active_request, open_batch,
                       roster, validate_output, add_output, accept_request)

router=APIRouter()
COLUMNS=["输出名称","流程代号","分析人群","主表","事件表","主程账号","复核账号","计划日期","优先级"]


def headers(b,r):
    return [f"输出编号 · {b['code']} #{b['id']} v{b['rev']} · REQ-{r['id']} v{r['rev']}",*COLUMNS]


@router.get("/requests/{iid}/tasks.xlsx",dependencies=[read_view])
def template(project:ProjectId,iid:int,bid:int,db:DB,user:User,draft:bool=False):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.comments import Comment
    from openpyxl.utils import get_column_letter
    require(user,*LEADS)
    b,r=open_batch(db,project,bid),active_request(db,project,iid)
    fixed=REQUEST_LIMITS.get(r["department"])
    tool=fixed or r["tool"]
    wb=Workbook()
    sheet=wb.active
    sheet.title="输出分派"
    sheet.append(headers(b,r))
    if draft:
        proposal=request_draft(r,history(db,project,"request",iid))
        check(not proposal["draft_warnings"],"需求中有更正、冲突或模板未覆盖的内容，请人工核对并填写模板。",422)
        rows=proposal["outputs"]
        check(0<len(rows)<=100,"没有可直接拆分的受支持输出，或超出单次 100 行，请先拆分需求。",422)
        for item in rows:
            sheet.append([item["output"],TOOLS[item["tool"]],item["tool"],None,None,None,None,None,
                          r["due"],r["priority"]])
    else:
        sheet.append([OUTPUTS.get(tool),r["title"],tool,None,None,None,None,None,r["due"],r["priority"]])
        # Treat free-text titles as plain strings, even when the first character is '='.
        sheet["B2"].data_type="s"
    sheet.freeze_panes="B2"
    for i,width in enumerate([48,38,18,18,15,15,20,20,18,14],1):
        sheet.column_dimensions[get_column_letter(i)].width=width
        cell=sheet.cell(1,i)
        cell.fill=PatternFill("solid",fgColor="154E4B")
        cell.font=Font(color="FFFFFF",bold=True)
    people=roster(db,project)
    choices={"C":[fixed] if fixed else list(OUTPUTS),
             "G":[p["name"] for p in people if p["role"] in PROGRAMMERS],
             "H":[p["name"] for p in people if p["role"] in REVIEWERS],
             "J":["urgent","high","normal","low"]}
    for col,items in choices.items():
        values=",".join(items)
        sheet[col+"1"].comment=Comment(values or "请先授权项目成员","StatDesk")
        if values and len(values.encode("utf-16-le"))<=506:
            rule=DataValidation(type="list",formula1=f'"{values}"',showErrorMessage=True)
            sheet.add_data_validation(rule)
            rule.add(f"{col}2:{col}101")
    out=BytesIO()
    wb.save(out)
    label="TFL_DRAFT" if draft else "TFL"
    return attachment(out.getvalue(),"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                      f"{b['code']}_REQ-{iid}_{label}.xlsx")


@router.post("/requests/{iid}/tasks.xlsx")
def assign_many(project:ProjectId,iid:int,bid:int,db:DB,user:User,
                body:Annotated[bytes, Body(media_type="application/octet-stream")],confirm:str=""):
    require(user,*LEADS)
    digest=sha(body)
    check(not confirm or confirm==digest,"文件已更改，请重新预览。")
    sheet=read_table("tasks.xlsx",body)
    check(len(sheet["rows"])<=100,"一次最多分派 100 个输出。",422)
    if confirm:
        lock_project(db,project,user)
    b,r=open_batch(db,project,bid),active_request(db,project,iid)
    check(sheet["columns"]==headers(b,r),"模板与当前申请或批次版本不符。请重新下载模板并核对变动。")
    names={p["name"]:p["id"] for p in roster(db,project)}
    used={row["output"] for row in db.execute("SELECT output FROM tasks WHERE bid=?",(bid,))}
    rows=[]
    for index,row in enumerate(sheet["rows"],2):
        output,title,tool,pop,main,extra,owner,reviewer,due,priority=row.values()
        try:
            check(owner in names and reviewer in names,"请填写已授权的主程和复核账号。",422)
            check(output.upper() not in used,"本批次或本表中的输出编号重复。")
            used.add(output.upper())
            data=Assignment(bid=bid,iid=iid,batch_rev=b["rev"],rev=r["rev"],output=output.upper(),
                title=title,tool=tool,population=pop,primary=main or None,secondary=extra or None,
                owner=names[owner],reviewer=names[reviewer],due=due,priority=priority)
            values=validate_output(db,project,data,r)
        except ValidationError as exc:
            raise DeskError(f"第 {index} 行格式不符，请核对编号、名称、日期及优先级。",422) from exc
        except DeskError as exc:
            raise DeskError(f"第 {index} 行 · {exc}",exc.status) from exc
        if confirm:
            add_output(db,project,user,data,values)
        rows.append({"output":data.output,"title":title,"tool":tool,"population":pop,"primary":values[2],
                     "secondary":values[3],"owner":owner,"reviewer":reviewer,"due":data.due,"priority":priority})
    if confirm:
        accept_request(db,iid,bid)
        event(db,project,user,"batch",bid,"批量分派",f"REQ-{iid} · {len(rows)} 项 · SHA-256 {digest}")
    return {"sha":digest,"rows":rows}
