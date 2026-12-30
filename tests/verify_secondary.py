"""Explicit extra verification of HZN-204 secondary results. Run via pytest on this file."""
from pathlib import Path
import tempfile

import pytest

from conftest import require_live_sas
from statdesk.sas_engine import execute, read_rows
from test_live_sas import CASES, DEMO, post

ROOT=Path(__file__).resolve().parents[1]


def test_secondary_values_risk_sets_and_km_steps_from_raw_csv(client):
    require_live_sas()
    folder=ROOT/"examples"/"HZN-204"
    program=(folder/"verify_secondary.sas").read_text("utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        source=Path(tmp)/"ADSL.csv"
        source.write_bytes((folder/"ADSL.csv").read_bytes())
        code=f"filename adslcsv '{source}' encoding='utf-8';\n"+program+"\n%step(secondary);"
        metrics,risks,steps=execute([],lambda _:code,lambda p:(
            read_rows(p,"secondary_values",3),read_rows(p,"secondary_risks",3),read_rows(p,"secondary_km",3)))

    keys={"welch":"difference se df t lower upper p","binary":"control_events test_events difference lower upper p",
          "survival":"events censored chi_square p"}
    assert len(metrics)==17
    assert {(method,k) for method,k,_ in metrics}=={(m,k) for m,cols in keys.items() for k in cols.split()}
    expected_counts={"control_events","test_events","events","censored"}
    document=(ROOT/"ACCEPTANCE.md").read_text("utf-8")
    headings={"welch":"Welch","binary":"二分类","survival":"生存"}
    for method in keys:
        result=post(client,DEMO+"/runs",CASES[method][0])["result"]
        numbers=result["numbers"]
        assert numbers["groups"]==["安慰剂组","试验组"]
        for m,k,v in metrics:
            if m==method:
                tol=0 if k in expected_counts else 1e-8
                assert numbers[k]==pytest.approx(float(v),abs=tol,rel=0),(m,k,numbers[k],v)
        row,=[s for s in document.splitlines() if s.startswith(f"| {headings[method]} |")]
        assert f"P={numbers['p']:.6f}" in row
        print(method,"P",numbers['p'],"raw CSV",next(v for m,k,v in metrics if m==method and k=="p"))
        if method=="survival":
            expected={(int(arm),int(day)):int(n) for arm,day,n in risks}
            observed={(g,t):n for g,s in enumerate(result["chart"]["series"]) for t,n in s["risk"]}
            assert len(expected)==len(risks)==14 and observed==expected
            reference={(int(arm),int(day)):float(v) for arm,day,v in steps}
            points={(g,t):s for g,series in enumerate(result["chart"]["series"])
                    for t,s,*_ in series["points"] if t>0}
            assert len(reference)==len(steps) and reference.keys()==points.keys()
            for key in points:
                assert points[key]==pytest.approx(reference[key],abs=1e-8,rel=0)
            print("Independent SAS reference",len(metrics),"metrics",len(risks),"risk cells",len(points),"KM time points")
