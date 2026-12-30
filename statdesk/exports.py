"""Human-readable reports and a machine-readable reproducibility record."""
import io
import json
import math
import re

STATE = {"draft": "草稿", "pending": "待复核", "approved": "已复核", "returned": "已退回"}


def clean(value):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", str(value))


def simulated(item):
    return item["demo"] or item["result"]["sas"].get("training",False)


def usage(item):
    return item.get("release") or ("模拟数据，仅供演练" if simulated(item) else "内部校对 · 禁止交付")


def metadata(item):
    sas = item["result"]["sas"]
    if item.get("release"):
        return [["使用范围",item["release"]],["项目编号",item["code"]],["输出编号",sas["output_id"]],
                ["分析记录",str(item["id"])],["表壳",item["shell"]],["分析依据",item["plan"]["source"]],
                ["截止日期",item["plan"]["cutoff"]],["分析 SHA-256",item["digest"]]]
    rows = [["项目", f"{item['code']} · {item['project']}"], ["记录", f"#{item['id']} · StatDesk {item['version']}"],
            ["输出编号",sas["output_id"]],["生成时间 (UTC)", item["created"]], ["分析者", item["author"]], ["状态", STATE[item["state"]]],
            ["统计程序",f"SAS {sas['version']} · PROC {sas['procedure']} · analysis.sas"],
            ["作业",sas["job"]],["日志核查",f"RC {sas['rc']} · ERROR {sas['errors']} · WARNING {sas['warnings']}"],
            ["程序 SHA-256",sas["program_sha"]],["日志 SHA-256",sas["log_sha"]],["存档 SHA-256",item["archive_sha"]]]
    if simulated(item):
        rows.insert(0, ["使用范围", "模拟数据，仅供演练"])
    if item["reviewer"]:
        rows.extend([["复核人", item["reviewer_name"]], ["复核时间 (UTC)", item["reviewed"]], ["复核意见", item["comment"]]])
    if item["parent"]:
        rows.append(["源记录", f"#{item['parent']}"])
    if sas.get("compared"):
        rows.append(["同程序复算", "PROC COMPARE 一致 · "+", ".join(sas["compared"])])
    for data in item["inputs"]:
        rows.extend([["输入", f"#{data['id']} · {data['name']} · {data['n']} 行 × {data['p']} 列"],
                     ["输入 SHA-256", data["sha"]],["数据快照 SHA-256",data["snapshot_sha"]]])
    rows.append(["分析 SHA-256", item["digest"]])
    for key, value in item["plan"].items():
        if key != "sap":
            rows.append([f"参数 · {key}", json.dumps(value, ensure_ascii=False) if isinstance(value, (list,dict)) else str(value)])
    return rows


def subtitle(item):
    p = item["plan"]
    values = [p.get("population"), p.get("source") or "未指定方案版本",
              "数据截止 "+p["cutoff"] if p.get("cutoff") else "", "PROC "+item["result"]["sas"]["procedure"]]
    return "    /    ".join(filter(None,values))


def xlsx(item):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.page import PageMargins
    result = item["result"]
    book = Workbook()
    book.remove(book.active)

    def sheet(name, title, headers, rows, widths=None):
        ws = book.create_sheet(name)
        ws.sheet_view.showGridLines = False
        ws.freeze_panes = "B4"
        ws.print_title_rows = "1:3"
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        ws.page_margins = PageMargins(left=.35, right=.35, top=.45, bottom=.45, header=.2, footer=.2)
        w = widths or [36]+[22]*(len(headers)-1)
        for j, size in enumerate(w, 1):
            ws.column_dimensions[get_column_letter(j)].width = size
        scope = usage(item)+"  ·  "
        info = f"{scope}{item['code']}    /    {result['sas']['output_id']}    /    #{item['id']}    /    {STATE[item['state']]}    /    {item['created']}\n{subtitle(item)}"
        ws.oddFooter.left.text = f"StatDesk  /  SAS  /  {result['sas']['job']}"
        ws.oddFooter.right.text = "&P / &N"
        for i, values in enumerate([[title], [info], headers, *rows], 1):
            if i <= 2:
                ws.merge_cells(start_row=i, end_row=i, start_column=1, end_column=len(headers))
            height = 32 if i == 1 else 24
            for j, value in enumerate(values, 1):
                c = ws.cell(i, j)
                if isinstance(value, str):
                    # Force text for all external strings, including those beginning with '='.
                    c.value = clean(value)
                    c.data_type = "s"
                else:
                    c.value = value
                c.font = Font(name="Microsoft YaHei", size=14 if i==1 else 10, bold=i in (1,3),
                              color="FFFFFF" if i in (1,3) else "254453")
                color = {1:"163446", 2:"EAF1F4", 3:"08796D"}.get(i, "F2F7F6" if i%2 else "FFFFFF")
                c.fill = PatternFill("solid", fgColor=color)
                c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="left", indent=1)
                available = sum(w) if i < 3 else w[j-1]
                lines = sum(max(1, math.ceil(sum(2 if ord(ch)>127 else 1 for ch in line)/(available-3)))
                            for line in str(value).splitlines())
                height = max(height, lines*17+6)
            ws.row_dimensions[i].height = min(height, 409)
        return ws

    summary = [[v["label"], v["value"]] for v in result["metrics"]]
    summary.extend([[f"说明 {i}", v] for i,v in enumerate(result["notes"],1)])
    sheet("概览", result["title"], ["指标", "结果与方法"], summary, [26, 100])
    for i, table in enumerate(result["tables"],1):
        widths = [40,110] if item["tool"] == "sap" else None
        sheet(f"表 {i}", table["title"], table["headers"], table["rows"], widths)
    if result["chart"] and result["chart"]["kind"] == "km":
        chart = result["chart"]
        for i, series in enumerate(chart["series"], 1):
            sheet(f"KM {i}", f"Kaplan–Meier · {series['name']}",
                  [f"时间 ({chart['unit']})","生存概率","删失标志 (1=删失)","95% CI 下限","95% CI 上限"],
                  series["points"], [22,24,24,24,24])
    scalars = [[key,v] for key,v in result["numbers"].items() if isinstance(v,(int,float))]
    if scalars:
        sheet("统计量", "SAS 数值输出（完整精度见存档 numbers.tsv）", ["参数","数值"],scalars,[38,55])
    sheet("追溯信息", "分析参数与复核记录", ["属性", "值"], metadata(item), [28,100])
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def docx(item,figure=None):
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, Cm, RGBColor
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    report = item["result"]
    doc = Document()
    section = doc.sections[0]
    wide = max(len(t["headers"]) for t in report["tables"]) >= 5
    if wide:
        section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = (Cm(29.7), Cm(21)) if wide else (Cm(21), Cm(29.7))
    section.top_margin = section.bottom_margin = Cm(2.1)
    section.left_margin = section.right_margin = Cm(1.9)
    for name, size, color in (("Normal", 10, "243F4F"), ("Heading 1",14,"096F64"), ("Title",22,"183748")):
        style = doc.styles[name]
        style.font.name, style.font.size, style.font.color.rgb = "Calibri", Pt(size), RGBColor.from_string(color)
        style.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "微软雅黑")
        style.paragraph_format.space_after = Pt(5)
    for border in doc.styles["Title"].element.xpath("./w:pPr/w:pBdr/w:bottom"):
        border.set(qn("w:val"),"nil")
    doc.styles["Heading 1"].paragraph_format.space_before=Pt(12)
    doc.styles["Heading 1"].paragraph_format.keep_with_next=True
    section.header.paragraphs[0].text = f"研衡    /    STATDESK        {item['code']}    ·    {report['sas']['output_id']}    ·    #{item['id']}"
    footer = section.footer.paragraphs[0]
    footer.text = usage(item)+"    ·    "+STATE[item["state"]]+"    ·    SAS "+report["sas"]["job"]+"    ·    "
    for i,key in enumerate(("PAGE","NUMPAGES")):
        if i:
            footer.add_run(" / ")
        field = OxmlElement("w:fldSimple")
        field.set(qn("w:instr"),key)
        footer._p.append(field)
    doc.add_heading(clean(item["title"]), 0)
    doc.add_paragraph(clean(f"{item['project']}    /    {item['author']}    /    {STATE[item['state']]}"))
    doc.add_paragraph(clean(subtitle(item)))
    if simulated(item) and not item.get("release"):
        doc.add_paragraph("以下为模拟数据演示。")

    def table(headers, rows, first=.0):
        grid = doc.add_table(rows=0, cols=len(headers))
        grid.style = "Normal Table"
        # Only align a column as numeric when every formatted SAS cell supports it.
        numeric={j for j,values in enumerate(zip(*rows)) if not first and
                 all(re.match(r"^(?:[-+<≤>≥]?\s*\d|NE$|—$)",str(v)) for v in values)}
        if first:
            width = section.page_width - section.left_margin - section.right_margin
            grid.autofit = False
            grid.columns[0].width = int(width*first)
            grid.columns[1].width = int(width*(1-first))
        for i, values in enumerate([headers, *rows]):
            row = grid.add_row()
            if not i:
                row._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
            if all(len(str(v))<300 for v in values):
                row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            for j,(c,val) in enumerate(zip(row.cells, values,strict=True)):
                c.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                p = c.paragraphs[0]
                p.paragraph_format.keep_with_next=not i or (len(rows)<=3 and i<len(rows))
                if j in numeric:
                    p.alignment=WD_ALIGN_PARAGRAPH.RIGHT
                p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(3)
                r = p.add_run(clean(val))
                r.font.size = Pt(9.5)
                if not i or i%2:
                    fill = OxmlElement("w:shd")
                    fill.set(qn("w:fill"), "08796D" if not i else "EAF3F3")
                    c._tc.get_or_add_tcPr().append(fill)
                if not i:
                    r.font.color.rgb, r.bold = RGBColor.from_string("FFFFFF"), True
    if item["tool"] != "sap":
        table([v["label"] for v in report["metrics"]], [[v["value"] for v in report["metrics"]]])
    for t in report["tables"]:
        if item["tool"] == "sap":
            for title, text in t["rows"]:
                doc.add_heading(title, 1)
                doc.add_paragraph(clean(text))
        else:
            doc.add_heading(clean(t["title"]), 1)
            table(t["headers"], t["rows"])
    if figure:
        doc.add_heading(report["figure"]+" · SAS SGPLOT",1)
        doc.add_picture(io.BytesIO(figure),width=Cm(20 if wide else 16.8))
        doc.paragraphs[-1].alignment=1
    doc.add_heading("方法与说明", 1)
    for index,text in enumerate(report["notes"],1):
        fmt=doc.add_paragraph(clean(text)).paragraph_format
        fmt.keep_together=True
        fmt.keep_with_next=index<len(report["notes"])
    doc.add_heading("交付版本与来源" if item.get("release") else "分析与复核记录", 1)
    table(["属性", "详情"], metadata(item), .25)
    stream = io.BytesIO()
    doc.save(stream)
    return stream.getvalue()


def export_record(item, kind,figure=None):
    office = "application/vnd.openxmlformats-officedocument."
    if kind == "docx":
        return docx(item,figure), office+"wordprocessingml.document"
    if kind == "xlsx":
        return xlsx(item), office+"spreadsheetml.sheet"
    if kind == "rtf":
        return rtf(item,figure),"application/rtf"
    return json.dumps(item, ensure_ascii=False, indent=2, allow_nan=False).encode(), "application/json"


def rtf_text(value):
    """Escape once and represent non-ASCII as signed UTF-16 code units (RTF 1.9)."""
    import struct
    parts = []
    for unit, in struct.iter_unpack("<h", clean(value).encode("utf-16le")):
        if unit in (9,13):
            parts.append(" ")
        elif unit == 10:
            parts.append(r"\line ")
        elif unit in (92,123,125):
            parts.append("\\"+chr(unit))
        elif 32 <= unit <= 126:
            parts.append(chr(unit))
        else:
            parts.append(r"\u%d?" % unit)
    return "".join(parts)


def rtf(item,figure=None):
    """Paginate only SAS-emitted cells, independent of the SAS client's EMF fonts."""
    r = item["result"]
    meta = r["sas"]
    label = usage(item)
    width = 14678
    out = [r"{\rtf1\ansi\ansicpg1252\deff0\uc1",
           r"{\fonttbl{\f0\fswiss\fcharset134 Microsoft YaHei;}{\f1\fswiss Arial;}}",
           r"{\colortbl;\red27\green52\blue68;\red8\green106\blue97;\red233\green244\blue243;}",
           r"\landscape\paperw16838\paperh11906\margl1080\margr1080\margt1260\margb1260\headery550\footery550",
           r"{\header\pard\f0\fs17\cf1 "+rtf_text(f"{item['code']}     /     {meta['output_id']}     /     #{item['id']}     /     {label}     /     {STATE[item['state']]}")+r"\par}",
           r"{\footer\pard\f0\fs16\cf1\tqr\tx14600 "+rtf_text(f"SAS {meta['version']}   ·   analysis.sas   ·   {meta['job']}   ·   {item['created']}")+
           r"\tab {\field{\*\fldinst PAGE}{\fldrslt 1}} / {\field{\*\fldinst NUMPAGES}{\fldrslt 1}}\par}"]

    def paragraph(text, title=False):
        style = r"\keepn\sb160\sa90\b\fs22\cf2 " if title else r"\sa80\fs18\cf1 "
        out.append(r"{\pard\f0"+style+rtf_text(text)+r"\par}")

    def table(headers, rows):
        n = len(headers)
        edges = [width*(i+1)//n for i in range(n)]
        if n==2:
            edges[0]=width//4
        for index,values in enumerate([headers,*rows]):
            setup = r"\trowd\trgaph90\trleft0\trrh380"
            if not index:
                setup += r"\trhdr"
            if all(len(str(v))<300 for v in values):
                setup += r"\trkeep"
            out.append(setup)
            for edge in edges:
                fill = r"\clcbpat3" if not index else ""
                out.append(r"\clvertalc\clbrdrb\brdrs\brdrw8\brdrcf1"+fill+r"\cellx"+str(edge))
            for value in values:
                out.append(r"{\pard\intbl\f0\fs17\sb50\sa50\cf1"+(r"\b " if not index else " ")+rtf_text(value)+r"\cell}")
            out.append(r"\row")
        out.append(r"\pard\par")

    paragraph(f"{meta['output_id']}   {item['title']}",True)
    paragraph(item["project"]+"     /     "+subtitle(item))
    if item["tool"]!="sap":
        table([v["label"] for v in r["metrics"]],[[v["value"] for v in r["metrics"]]])
    for part in r["tables"]:
        paragraph(part["title"],True)
        if item["tool"]=="sap":
            for head,body in part["rows"]:
                paragraph(head,True)
                paragraph(body)
        else:
            table(part["headers"],part["rows"])
    if figure:
        from struct import unpack_from
        x,y=unpack_from(">II",figure,16)
        paragraph(r["figure"]+" · SAS SGPLOT",True)
        out.append(r"{\pard\qc{\pict\pngblip\picw%d\pich%d\picwgoal10800\pichgoal%d " % (x,y,round(10800*y/x)))
        out.append(figure.hex()+r"}\par}")
    paragraph("方法与说明",True)
    for line in r["notes"]:
        paragraph(line)
    out.append(r"\page")
    paragraph("分析与复核记录",True)
    table(["属性","详情"],metadata(item))
    return ("\n".join(out)+"}").encode("ascii")
