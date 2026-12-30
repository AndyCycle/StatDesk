"""Normalize imported tables once. Preserve identifiers as strings and never run formulas."""
import csv
import hashlib
import io
import json
import math
import re
import zipfile
from datetime import date
from pathlib import Path

from . import DeskError


MAX_ROWS, MAX_COLUMNS, MAX_CELLS = 100_000, 300, 1_500_000
MAX_UPLOAD = 16 * 1024 * 1024
SENSITIVE = re.compile(
    r"姓名|身份证|护照号|手机号|电话|邮箱|住址|家庭地址|出生日期|^DOB$|^NAME$|^PATIENT[_ ]?NAME$|"
    r"^SUBJ(?:ECT)?[_ ]?NAME$|^E[-_]?MAIL$|^PHONE$|^MOBILE$|^NATIONAL_ID$|^ADDRESS$|^SSN$", re.I)


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def text_file(content):
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            value = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\0" in value:
            break
        return value
    raise DeskError("请使用 UTF-8 或 GB18030 文本编码。")


def check_office(content,max_unpacked=80*1024*1024):
    with zipfile.ZipFile(io.BytesIO(content)) as package:
        if sum(f.file_size for f in package.infolist()) > max_unpacked or len(package.infolist()) > 4000:
            raise DeskError("Office 文件解压后过大，请拆分后导入。")


def cell(value):
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    if isinstance(value, float) and not math.isfinite(value):
        raise DeskError("数据含无穷值，请核对原始数据。")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if len(text) > 4000 or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
        raise DeskError("含超长单元格或非法控制字符，请检查文件。")
    return "" if text == "." else text


def table_from_rows(source):
    reader = iter(source)
    columns = [cell(x) for x in next(reader, [])]
    if not columns or len(columns) > MAX_COLUMNS or any(
            not c or len(c)>100 or len(c.encode())>256 or re.search(r"[\t\r\n]",c) for c in columns):
        raise DeskError("首行需为完整表头，最多 300 列，每个列名为 1 至 100 个字符且 UTF-8 长度不超过 256 字节。")
    if len({c.casefold() for c in columns}) != len(columns):
        raise DeskError("列名重复，请修正后导入。")
    if any(SENSITIVE.search(c) for c in columns):
        raise DeskError("表头包含直接身份信息，请先在源文件中去标识化，并以研究编号代替。")
    rows = []
    for index, source_row in enumerate(reader, 2):
        values = [cell(value) for value in source_row]
        if not any(values):
            continue
        if len(values) != len(columns):
            raise DeskError(f"第 {index} 条记录的列数与表头不一致。")
        rows.append(dict(zip(columns, values)))
        if len(rows) > MAX_ROWS or len(rows)*len(columns) > MAX_CELLS:
            raise DeskError("表格最多 10 万行、150 万个单元格。请按分析范围拆分。")
    if not rows:
        raise DeskError("没有可读取的数据行。")
    return {"columns": columns, "rows": rows}


def read_table(name: str, content: bytes) -> dict:
    suffix = Path(name).suffix.lower()
    try:
        if suffix in (".csv", ".tsv"):
            delimiter = "\t" if suffix == ".tsv" else ","
            return table_from_rows(csv.reader(io.StringIO(text_file(content), newline=""), delimiter=delimiter, strict=True))
        if suffix == ".xlsx":
            from openpyxl import load_workbook
            check_office(content)
            book = load_workbook(io.BytesIO(content), read_only=True, data_only=False, keep_links=False)
            try:
                if len(book.worksheets) != 1:
                    raise DeskError("请将待分析的工作表单独保存为一个 XLSX 文件。")
                sheet = book.worksheets[0]
                if (sheet.max_column or 0) > MAX_COLUMNS or (sheet.max_row or 0) > MAX_ROWS+1:
                    raise DeskError("工作表范围过大。请检查空白格式区域。")

                def values():
                    for row in sheet.iter_rows():
                        if any(c.data_type in ("f", "e") for c in row):
                            raise DeskError("工作表包含公式或错误单元格，请先核对并另存为纯值。")
                        yield [c.value for c in row]
                return table_from_rows(values())
            finally:
                book.close()
        if suffix in (".xpt", ".sas7bdat"):
            import pyreadstat
            fn = pyreadstat.read_xport if suffix == ".xpt" else pyreadstat.read_sas7bdat
            _, meta = fn(io.BytesIO(content), metadataonly=True, output_format="dict")
            ncol = len(meta.column_names)
            if not 1 <= ncol <= MAX_COLUMNS:
                raise DeskError("SAS 文件需包含 1 至 300 列。")
            data, _ = fn(io.BytesIO(content), output_format="dict", row_limit=min(MAX_ROWS, MAX_CELLS//ncol)+1)
            def contents():
                yield data.keys()
                yield from zip(*data.values(), strict=True)
            return table_from_rows(contents())
    except DeskError:
        raise
    except Exception as exc:
        raise DeskError(f"无法解析表格（{type(exc).__name__}），请核对格式、编码和文件完整性。") from None
    raise DeskError("可导入 CSV、TSV、XLSX、XPT 或 SAS7BDAT 文件。")


def read_document(name: str, content: bytes) -> list[dict]:
    suffix = Path(name).suffix.lower()
    try:
        if suffix in {".txt", ".md"}:
            parts = [("正文", text_file(content))]
        elif suffix == ".docx":
            from docx import Document
            check_office(content)
            doc = Document(io.BytesIO(content))
            parts = [("正文", "\n".join(p.text for p in doc.paragraphs))]
            parts.extend((f"表 {i}", "\n".join(" | ".join(c.text for c in row.cells) for row in t.rows))
                         for i, t in enumerate(doc.tables, 1))
        elif suffix == ".pdf":
            from pypdf import PdfReader
            pdf = PdfReader(io.BytesIO(content))
            if pdf.is_encrypted or len(pdf.pages) > 300:
                raise DeskError("请提供未加密、300 页以内的文字版 PDF。")
            parts = [(f"第 {i} 页", page.extract_text() or "") for i, page in enumerate(pdf.pages, 1)]
        else:
            raise DeskError("支持文字版 PDF、DOCX、TXT 和 Markdown。")
    except DeskError:
        raise
    except Exception as exc:
        raise DeskError(f"文档读取失败（{type(exc).__name__}），请确认文件可打开。") from None
    snippets = []
    for loc, text in parts:
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", " ", text).strip()
        for i in range(0, len(text), 480):
            chunk = text[i:i+560].strip()
            if chunk:
                snippets.append({"loc": f"{loc} · 片段 {i//480+1}", "text": chunk})
        if len(snippets) > 1200:
            raise DeskError("文档过长，请按章节拆分。")
    if not snippets:
        raise DeskError("没有提取到正文。扫描件请先在本机完成 OCR。")
    return snippets


def terms(text):
    words = set(re.findall(r"[a-zA-Z0-9_]+", text.casefold()))
    for segment in re.findall(r"[\u3400-\u9fff]+", text):
        words.update(segment[i:i+2] for i in range(len(segment)-1))
    return words - {"如何", "方案", "介绍", "请问", "这个", "试验", "中的"}


def search(docs, query, limit=4):
    keywords = terms(query)
    ranked = []
    for doc in docs:
        snippets = json.loads(doc["content"])
        for pos, part in enumerate(snippets):
            lower = part["text"].casefold()
            score = sum(1 for word in keywords if word in lower)
            if query.casefold() in lower:
                score += 5
            if score:
                ranked.append((score, {"id": doc["id"], "name": doc["name"], "sha": doc["sha"],
                                       "position": pos, **part}))
    return [item[1] for item in sorted(ranked, key=lambda pair: -pair[0])[:limit]]
