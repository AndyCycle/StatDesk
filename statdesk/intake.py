"""Register one request or an all-or-nothing batch of external department tickets."""
from datetime import date, datetime, timedelta
from io import BytesIO
import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Request
from pydantic import Field, ValidationError

from . import DeskError, storage as store
from .access import DB, User, ProjectId, PARTNERS, STAFF, LABELS, REQUEST_LIMITS, read_view, lock_project
from .agent import SAFETY_CASE
from .coordination import Form, Priority, check, event, lookup
from .data import check_office, sha
from .operations import attachment
from .plan import OUTPUTS
from .planning import check_method

router=APIRouter()
MIME="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
FIELDS=["外部单号","需求标题","需求内容","期望日期","优先级","流程代号","依据编号"]
STATUS={"new":"待受理","clarify":"待补充","accepted":"已受理","withdrawn":"已撤销","declined":"已退回"}


class Intake(Form):
    key: UUID | None = None
    title: str = Field(min_length=1,max_length=100)
    body: str = Field(min_length=1)
    priority: Priority = "normal"
    due: date
    tool: str = ""
    reference: str = Field("",max_length=160)


def department(user):
    return user["role"] if user["role"] in PARTNERS else "stats"


def check_scope(text):
    check(not re.search(SAFETY_CASE,text,re.I),
          "本平台不受理个例报告。请按机构流程使用专用安全性系统。",422)


def validate_intake(dept,body):
    check_scope(" ".join([body.title,body.body,body.reference]))
    if body.tool:
        check_method(dept,body.tool)


def matches(item,body):
    return all(item[k]==v for k,v in body.model_dump(mode="json",exclude={"key"}).items())


def insert(db,project,user,dept,body):
    iid=db.execute("""INSERT INTO intake(pid,uid,department,title,body,priority,due,tool,reference,created)
        VALUES(?,?,?,?,?,?,?,?,?,?) RETURNING id""",(project,user["id"],dept,body.title,body.body,body.priority,
        body.due.isoformat(),body.tool,body.reference,store.now())).fetchone()["id"]
    event(db,project,user,"request",iid,"提交需求",body.title)
    return iid


@router.post("/requests",status_code=201)
def create_request(project: ProjectId, body: Intake, db: DB, user: User):
    dept=department(user)
    validate_intake(dept,body)
    lock_project(db,project,user)
    if body.key:
        identity=(project,user["id"],str(body.key))
        previous=db.execute("SELECT iid FROM intake_keys WHERE pid=? AND uid=? AND token=?",identity).fetchone()
        if previous:
            item=lookup(db,"intake",project,previous["iid"])
            check(item["uid"]==user["id"],"申请已移交，请刷新需求列表。",403)
            check(matches(item,body),"此表单已成功提交，内容和当前填写不一致。请刷新并核对原申请。")
            return item
    iid=insert(db,project,user,dept,body)
    if body.key:
        db.execute("INSERT INTO intake_keys(iid,pid,uid,token) VALUES(?,?,?,?)",(iid,*identity))
    return lookup(db,"intake",project,iid)


def headers(code,pid,dept):
    return [f"外部单号 · {code} #{pid} · {dept.upper()}",*FIELDS[1:]]


def workbook(title,columns,widths):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb=Workbook()
    sheet=wb.active
    sheet.title=title
    sheet.freeze_panes="B2"
    sheet.append(columns)
    for cell,width in zip(sheet[1],widths,strict=True):
        sheet.column_dimensions[cell.column_letter].width=width
        cell.fill=PatternFill("solid",fgColor="154E4B")
        cell.font=Font(color="FFFFFF",bold=True)
    return wb


def serialize(wb):
    out=BytesIO()
    wb.save(out)
    return out.getvalue()


@router.get("/register.xlsx",dependencies=[read_view])
def template(project:ProjectId,user:User,db:DB,request:Request,example:bool=False):
    from openpyxl.comments import Comment
    from openpyxl.worksheet.datavalidation import DataValidation
    dept=department(user)
    code=store.project_for(db,user,project)["code"]
    wb=workbook("需求登记",headers(code,project,dept),[44,34,60,17,14,18,30])
    sheet=wb.active
    sheet.column_dimensions["A"].number_format="@"
    sheet["A1"].comment=Comment("每行一个部门单号，以文本填写。单号在本项目本部门内唯一，忽略大小写。","StatDesk")
    sheet["C1"].comment=Comment("最多 100 行。请勿填入受试者资料、个例报告或凭据。","StatDesk")
    sheet["D1"].comment=Comment("请填 YYYY-MM-DD 或 Excel 日期。","StatDesk")
    tools=[REQUEST_LIMITS[dept]] if dept in REQUEST_LIMITS else list(OUTPUTS)
    for col,options in [("E",["urgent","high","normal","low"]),("F",tools)]:
        rule=DataValidation(type="list",formula1='"'+",".join(options)+'"',showErrorMessage=True)
        sheet.add_data_validation(rule)
        rule.add(f"{col}2:{col}101")
        sheet[col+"1"].comment=Comment(" / ".join(options)+("，可留空由统计师确认" if col=="F" else ""),"StatDesk")
    if example:
        check(request.app.state.training,"示例登记表仅在独立演练版提供。",403)
        title,body,tool={
            "dm":("联合键质控","QC-02 请核对 ADVS 的联合键唯一性、重复记录和各列缺失率。","qc"),
            "mw":("基线特征","T14.1.2 按 SAP v1.1 汇总 FAS 人群人口学与基线特征。","baseline"),
            "pm":("设计会材料","DESIGN-02 请估算连续终点、等比例两组设计需要的样本量。","size"),
            "pv":("安全性附表","T14.3.2 在安全集按 SOC 和 PT 核对 TEAE 人数与例次。","ae"),
            "stats":("核对主要终点","T14.2.3 按 SAP v1.1 对第 12 周变化量进行 ANCOVA。","ancova"),
        }[dept]
        sheet.append([dept.upper()+"-TRIAL-01","模拟 · "+title,body,(date.today()+timedelta(days=7)).isoformat(),
                      "normal",tool,"TRIAL-SAP-01"])
    return attachment(serialize(wb),MIME,f"{code}_{dept}_register.xlsx")


def read_register(content,expected):
    from openpyxl import load_workbook
    try:
        check_office(content,max_unpacked=3*1024*1024)
        wb=load_workbook(BytesIO(content),data_only=False,keep_links=False)
        check(len(wb.sheetnames)==1 and len(wb.worksheets)==1,"请仅保留一张需求登记表。",422)
        sheet=wb.worksheets[0]
        check(sheet.max_row<=101 and sheet.max_column==len(FIELDS),"请保留原模板列，每表最多 100 行需求。",422)
        check(not sheet.merged_cells and not any(d.hidden for d in sheet.column_dimensions.values())
              and not any(d.hidden for d in sheet.row_dimensions.values()),
              "请取消合并、隐藏或筛选后再提交整表。",422)
        rows=iter(sheet.rows)
        check([c.value for c in next(rows)]==expected,"请使用本项目、本部门下载的原始表头。")
        return [row for row in rows if any(c.value is not None for c in row)]
    except DeskError:
        raise
    except Exception as exc:
        raise DeskError("无法读取登记表。请用本项目模板另存为 XLSX 文件。",422) from exc


def ticket(row,dept):
    check(all(c.data_type not in ("f","e") for c in row),"含公式或错误单元格，请核对后粘贴为纯值。",422)
    key,title,body,due,priority,tool,reference=[c.value for c in row]
    check(isinstance(key,str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,39}",key.strip())
          and not re.match(r"sk-[\w-]{16,}",key.strip(),re.I),
          "外部单号需为 1 至 40 位文本，以字母或数字开头，可带点、下划线及短横线。",422)
    if isinstance(due,datetime) and due.time()==datetime.min.time():
        due=due.date()
    check(type(due) is date or isinstance(due,str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}",due.strip()),
          "期望日期请填写 YYYY-MM-DD。",422)
    data=Intake(title=title,body=body,due=due.strip() if isinstance(due,str) else due,
                priority=priority,tool="" if tool is None else tool,reference="" if reference is None else reference)
    validate_intake(dept,data)
    return key.strip().upper(),data


@router.post("/register.xlsx")
def register(project:ProjectId,user:User,db:DB,body:Annotated[bytes,Body(media_type="application/octet-stream")],
             confirm:str=""):
    dept=department(user)
    digest=sha(body)
    token=sha(f"{project}/{dept}/{user['id']}/{digest}".encode())
    check(not confirm or confirm==token,"登记表、项目或账户已改变，请重新预检。")
    code=store.project_for(db,user,project)["code"]
    source=read_register(body,headers(code,project,dept))
    check(source,"登记表没有需求行。",422)
    seen,errors,parsed={},[],[]
    for cells in source:
        line=cells[0].row
        try:
            external_id,data=ticket(cells,dept)
            if external_id in seen:
                raise DeskError(f"外部单号与第 {seen[external_id]} 行重复。",422)
            seen[external_id]=line
            parsed.append((line,external_id,data))
        except ValidationError as exc:
            labels=dict(zip(("title","body","due","priority","tool","reference"),FIELDS[1:],strict=True))
            fields="、".join(labels[e["loc"][0]] for e in exc.errors())
            errors.append({"line":line,"message":f"请核对{fields}的格式、长度和敏感凭据。"})
        except DeskError as exc:
            errors.append({"line":line,"message":str(exc)})
    # Check current ownership and duplicates in one snapshot, serialized with delegation and other imports.
    lock_project(db,project,user)
    existing={}
    if seen:
        marks=",".join("?" for _ in seen)
        existing={r["external_id"]:r for r in db.execute(f"""SELECT l.external_id,i.* FROM intake_links l
                  JOIN intake i ON i.id=l.iid WHERE l.pid=? AND l.department=? AND l.external_id IN ({marks})""",
                  (project,dept,*seen))}
    rows=[]
    for line,key,data in parsed:
        previous=existing.get(key)
        if previous and (previous["uid"]!=user["id"] or not matches(previous,data)):
            errors.append({"line":line,"message":"该外部单号已占用，请与本部门或统计负责人核对。"})
            continue
        rows.append({"line":line,"external_id":key,**data.model_dump(mode="json",exclude={"key"}),
                     "action":"existing" if previous else "new","iid":previous["id"] if previous else None,
                     "status":previous["status"] if previous else "new"})
    created=0
    if confirm:
        check(not errors,"登记表校验未通过或单号已占用，未提交整表。请重新预检。")
        for row,(_,key,data) in zip(rows,parsed,strict=True):
            if row["action"]=="existing":
                continue
            row["iid"]=insert(db,project,user,dept,data)
            db.execute("""INSERT INTO intake_links(iid,pid,department,external_id,uid,sha,line)
                        VALUES(?,?,?,?,?,?,?)""",(row["iid"],project,dept,key,user["id"],digest,row["line"]))
            created+=1
    return {"sha":digest,"token":"" if errors else token,"rows":rows,"created":created,
            "errors":sorted(errors,key=lambda e:e["line"])}


@router.get("/receipts.xlsx")
def receipts(project:ProjectId,user:User,db:DB):
    lock_project(db,project,user)
    code=store.project_for(db,user,project)["code"]
    wb=workbook("登记回执",["项目","部门","外部单号","需求编号","受理状态","期望日期","需求版本","提交时间 UTC"],
                [24,18,32,16,16,18,12,28])
    for row in db.execute("""SELECT l.external_id,i.id,i.department,i.status,i.due,i.rev,i.created
            FROM intake_links l JOIN intake i ON i.id=l.iid
            WHERE l.pid=? AND (?=1 OR i.uid=?) ORDER BY i.id""",(project,int(user["role"] in STAFF),user["id"])):
        wb.active.append([code,LABELS.get(row["department"],"生物统计"),row["external_id"],f"REQ-{row['id']}",
                          STATUS[row["status"]],row["due"],row["rev"],row["created"]])
    content=serialize(wb)
    store.audit(db,project,user["id"],"导出需求登记回执",sha(content))
    return attachment(content,MIME,f"{code}_receipts.xlsx")
