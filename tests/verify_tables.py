"""Explicit independent HZN-204 baseline cells and alternate parameterization of PROC MIXED."""
import csv
import io
from pathlib import Path
import tempfile
import zipfile

import pytest

from conftest import require_live_sas
from statdesk.sas_engine import execute,read_rows
from test_live_sas import CASES,DEMO,exported,post

SAMPLE=Path(__file__).resolve().parents[1]/"examples"/"HZN-204"


def alternate(program,source,outputs):
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/source
        path.write_bytes((SAMPLE/source).read_bytes())
        code=f"filename testcsv '{path}' encoding='utf-8';\n"+(SAMPLE/program).read_text("utf-8")
        return execute([],lambda _:code+"\n%step(verify);",
                       lambda p:[read_rows(p,name,n) for name,n in outputs])


def test_baseline_displayed_cells_against_univariate_and_freq(client):
    require_live_sas()
    cells,=alternate("verify_baseline.sas","ADSL.csv",[("base_cells",5)])
    expected={(name,row,arm,n):value for name,row,arm,n,value in cells}
    table,=post(client,DEMO+"/runs",CASES["baseline"][0])["result"]["tables"]
    actual={}
    for name,row,*display in table["rows"]:
        for group,value in zip(table["headers"][2:],display,strict=True):
            arm,n=group.rstrip(")").split(" (N=")
            actual[name,row,arm,n]=value
    assert len(expected)==len(cells)==len(actual)==51
    assert actual==expected
    print("PROC UNIVARIATE and FREQ matched",len(actual),"displayed cells")


def test_mmrm_alternate_design_matrix_matches_all_three_visits(client):
    require_live_sas()
    means,contrasts,cov=alternate("verify_mmrm.sas","ADVS.csv",
        [("alt_means",7),("alt_contrasts",8),("alt_cov",2)])
    run=post(client,DEMO+"/runs",CASES["mmrm"][0])
    with zipfile.ZipFile(io.BytesIO(exported(client,DEMO+f"/runs/{run['id']}","zip"))) as z:
        for table,rows,n,keys in [("estimates",means,6,3),("contrasts",contrasts,3,1),("cov",cov,6,1)]:
            actual=list(csv.reader(io.StringIO(z.read(table+".tsv").decode("utf-8-sig")),delimiter="\t"))
            by_key={tuple(r[:keys]):r[keys:] for r in actual}
            assert len(by_key)==len(actual)==len(rows)==n and {tuple(r[:keys]) for r in rows}==set(by_key)
            for r in rows:
                values=by_key[tuple(r[:keys])]
                assert len(values)==len(r)-keys
                for left,right in zip(values,r[keys:],strict=True):
                    assert float(left)==pytest.approx(float(right),abs=1e-8,rel=0),(table,r[:keys],left,right)
            print("Independent design matrix",table,"rows",n,"first row",rows[0],flush=True)
