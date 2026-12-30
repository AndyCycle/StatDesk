"""Manual extension to the synthetic regression suite. Unequal arms, missing outcomes and a zero event cell."""
from pathlib import Path

import pytest

from conftest import require_live_sas
from statdesk.analysis import analyse
from statdesk.data import read_table
from statdesk.plan import Plan
from statdesk.sas_engine import execute,read_rows
from test_live_sas import CASES

ROOT=Path(__file__).resolve().parents[1]/"examples"/"HZN-204"
# This simulated change removes fifteen placebo participants from FAS, including one missing visit.
REMOVE={f"HZN-{number:03d}" for number in range(1,30,2)}


def compare_in_sas(first,second,same,opposite):
    rows=[]
    for key in same+opposite:
        peer={"lower":"upper","upper":"lower"}.get(key,key)
        rows.append(dict(key=key,forward=str(first[key]),reverse=str(second[peer]),
                         sign="negative" if key in opposite else "same"))
    pairs={"columns":["key","forward","reverse","sign"],"rows":rows}
    program="""
data deviations;
 set sd_input1;
 length key $32;
 key=c001;
 a=input(c002,best32.);
 b=input(c003,best32.);
 if c004='negative' then a=-a;
 gap=abs(a-b);
 if missing(gap) or gap>1e-8 then abort cancel;
run;
%dump(deviations,key gap :best32.);
"""
    checked=execute([pairs],lambda _:program,lambda p:read_rows(p,"deviations",2))
    assert [r[0] for r in checked]==same+opposite


@pytest.mark.parametrize("method",["ancova","welch","binary","survival","mmrm"])
def test_reversing_reference_with_unequal_arms(method):
    require_live_sas()
    source=ROOT/("ADVS.csv" if method=="mmrm" else "ADSL.csv")
    table=read_table(source.name,source.read_bytes())
    for row in table["rows"]:
        if row["USUBJID"] in REMOVE:
            row["FASFL"]="N"
        if method=="binary" and row["TRT01P"]=="安慰剂组" and row["RESP"]:
            row["RESP"]="N"

    def run(control):
        args=CASES[method][0]|dict(control=control)
        result,_=analyse(Plan(**args),[table],[],dict(code="ASYM-TR",demo=1),"demo")
        assert result["sas"]["rc"]==result["sas"]["warnings"]==result["sas"]["errors"]==0
        return result
    first,second=run("安慰剂组"),run("试验组")
    a,b=first["numbers"],second["numbers"]
    assert first["sas"]["job"]!=second["sas"]["job"]
    if method=="mmrm":
        assert a["subjects"]==b["subjects"]==137 and a["observations"]==b["observations"]==406
        assert first["tables"][0]["rows"]==second["tables"][0]["rows"][::-1]
    else:
        assert a["groups"]==b["groups"][::-1]==["安慰剂组","试验组"]
        assert a["population"]==b["population"][::-1]==[61,76]
        assert a["included"]==b["included"][::-1]==([61,76] if method=="survival" else [59,73])
        assert a["excluded"]==b["excluded"][::-1]
    if method=="survival":
        assert first["chart"]["series"]==second["chart"]["series"][::-1]
        compare_in_sas(a,b,["p","chi_square","events","censored"],[])
    elif method=="binary":
        assert a["control_events"]==b["test_events"]==0
        assert a["test_events"]==b["control_events"]==22
        assert a["difference"]>0 and b["difference"]<0
        compare_in_sas(a,b,["p"],["difference","lower","upper"])
    else:
        compare_in_sas(a,b,["p","se","df"],["difference","t","lower","upper"])
    print(method,"SAS reference switch","P",a["p"],"effect" if "difference" in a else "chi-square",
          a.get("difference",a.get("chi_square")),b.get("difference",b.get("chi_square")),flush=True)
