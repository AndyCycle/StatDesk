"""Re-check identical, known intake cases in reverse order with a fresh model runtime.

SAS compares workflows, rules and model-only responses separately. This exercise
measures consistency of a fixed synthetic set, not unseen task performance.
"""
from assess_intake import EXERCISE,observe
from assess_incoming import INCOMING
from assess_handover import HANDOVER
from statdesk.sas_engine import execute,read_rows


def test_reversed_workload():
    cases=[*EXERCISE,*INCOMING,*HANDOVER]
    forward=observe(cases)
    reverse={row["case"]:row for row in observe(cases[::-1])}
    rows=[]
    for a in forward:
        b=reverse[a["case"]]
        rows.append({**a,"second_visible":b["visible"],"second_raw":b["raw"],"second_rules":b["rules"]})
    table={"columns":["case","expected","visible","raw","single","rules","conflict",
                      "second_visible","second_raw","second_rules"],"rows":rows}
    program="""
data pairs;
 set sd_input1 end=done;
 total+1;
 first_ok+(c003=c002);
 second_ok+(c008=c002);
 same_route+(c003=c008);
 rules_consistent+(c006=c010 and c003=c006 and c008=c010);
 called_first+(c004 ne 'not-called');
 called_second+(c009 ne 'not-called');
 if c004 ne 'not-called' and c009 ne 'not-called' then do;
   both_called+1;
   same_suggestion+(c004=c009);
 end;
 if c005='Y' then do;
   single+1;
   correct_first+(c004=c002);
   correct_second+(c009=c002);
 end;
 if done;
run;
%dump(pairs,total first_ok second_ok same_route rules_consistent called_first called_second both_called same_suggestion single correct_first correct_second);
"""
    pairs,=execute([table],lambda _:program,lambda p:read_rows(p,"pairs",12))
    print("SAS paired routes (total, first exact, second exact, equal, equal to rules)",pairs[:5])
    print("SAS suggestions (first calls, second calls, paired calls, same result)",pairs[5:9])
    print("SAS single methods (cases, first exact, second exact)",pairs[9:])
    assert pairs[0]==pairs[3]==pairs[4]==str(len(cases))
