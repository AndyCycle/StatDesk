import io
from datetime import date
import json

from docx import Document
from openpyxl import Workbook
import pytest

from statdesk import DeskError
from statdesk.data import read_document, read_table, search, sha
from statdesk.sas_engine import stage, literal
from statdesk.exports import rtf_text


def test_utf8_ids_values_and_missing():
    data = 'USUBJID,组别,Y,Z\n001,"甲,组",.,1\n002,"A""B",,-1.5\n'
    table = read_table("data.csv",data.encode("gb18030"))
    assert table["rows"][1]=={"USUBJID":"002","组别":'A"B',"Y":"","Z":"-1.5"}
    assert table["rows"][0]["Y"]==""
    aliases, encoded, program = stage(table,1)
    assert aliases["组别"]=="c002"
    assert '"A""B"' in encoded.decode()
    assert "甲" not in program and "001," not in program
    assert "delete" not in literal("%delete; &test'").lower()
    assert read_table("d.tsv",b"\xef\xbb\xbfkey\tv\n001\t0\n")["rows"][0]=={"key":"001","v":"0"}


@pytest.mark.parametrize("content",["A,a\n1,2","a,b\n1","a,\n1,2","a\n","姓名,编号\nx,1","NAME,V\nsomeone,1","A\n\0"])
def test_invalid_tables(content):
    with pytest.raises(DeskError):
        read_table("test.csv",content.encode())


def test_xlsx_plain_values_and_rejected_formulas():
    book=Workbook()
    sheet=book.active
    sheet.append(["USUBJID","ADT","VAL"])
    sheet.append(["001",date(2025,10,1),0])
    def read():
        out=io.BytesIO()
        book.save(out)
        return read_table("test.xlsx",out.getvalue())
    first=read()["rows"][0]
    assert first["USUBJID"]=="001" and first["ADT"].startswith("2025-10-01") and first["VAL"]=="0"
    sheet.append(["002","", "=3*2"])
    with pytest.raises(DeskError,match="公式"):
        read()
    book.create_sheet("other")
    with pytest.raises(DeskError,match="单独保存"):
        read()


def test_source_location_and_version():
    doc=Document()
    doc.add_paragraph("第十二周观察。")
    doc.add_table(rows=1,cols=1).cell(0,0).text="主要终点为 CHG，协变量为 BASE。"
    out=io.BytesIO()
    doc.save(out)
    doc=out.getvalue()
    spans=read_document("P.docx",doc)
    row={"name":"P.docx","content":json.dumps(spans),"id":8,"sha":sha(doc)}
    match=search([row],"查找主要终点定义")
    assert "表 1" in match[0]["loc"] and match[0]["sha"]==sha(doc)
    assert match[0]["text"].startswith("主要终点")
    with pytest.raises(DeskError):
        read_document("test.pdf",b"not a pdf")


def test_rtf_escapes_untrusted_text():
    escaped=rtf_text("一😀\\{value}\nresult")
    assert escaped.startswith(r"\u19968?\u-10179?\u-8704?")
    assert r"\\\{value\}" in escaped and r"\line " in escaped
