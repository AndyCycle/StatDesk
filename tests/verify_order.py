"""Explicit order-invariance test for two differently arranged deliveries of HZN-204."""
import csv
from io import StringIO
from pathlib import Path
from random import Random

import pytest

from conftest import require_live_sas
from statdesk.analysis import analyse
from statdesk.data import read_table
from statdesk.numeric import CONTINUOUS
from statdesk.plan import Plan
from test_live_sas import CASES

DATA=Path(__file__).resolve().parents[1]/"examples"/"HZN-204"


def deliveries(name):
    source=(DATA/name).read_bytes()
    headers,*rows=csv.reader(StringIO(source.decode("utf-8-sig")))
    Random(2049).shuffle(rows)
    target=StringIO(newline="")
    csv.writer(target).writerows(row[::-1] for row in [headers,*rows])
    return read_table(name,source),read_table(name,target.getvalue().encode("utf-8"))


@pytest.mark.parametrize("case",["qc","baseline","ancova","welch","binary","survival","mmrm","ae","qc-bad-flag"])
def test_permuted_rows_and_columns_preserve_results(case):
    require_live_sas()
    method=case.split("-")[0]
    names={"mmrm":["ADVS.csv"],"ae":["ADSL.csv","ADAE.csv"]}.get(method,["ADSL.csv"])
    original,permuted=zip(*(deliveries(name) for name in names),strict=True)
    if case=="qc-bad-flag":
        for table, in (original,permuted):
            row=next(r for r in table["rows"] if r["USUBJID"]=="HZN-001")
            row["FASFL"]="X"
    plan=Plan(**CASES[method][0])
    def run(inputs):
        result,_=analyse(plan,list(inputs),[],dict(code="HZN-204",demo=1),"demo")
        assert result["sas"]["rc"]==result["sas"]["warnings"]==result["sas"]["errors"]==0
        return result
    a,b=run(original),run(permuted)
    assert a["sas"]["job"]!=b["sas"]["job"]
    first,second=a["numbers"],b["numbers"]
    assert first.keys()==second.keys()
    for key,value in first.items():
        expected=pytest.approx(value,rel=0,abs=1e-8) if key in CONTINUOUS else value
        assert second[key]==expected,key
    if case=="qc-bad-flag":
        assert (first["flag_fasfl"],first["flag_saffl"])==(1,0)
        for result in (a,b):
            flags=dict(result["tables"][0]["rows"])
            assert flags["FASFL 标记超出 Y/N/空值"]=="1" and flags["SAFFL 标记超出 Y/N/空值"]=="0"
    assert a["metrics"]==b["metrics"]
    for left,right in zip(a["tables"],b["tables"],strict=True):
        assert left["headers"]==right["headers"] and left["title"]==right["title"]
        if method=="qc":
            # The flag checks and completeness report follow the incoming column order.
            assert sorted(left["rows"])==sorted(right["rows"])
        else:
            assert left["rows"]==right["rows"]
    print(case,"result keys",len(first),"tables",len(a["tables"]),flush=True)
