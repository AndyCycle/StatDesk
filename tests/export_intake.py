"""Reproduce the public synthetic regression CSV without accessing any workspace."""
import argparse
import csv
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]


def cases():
    sys.path.insert(0,str(ROOT))
    from assess_repeat import EXERCISE,INCOMING,HANDOVER
    for key,role,expected,text in (*EXERCISE,*INCOMING,*HANDOVER):
        yield "SAMPLE-"+key,role.upper(),expected,text
    for name in ("challenge.csv","evaluation.csv"):
        with (ROOT/"examples"/"intake"/name).open(encoding="utf-8-sig",newline="") as f:
            for record in csv.DictReader(f):
                yield tuple(record[key] for key in ("case_id","department","expected","text"))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description="合并 144 条已知的虚构工单，供本地 SAS 回归评分使用")
    parser.add_argument("destination",type=Path,help="新的 CSV 文件名")
    args=parser.parse_args()
    records=list(cases())
    try:
        with args.destination.open("x",encoding="utf-8-sig",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(["case_id","department","expected","text"])
            writer.writerows(records)
    except FileExistsError:
        parser.error("输出文件已存在，请指定新的文件名。")
