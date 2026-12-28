"""Rebuild the public mock data and its SAS-computed dictionary before packaging."""
import csv
import io
from pathlib import Path

from statdesk.data import encode,sha
from statdesk.demo import demo_tables, PROTOCOL, CODE
from statdesk.profiles import profiles

if __name__=="__main__":
    examples=demo_tables()
    info=profiles([table for _,table in examples])
    folder=Path(__file__).parent/"examples"/CODE
    folder.mkdir(parents=True,exist_ok=True)
    (folder/f"{CODE} 演示方案 v1.0.txt").write_bytes(PROTOCOL.encode())
    records=[]
    for (name,table),dictionary in zip(examples,info,strict=True):
        stream=io.StringIO(newline="")
        writer=csv.DictWriter(stream,fieldnames=table["columns"])
        writer.writeheader()
        writer.writerows(table["rows"])
        raw=stream.getvalue().encode("utf-8-sig")
        (folder/name).write_bytes(raw)
        records.append({"name":name,"data":table,"sha":sha(raw),"info":dictionary})
    (Path(__file__).parent/"statdesk"/"example.json").write_text(encode(records),encoding="utf-8")
    print("SAS demo dictionaries",[(r["name"],r["info"]["n"],r["info"]["p"]) for r in records])
